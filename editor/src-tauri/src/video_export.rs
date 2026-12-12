use crate::captures;
use crate::export::{EXPORT_LOCK, temp_path};
use crate::video_equirect::VideoEquirect;
use crate::video_frames::{self, MjpegFrames};
use image::{DynamicImage, ImageFormat, RgbImage};
use serde::Deserialize;
use std::ffi::{OsStr, OsString};
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{PoisonError, mpsc};
use std::thread;

const FALLBACK_FFMPEG: [&str; 2] = ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"];
const STDERR_TAIL_LINES: usize = 10;

pub fn find_ffmpeg(path_var: Option<&OsStr>, is_file: impl Fn(&Path) -> bool) -> Option<PathBuf> {
    path_var
        .into_iter()
        .flat_map(std::env::split_paths)
        .filter(|dir| dir.is_absolute())
        .map(|dir| dir.join("ffmpeg"))
        .chain(FALLBACK_FFMPEG.iter().map(PathBuf::from))
        .find(|path| is_file(path))
}

pub fn ffmpeg_path() -> io::Result<PathBuf> {
    find_ffmpeg(std::env::var_os("PATH").as_deref(), Path::is_file).ok_or_else(|| {
        io::Error::new(
            io::ErrorKind::NotFound,
            "ffmpeg が見つかりません。動画の書き出しには ffmpeg が必要です（Homebrew なら brew install ffmpeg）",
        )
    })
}

pub fn ffmpeg_args(width: u32, height: u32, fps: u32, output: &Path) -> Vec<OsString> {
    let size = format!("{width}x{height}");
    let fps = fps.to_string();
    let mut args: Vec<OsString> = [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        &size,
        "-r",
        &fps,
        "-i",
        "-",
        // Not -colorspace/-color_primaries/-color_trc/-color_range as output options: with hevc_videotoolbox the primaries and transfer did not reach the MP4.
        "-vf",
        "scale=out_color_matrix=bt709:out_range=tv,setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        "hevc_videotoolbox",
        "-profile:v",
        "main",
        "-b:v",
        "50M",
        "-tag:v",
        "hvc1",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
    ]
    .into_iter()
    .map(OsString::from)
    .collect();
    args.push(output.into());
    args
}

#[derive(Debug, Deserialize)]
struct Meta {
    video: VideoMeta,
}

#[derive(Debug, Deserialize)]
struct VideoMeta {
    width: u32,
    height: u32,
    fps: u32,
}

fn read_video_meta(dir: &Path) -> io::Result<VideoMeta> {
    let meta: Meta = serde_json::from_slice(&fs::read(dir.join("meta.json"))?).map_err(|e| {
        io::Error::new(
            io::ErrorKind::InvalidData,
            format!("meta.json が不正です: {e}"),
        )
    })?;
    Ok(meta.video)
}

fn with_path(path: &Path, e: io::Error) -> io::Error {
    io::Error::new(e.kind(), format!("{}: {e}", path.display()))
}

fn count_frames(path: &Path) -> io::Result<usize> {
    let file = File::open(path).map_err(|e| with_path(path, e))?;
    let mut count = 0;
    for frame in MjpegFrames::new(file) {
        frame.map_err(|e| with_path(path, e))?;
        count += 1;
    }
    Ok(count)
}

struct FrameSource<I> {
    name: String,
    frames: I,
    next_index: usize,
    current: Option<RgbImage>,
}

impl<I: Iterator<Item = io::Result<Vec<u8>>>> FrameSource<I> {
    fn new(name: String, frames: I) -> Self {
        Self {
            name,
            frames,
            next_index: 0,
            current: None,
        }
    }

    fn frame(&mut self, index: usize) -> io::Result<&RgbImage> {
        match self.current.take() {
            Some(image) if index + 1 == self.next_index => Ok(self.current.insert(image)),
            _ => {
                let jpeg = self.jpeg(index)?;
                let image = image::load_from_memory_with_format(&jpeg, ImageFormat::Jpeg)
                    .map(DynamicImage::into_rgb8)
                    .map_err(|e| {
                        io::Error::new(
                            io::ErrorKind::InvalidData,
                            format!("{} のフレーム {index}: {e}", self.name),
                        )
                    })?;
                Ok(self.current.insert(image))
            }
        }
    }

    fn jpeg(&mut self, index: usize) -> io::Result<Vec<u8>> {
        let Some(skip) = index.checked_sub(self.next_index) else {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                format!("{} のフレーム {index} には戻れません", self.name),
            ));
        };
        let frame = self.frames.nth(skip).unwrap_or_else(|| {
            Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                format!("{} にフレーム {index} がありません", self.name),
            ))
        });
        self.next_index = index + 1;
        frame
    }
}

fn open_frames(path: &Path) -> io::Result<FrameSource<MjpegFrames<File>>> {
    let file = File::open(path).map_err(|e| with_path(path, e))?;
    Ok(FrameSource::new(
        path.display().to_string(),
        MjpegFrames::new(file),
    ))
}

fn writer_closed() -> io::Error {
    io::Error::new(io::ErrorKind::BrokenPipe, "ffmpeg に書き込めません")
}

fn stderr_tail(stderr: &[u8]) -> String {
    let stderr = String::from_utf8_lossy(stderr);
    let lines: Vec<&str> = stderr.lines().filter(|l| !l.trim().is_empty()).collect();
    lines[lines.len().saturating_sub(STDERR_TAIL_LINES)..].join("\n")
}

fn run_ffmpeg(
    ffmpeg: &Path,
    args: &[OsString],
    produce: impl FnOnce(&mut dyn FnMut(RgbImage) -> io::Result<()>) -> io::Result<()>,
) -> io::Result<()> {
    let mut child = Command::new(ffmpeg)
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| {
            io::Error::new(
                e.kind(),
                format!("ffmpeg を実行できません ({}): {e}", ffmpeg.display()),
            )
        })?;
    let mut stderr = child.stderr.take().expect("stderr is piped");
    // Not read after wait(): ffmpeg would block once the stderr pipe fills, and never exit.
    let stderr_reader = thread::spawn(move || {
        let mut buf = Vec::new();
        let _ = stderr.read_to_end(&mut buf);
        buf
    });
    let mut stdin = child.stdin.take().expect("stdin is piped");
    let (sender, receiver) = mpsc::sync_channel::<RgbImage>(1);
    let writer = thread::spawn(move || -> io::Result<()> {
        for frame in receiver {
            stdin.write_all(frame.as_raw())?;
        }
        Ok(())
    });

    let produced = produce(&mut |frame| sender.send(frame).map_err(|_| writer_closed()));
    drop(sender);
    if produced.is_err() {
        // Not left to finish: closing stdin would let ffmpeg write a valid but truncated video.
        let _ = child.kill();
    }
    let written = writer
        .join()
        .unwrap_or_else(|_| Err(io::Error::other("ffmpeg への書き込みが異常終了しました")));
    let status = child.wait();
    let stderr = stderr_reader.join().unwrap_or_default();
    match produced {
        Err(e) if e.kind() != io::ErrorKind::BrokenPipe => return Err(e),
        _ => {}
    }
    let status = status?;
    if !status.success() {
        return Err(io::Error::other(format!(
            "ffmpeg が失敗しました ({status}): {}",
            stderr_tail(&stderr)
        )));
    }
    written.and(produced)
}

pub fn export_video(
    captures_dir: &Path,
    corrections_dir: &Path,
    exports_dir: &Path,
    id: &str,
    ffmpeg: &Path,
    eye_size: u32,
    mut on_progress: impl FnMut(usize, usize),
) -> io::Result<PathBuf> {
    captures::validate_id(id)?;
    let dir = captures_dir.join(id);
    let meta = read_video_meta(&dir)?;
    // Not taken after building the converter: each queued export would hold its own ~64MiB of LUTs and compete for the cores.
    let _guard = EXPORT_LOCK.lock().unwrap_or_else(PoisonError::into_inner);
    let converter = VideoEquirect::load(corrections_dir, id, meta.width, meta.height, eye_size)?;
    let mut timestamps =
        video_frames::parse_timestamps(&fs::read_to_string(dir.join("timestamps.csv"))?)?;
    let (left_count, right_count) = rayon::join(
        || count_frames(&dir.join("left.mjpeg")),
        || count_frames(&dir.join("right.mjpeg")),
    );
    // Not trusted as is: a recording cut by power loss can list a frame whose JPEG never reached the MJPEG.
    timestamps.left.truncate(left_count?);
    timestamps.right.truncate(right_count?);
    let pairs = video_frames::pair_frames(&timestamps.left, &timestamps.right, meta.fps)?;
    let mut left = open_frames(&dir.join("left.mjpeg"))?;
    let mut right = open_frames(&dir.join("right.mjpeg"))?;

    fs::create_dir_all(exports_dir)?;
    let output = exports_dir.join(format!("{id}_180_LR.mp4"));
    // Not written to `output` directly: a failed export would destroy the previous one.
    let tmp = temp_path(exports_dir);
    let args = ffmpeg_args(eye_size * 2, eye_size, meta.fps, &tmp);
    let result = run_ffmpeg(ffmpeg, &args, |send| {
        on_progress(0, pairs.len());
        for (done, pair) in pairs.iter().enumerate() {
            let (l, r) = rayon::join(|| left.frame(pair.left), || right.frame(pair.right));
            let sbs = converter
                .convert(l?, r?)
                .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
            send(sbs)?;
            on_progress(done + 1, pairs.len());
        }
        Ok(())
    })
    .and_then(|()| fs::rename(&tmp, &output));
    if result.is_err() {
        let _ = fs::remove_file(&tmp);
    }
    result.map(|()| output)
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::Rgb;
    use image::codecs::jpeg::JpegEncoder;
    use std::os::unix::fs::PermissionsExt;
    use std::sync::OnceLock;
    use tempfile::{TempDir, tempdir};

    const ID: &str = "20260101-090000-000";
    const FRAME_W: u32 = 64;
    const FRAME_H: u32 = 48;
    const FPS: u32 = 30;
    const PERIOD_NS: u64 = 1_000_000_000 / FPS as u64;
    const EYE: u32 = 32;
    const RED: Rgb<u8> = Rgb([220, 30, 30]);
    const GREEN: Rgb<u8> = Rgb([30, 200, 30]);
    const BLUE: Rgb<u8> = Rgb([30, 30, 220]);
    const YELLOW: Rgb<u8> = Rgb([220, 220, 30]);

    fn jpeg(color: Rgb<u8>) -> Vec<u8> {
        let mut bytes = Vec::new();
        JpegEncoder::new_with_quality(&mut bytes, 95)
            .encode_image(&RgbImage::from_pixel(FRAME_W, FRAME_H, color))
            .unwrap();
        bytes
    }

    fn timestamps_csv(left: &[u64], right: &[u64]) -> String {
        let mut csv = "camera,frame_index,sensor_timestamp_ns\n".to_string();
        for (camera, timestamps) in [("left", left), ("right", right)] {
            for (i, ns) in timestamps.iter().enumerate() {
                csv.push_str(&format!("{camera},{i},{ns}\n"));
            }
        }
        csv
    }

    fn every_period(count: usize) -> Vec<u64> {
        (0..count as u64)
            .map(|i| 1_000_000 + i * PERIOD_NS)
            .collect()
    }

    struct Library {
        _dir: TempDir,
        captures: PathBuf,
        corrections: PathBuf,
        exports: PathBuf,
    }

    impl Library {
        fn new() -> Self {
            let dir = tempdir().unwrap();
            Self {
                captures: dir.path().join("captures"),
                corrections: dir.path().join("corrections"),
                exports: dir.path().join("exports"),
                _dir: dir,
            }
        }

        fn video_dir(&self) -> PathBuf {
            let dir = self.captures.join(ID);
            fs::create_dir_all(&dir).unwrap();
            dir
        }

        fn write_mjpeg(&self, file: &str, frames: &[Vec<u8>]) {
            fs::write(self.video_dir().join(file), frames.concat()).unwrap();
        }

        fn add_video_with_timestamps(
            &self,
            left: &[Rgb<u8>],
            right: &[Rgb<u8>],
            left_ns: &[u64],
            right_ns: &[u64],
        ) {
            let dir = self.video_dir();
            self.write_mjpeg(
                "left.mjpeg",
                &left.iter().map(|&c| jpeg(c)).collect::<Vec<_>>(),
            );
            self.write_mjpeg(
                "right.mjpeg",
                &right.iter().map(|&c| jpeg(c)).collect::<Vec<_>>(),
            );
            fs::write(
                dir.join("timestamps.csv"),
                timestamps_csv(left_ns, right_ns),
            )
            .unwrap();
            fs::write(
                dir.join("meta.json"),
                format!(
                    r#"{{"schema_version": 2, "kind": "video", "video": {{"width": {FRAME_W}, "height": {FRAME_H}, "fps": {FPS}, "jpeg_quality": 95}}}}"#
                ),
            )
            .unwrap();
        }

        fn add_video(&self, left: &[Rgb<u8>], right: &[Rgb<u8>]) {
            self.add_video_with_timestamps(
                left,
                right,
                &every_period(left.len()),
                &every_period(right.len()),
            );
        }

        fn export_with(
            &self,
            ffmpeg: &Path,
            eye_size: u32,
            on_progress: impl FnMut(usize, usize),
        ) -> io::Result<PathBuf> {
            export_video(
                &self.captures,
                &self.corrections,
                &self.exports,
                ID,
                ffmpeg,
                eye_size,
                on_progress,
            )
        }

        fn export(&self, ffmpeg: &Path) -> io::Result<PathBuf> {
            self.export_with(ffmpeg, EYE, |_, _| {})
        }

        fn output(&self) -> PathBuf {
            self.exports.join(format!("{ID}_180_LR.mp4"))
        }

        fn export_files(&self) -> Vec<String> {
            let Ok(entries) = fs::read_dir(&self.exports) else {
                return Vec::new();
            };
            let mut names: Vec<_> = entries
                .map(|entry| entry.unwrap().file_name().into_string().unwrap())
                .collect();
            names.sort();
            names
        }
    }

    // Not a fresh directory per test: writing an executable while other tests spawn processes can fail its exec with ETXTBSY.
    fn fake_ffmpeg(name: &str) -> PathBuf {
        static DIR: OnceLock<PathBuf> = OnceLock::new();
        let dir = DIR.get_or_init(|| {
            let dir = tempdir().unwrap().keep();
            for (name, script) in [
                ("cat", "for last; do :; done\ncat > \"$last\"\n"),
                (
                    "fail",
                    "cat > /dev/null\necho 'first line' >&2\necho 'Unknown encoder hevc_videotoolbox' >&2\nexit 1\n",
                ),
                ("die", "echo 'died at once' >&2\nexit 1\n"),
            ] {
                let path = dir.join(name);
                fs::write(&path, format!("#!/bin/sh\n{script}")).unwrap();
                fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).unwrap();
            }
            dir
        });
        dir.join(name)
    }

    fn raw_frames(path: &Path, eye_size: u32) -> Vec<RgbImage> {
        let bytes = fs::read(path).unwrap();
        let frame_len = (eye_size * 2 * eye_size * 3) as usize;
        assert_eq!(bytes.len() % frame_len, 0);
        bytes
            .chunks(frame_len)
            .map(|chunk| RgbImage::from_raw(eye_size * 2, eye_size, chunk.to_vec()).unwrap())
            .collect()
    }

    fn assert_color_near(actual: Rgb<u8>, expected: Rgb<u8>, tolerance: u8) {
        assert!(
            actual
                .0
                .iter()
                .zip(expected.0)
                .all(|(&a, e)| a.abs_diff(e) <= tolerance),
            "{actual:?} is not near {expected:?}"
        );
    }

    fn assert_eyes(
        frames: &[RgbImage],
        eye_size: u32,
        expected: &[(Rgb<u8>, Rgb<u8>)],
        tolerance: u8,
    ) {
        assert_eq!(frames.len(), expected.len());
        for (frame, &(left, right)) in frames.iter().zip(expected) {
            let mid = eye_size / 2;
            assert_color_near(*frame.get_pixel(mid, mid), left, tolerance);
            assert_color_near(*frame.get_pixel(eye_size + mid, mid), right, tolerance);
        }
    }

    #[test]
    fn ffmpeg_is_found_on_path_first_then_in_homebrew_locations() {
        let path = OsString::from("/usr/bin:/opt/tools/bin");
        let has = |files: &'static [&'static str]| {
            move |p: &Path| files.iter().any(|f| p == Path::new(f))
        };

        assert_eq!(
            find_ffmpeg(
                Some(&path),
                has(&["/opt/tools/bin/ffmpeg", "/opt/homebrew/bin/ffmpeg"])
            ),
            Some(PathBuf::from("/opt/tools/bin/ffmpeg"))
        );
        assert_eq!(
            find_ffmpeg(
                Some(&path),
                has(&["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"])
            ),
            Some(PathBuf::from("/opt/homebrew/bin/ffmpeg"))
        );
        assert_eq!(
            find_ffmpeg(Some(&path), has(&["/usr/local/bin/ffmpeg"])),
            Some(PathBuf::from("/usr/local/bin/ffmpeg"))
        );
        assert_eq!(
            find_ffmpeg(None, has(&["/opt/homebrew/bin/ffmpeg"])),
            Some(PathBuf::from("/opt/homebrew/bin/ffmpeg"))
        );
    }

    #[test]
    fn ffmpeg_is_not_found_when_missing_everywhere_or_only_in_relative_path_entries() {
        let path = OsString::from("bin::/usr/bin");
        let found = find_ffmpeg(Some(&path), |p| {
            !p.is_absolute() || p == Path::new("ffmpeg")
        });
        assert_eq!(found, None);
        assert_eq!(find_ffmpeg(None, |_| false), None);
    }

    #[test]
    fn ffmpeg_args_encode_raw_rgb_from_stdin_to_hevc_mp4_as_in_adr_0014() {
        let args: Vec<String> = ffmpeg_args(4096, 2048, 30, Path::new("/e/.1.0.tmp"))
            .into_iter()
            .map(|a| a.into_string().unwrap())
            .collect();
        assert_eq!(
            args,
            [
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                "4096x2048",
                "-r",
                "30",
                "-i",
                "-",
                "-vf",
                "scale=out_color_matrix=bt709:out_range=tv,setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv",
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "hevc_videotoolbox",
                "-profile:v",
                "main",
                "-b:v",
                "50M",
                "-tag:v",
                "hvc1",
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                "/e/.1.0.tmp",
            ]
        );
    }

    fn source_of(
        colors: &[Rgb<u8>],
    ) -> (
        FrameSource<impl Iterator<Item = io::Result<Vec<u8>>>>,
        std::rc::Rc<std::cell::Cell<usize>>,
    ) {
        let pulled = std::rc::Rc::new(std::cell::Cell::new(0));
        let counter = pulled.clone();
        let frames = colors
            .iter()
            .map(|&c| Ok(jpeg(c)))
            .collect::<Vec<_>>()
            .into_iter()
            .inspect(move |_| counter.set(counter.get() + 1));
        (FrameSource::new("left.mjpeg".to_string(), frames), pulled)
    }

    #[test]
    fn frame_source_reads_forward_and_reuses_the_frame_for_a_repeated_index() {
        let (mut source, pulled) = source_of(&[RED, GREEN, BLUE, YELLOW]);

        let mut colors = Vec::new();
        for index in [0, 0, 1, 1, 1, 3] {
            colors.push(*source.frame(index).unwrap().get_pixel(0, 0));
        }

        for (actual, expected) in colors
            .into_iter()
            .zip([RED, RED, GREEN, GREEN, GREEN, YELLOW])
        {
            assert_color_near(actual, expected, 12);
        }
        assert_eq!(pulled.get(), 4);
    }

    #[test]
    fn frame_source_reports_a_missing_frame_as_unexpected_eof() {
        let (mut source, _) = source_of(&[RED, GREEN]);

        let err = source.frame(2).unwrap_err();

        assert_eq!(err.kind(), io::ErrorKind::UnexpectedEof);
        assert!(err.to_string().contains("left.mjpeg"), "{err}");
    }

    #[test]
    fn frame_source_refuses_to_go_back() {
        let (mut source, _) = source_of(&[RED, GREEN]);
        source.frame(1).unwrap();

        assert_eq!(
            source.frame(0).unwrap_err().kind(),
            io::ErrorKind::InvalidInput
        );
    }

    #[test]
    fn stderr_tail_keeps_the_last_non_empty_lines() {
        let stderr: String = (1..=15).map(|i| format!("line {i}\n\n")).collect();
        let tail = stderr_tail(stderr.as_bytes());
        let expected: Vec<String> = (6..=15).map(|i| format!("line {i}")).collect();
        assert_eq!(tail, expected.join("\n"));
    }

    #[test]
    fn streams_one_side_by_side_rgb_frame_per_pair_with_left_eye_on_the_left() {
        let library = Library::new();
        library.add_video(&[RED, GREEN, BLUE], &[BLUE, YELLOW, RED]);

        let output = library.export(&fake_ffmpeg("cat")).unwrap();

        assert_eq!(output, library.output());
        assert_eq!(library.export_files(), vec![format!("{ID}_180_LR.mp4")]);
        assert_eyes(
            &raw_frames(&output, EYE),
            EYE,
            &[(RED, BLUE), (GREEN, YELLOW), (BLUE, RED)],
            12,
        );
    }

    #[test]
    fn pair_is_repeated_where_left_frames_were_dropped() {
        let library = Library::new();
        let left_ns = [0, 1, 3].map(|i| i * PERIOD_NS);
        let right_ns = [0, 1, 2, 3].map(|i| i * PERIOD_NS);
        library.add_video_with_timestamps(
            &[RED, GREEN, BLUE],
            &[RED, GREEN, BLUE, YELLOW],
            &left_ns,
            &right_ns,
        );

        let output = library.export(&fake_ffmpeg("cat")).unwrap();

        assert_eyes(
            &raw_frames(&output, EYE),
            EYE,
            &[(RED, RED), (GREEN, GREEN), (GREEN, GREEN), (BLUE, YELLOW)],
            12,
        );
    }

    #[test]
    fn reports_progress_as_pairs_written_out_of_all_pairs() {
        let library = Library::new();
        library.add_video(&[RED, GREEN, BLUE], &[BLUE, YELLOW, RED]);
        let mut progress = Vec::new();

        library
            .export_with(&fake_ffmpeg("cat"), EYE, |done, total| {
                progress.push((done, total))
            })
            .unwrap();

        assert_eq!(progress, [(0, 3), (1, 3), (2, 3), (3, 3)]);
    }

    #[test]
    fn timestamps_beyond_the_frames_in_the_mjpeg_are_ignored() {
        let library = Library::new();
        library.add_video_with_timestamps(
            &[RED, GREEN, BLUE],
            &[RED, GREEN],
            &every_period(4),
            &every_period(4),
        );
        let cut = jpeg(YELLOW);
        library.write_mjpeg(
            "left.mjpeg",
            &[
                jpeg(RED),
                jpeg(GREEN),
                jpeg(BLUE),
                cut[..cut.len() / 2].to_vec(),
            ],
        );

        let output = library.export(&fake_ffmpeg("cat")).unwrap();

        assert_eyes(
            &raw_frames(&output, EYE),
            EYE,
            &[(RED, RED), (GREEN, GREEN), (BLUE, GREEN)],
            12,
        );
    }

    #[test]
    fn ffmpeg_failure_reports_its_stderr_and_keeps_the_previous_export() {
        let library = Library::new();
        library.add_video(&[RED, GREEN], &[BLUE, BLUE]);
        let output = library.export(&fake_ffmpeg("cat")).unwrap();
        let previous = fs::read(&output).unwrap();

        for fake in ["fail", "die"] {
            let err = library.export(&fake_ffmpeg(fake)).unwrap_err();

            let message = err.to_string();
            assert!(
                message.contains("ffmpeg が失敗しました"),
                "{fake}: {message}"
            );
            let expected = if fake == "fail" {
                "first line\nUnknown encoder hevc_videotoolbox"
            } else {
                "died at once"
            };
            assert!(message.contains(expected), "{fake}: {message}");
            assert_eq!(fs::read(&output).unwrap(), previous, "{fake}");
            assert_eq!(
                library.export_files(),
                vec![format!("{ID}_180_LR.mp4")],
                "{fake}"
            );
        }
    }

    #[test]
    fn broken_frame_stops_the_export_and_keeps_the_previous_one() {
        let library = Library::new();
        library.add_video(&[RED, GREEN], &[BLUE, BLUE]);
        let output = library.export(&fake_ffmpeg("cat")).unwrap();
        let previous = fs::read(&output).unwrap();
        let mut broken = jpeg(GREEN);
        let len = broken.len();
        broken[len / 2..len - 2].fill(0x00);
        library.write_mjpeg("left.mjpeg", &[jpeg(RED), broken]);

        let err = library.export(&fake_ffmpeg("cat")).unwrap_err();

        assert_eq!(err.kind(), io::ErrorKind::InvalidData, "{err}");
        assert_eq!(fs::read(&output).unwrap(), previous);
        assert_eq!(library.export_files(), vec![format!("{ID}_180_LR.mp4")]);
    }

    #[test]
    fn ffmpeg_that_cannot_run_is_reported_without_writing_anything() {
        let library = Library::new();
        library.add_video(&[RED], &[BLUE]);

        let err = library
            .export(&library.captures.join("no-such-ffmpeg"))
            .unwrap_err();

        assert_eq!(err.kind(), io::ErrorKind::NotFound);
        assert!(err.to_string().contains("ffmpeg を実行できません"), "{err}");
        assert!(library.export_files().is_empty());
    }

    #[test]
    fn video_without_frames_on_a_camera_is_rejected_without_writing_anything() {
        let library = Library::new();
        library.add_video(&[RED, GREEN], &[]);

        let err = library.export(&fake_ffmpeg("cat")).unwrap_err();

        assert_eq!(err.kind(), io::ErrorKind::InvalidData);
        assert!(library.export_files().is_empty());
    }

    #[test]
    fn invalid_ids_are_rejected() {
        let library = Library::new();
        for id in ["", "..", "../captures", "a/b"] {
            let err = export_video(
                &library.captures,
                &library.corrections,
                &library.exports,
                id,
                &fake_ffmpeg("cat"),
                EYE,
                |_, _| {},
            )
            .unwrap_err();
            assert_eq!(err.kind(), io::ErrorKind::InvalidInput, "id {id:?}");
        }
    }

    fn hevc_videotoolbox_ffmpeg() -> Option<(PathBuf, PathBuf)> {
        let ffmpeg = ffmpeg_path().ok()?;
        let ffprobe = ffmpeg.with_file_name("ffprobe");
        let encoders = Command::new(&ffmpeg)
            .args(["-hide_banner", "-encoders"])
            .output()
            .ok()?;
        (ffprobe.is_file()
            && String::from_utf8_lossy(&encoders.stdout).contains("hevc_videotoolbox"))
        .then_some((ffmpeg, ffprobe))
    }

    fn probe(ffprobe: &Path, path: &Path) -> serde_json::Value {
        let output = Command::new(ffprobe)
            .args([
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
            ])
            .arg(path)
            .output()
            .unwrap();
        assert!(output.status.success());
        serde_json::from_slice(&output.stdout).unwrap()
    }

    fn decode_video(ffmpeg: &Path, path: &Path, raw: &Path) {
        let status = Command::new(ffmpeg)
            .args(["-v", "error", "-y", "-i"])
            .arg(path)
            .args(["-f", "rawvideo", "-pix_fmt", "rgb24"])
            .arg(raw)
            .status()
            .unwrap();
        assert!(status.success());
    }

    #[test]
    fn real_ffmpeg_writes_hevc_mp4_with_left_eye_on_the_left() {
        let Some((ffmpeg, ffprobe)) = hevc_videotoolbox_ffmpeg() else {
            eprintln!("skipped: ffmpeg with hevc_videotoolbox is not available");
            return;
        };
        let library = Library::new();
        library.add_video(&[RED, GREEN, BLUE, YELLOW], &[BLUE, YELLOW, RED, GREEN]);
        let eye = 64;

        let output = library.export_with(&ffmpeg, eye, |_, _| {}).unwrap();

        let probed = probe(&ffprobe, &output);
        assert!(
            probed["format"]["format_name"]
                .as_str()
                .unwrap()
                .contains("mp4"),
            "{probed}"
        );
        let stream = &probed["streams"][0];
        assert_eq!(probed["streams"].as_array().unwrap().len(), 1, "{probed}");
        assert_eq!(stream["codec_name"], "hevc");
        assert_eq!(stream["codec_tag_string"], "hvc1");
        assert_eq!(stream["profile"], "Main");
        assert_eq!(stream["pix_fmt"], "yuv420p");
        assert_eq!(stream["width"], eye * 2);
        assert_eq!(stream["height"], eye);
        assert_eq!(stream["r_frame_rate"], format!("{FPS}/1"));
        assert_eq!(stream["nb_frames"], "4");
        for key in ["color_space", "color_primaries", "color_transfer"] {
            assert_eq!(stream[key], "bt709", "{key}");
        }
        assert_eq!(stream["color_range"], "tv");
        let raw = library.exports.join("decoded.rgb");
        decode_video(&ffmpeg, &output, &raw);
        assert_eyes(
            &raw_frames(&raw, eye),
            eye,
            &[(RED, BLUE), (GREEN, YELLOW), (BLUE, RED), (YELLOW, GREEN)],
            24,
        );
    }
}
