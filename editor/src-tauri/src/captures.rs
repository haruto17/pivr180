use crate::video_frames::MjpegFrames;
use image::codecs::jpeg::JpegEncoder;
use image::{DynamicImage, ImageFormat, ImageReader};
use serde::{Deserialize, Serialize};
use std::fs::{self, File};
use std::io::{self, BufWriter, Cursor, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Condvar, Mutex, PoisonError};
use std::thread;

pub const THUMBNAIL_MAX_SIDE: u32 = 320;
pub const PREVIEW_MAX_SIDE: u32 = 1024;
const THUMBNAIL_QUALITY: u8 = 85;

static TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);
static GENERATING: (Mutex<usize>, Condvar) = (Mutex::new(0), Condvar::new());

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Side {
    Left,
    Right,
}

impl Side {
    fn name(self) -> &'static str {
        match self {
            Side::Left => "left",
            Side::Right => "right",
        }
    }

    fn image_file(self) -> String {
        format!("{}.jpg", self.name())
    }

    fn source_file(self, kind: CaptureKind) -> String {
        match kind {
            CaptureKind::Photo => self.image_file(),
            CaptureKind::Video => format!("{}.mjpeg", self.name()),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum CaptureKind {
    Photo,
    Video,
}

impl CaptureKind {
    fn of(meta: Option<&serde_json::Value>) -> Self {
        if meta.is_some_and(|meta| meta["kind"] == "video") {
            CaptureKind::Video
        } else {
            CaptureKind::Photo
        }
    }

    fn required_files(self) -> &'static [&'static str] {
        match self {
            CaptureKind::Photo => &["left.jpg", "right.jpg"],
            CaptureKind::Video => &["left.mjpeg", "right.mjpeg", "timestamps.csv"],
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CaptureSummary {
    pub id: String,
    pub kind: CaptureKind,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub duration_ns: Option<u64>,
}

fn is_valid_id(id: &str) -> bool {
    !id.is_empty()
        && id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

pub(crate) fn validate_id(id: &str) -> io::Result<()> {
    if is_valid_id(id) {
        Ok(())
    } else {
        Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("撮影 ID が不正です: {id}"),
        ))
    }
}

fn read_meta(dir: &Path) -> Option<serde_json::Value> {
    fs::read(dir.join("meta.json"))
        .ok()
        .and_then(|meta| serde_json::from_slice(&meta).ok())
}

pub fn is_video_capture(dir: &Path) -> bool {
    CaptureKind::of(read_meta(dir).as_ref()) == CaptureKind::Video
}

pub fn list_captures(captures_dir: &Path) -> io::Result<Vec<CaptureSummary>> {
    let entries = match fs::read_dir(captures_dir) {
        Ok(entries) => entries,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(e) => return Err(e),
    };
    let mut captures = Vec::new();
    for entry in entries {
        let entry = entry?;
        let Ok(id) = entry.file_name().into_string() else {
            continue;
        };
        let dir = entry.path();
        if !is_valid_id(&id) || !dir.is_dir() {
            continue;
        }
        let meta = read_meta(&dir);
        let kind = CaptureKind::of(meta.as_ref());
        if !kind
            .required_files()
            .iter()
            .all(|file| dir.join(file).is_file())
        {
            continue;
        }
        let duration_ns = match (kind, &meta) {
            (CaptureKind::Video, Some(meta)) => meta["recording"]["duration_ns"].as_u64(),
            _ => None,
        };
        captures.push(CaptureSummary {
            id,
            kind,
            duration_ns,
        });
    }
    captures.sort_unstable_by(|a, b| b.id.cmp(&a.id));
    Ok(captures)
}

pub fn thumbnail(
    captures_dir: &Path,
    cache_dir: &Path,
    id: &str,
    side: Side,
) -> io::Result<PathBuf> {
    downscaled(
        captures_dir,
        &cache_dir
            .join("thumbnails")
            .join(captures_dir_key(captures_dir)?),
        THUMBNAIL_MAX_SIDE,
        id,
        side,
    )
}

pub struct Preview {
    pub path: PathBuf,
    pub width: u32,
    pub height: u32,
}

pub fn preview(captures_dir: &Path, cache_dir: &Path, id: &str, side: Side) -> io::Result<Preview> {
    let path = downscaled(
        captures_dir,
        &cache_dir
            .join("previews")
            .join(captures_dir_key(captures_dir)?),
        PREVIEW_MAX_SIDE,
        id,
        side,
    )?;
    let (source, kind) = source_path(captures_dir, id, side)?;
    let (width, height) = match kind {
        CaptureKind::Photo => image::image_dimensions(&source),
        CaptureKind::Video => {
            ImageReader::with_format(Cursor::new(first_frame(&source)?), ImageFormat::Jpeg)
                .into_dimensions()
        }
    }
    .map_err(io::Error::other)?;
    Ok(Preview {
        path,
        width,
        height,
    })
}

// Not std's DefaultHasher: its output may change between Rust releases, while FNV-1a is fixed.
fn captures_dir_key(captures_dir: &Path) -> io::Result<String> {
    let path = std::path::absolute(captures_dir)?;
    let hash = path
        .as_os_str()
        .as_encoded_bytes()
        .iter()
        .fold(0xcbf2_9ce4_8422_2325_u64, |hash, &byte| {
            (hash ^ u64::from(byte)).wrapping_mul(0x0000_0100_0000_01b3)
        });
    Ok(format!("{hash:016x}"))
}

fn downscaled(
    captures_dir: &Path,
    cache_dir: &Path,
    max_side: u32,
    id: &str,
    side: Side,
) -> io::Result<PathBuf> {
    let (source, kind) = source_path(captures_dir, id, side)?;
    let source_modified = fs::metadata(&source)?.modified()?;
    let cached = cache_dir.join(id).join(side.image_file());
    match fs::metadata(&cached) {
        Ok(meta) if meta.modified()? >= source_modified => return Ok(cached),
        Ok(_) => {}
        Err(e) if e.kind() == io::ErrorKind::NotFound => {}
        Err(e) => return Err(e),
    }
    let _slot = GenerationSlot::acquire();
    generate(&source, kind, &cached, max_side)?;
    Ok(cached)
}

fn source_path(captures_dir: &Path, id: &str, side: Side) -> io::Result<(PathBuf, CaptureKind)> {
    validate_id(id)?;
    let dir = captures_dir.join(id);
    let kind = CaptureKind::of(read_meta(&dir).as_ref());
    Ok((dir.join(side.source_file(kind)), kind))
}

fn first_frame(mjpeg: &Path) -> io::Result<Vec<u8>> {
    MjpegFrames::new(File::open(mjpeg)?)
        .next()
        .unwrap_or_else(|| {
            Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!("{}: フレームがありません", mjpeg.display()),
            ))
        })
}

fn decode(source: &Path, kind: CaptureKind) -> io::Result<DynamicImage> {
    match kind {
        CaptureKind::Photo => image::open(source),
        CaptureKind::Video => {
            image::load_from_memory_with_format(&first_frame(source)?, ImageFormat::Jpeg)
        }
    }
    .map_err(io::Error::other)
}

fn generate(source: &Path, kind: CaptureKind, cached: &Path, max_side: u32) -> io::Result<()> {
    let image = decode(source, kind)?;
    let thumbnail = image.thumbnail(max_side, max_side).into_rgb8();
    let dir = cached.parent().expect("cached thumbnail path has a parent");
    fs::create_dir_all(dir)?;
    // Not written to `cached` directly: a concurrent reader could be served a half-written file.
    let tmp = dir.join(format!(
        ".{}.{}.tmp",
        std::process::id(),
        TEMP_COUNTER.fetch_add(1, Ordering::Relaxed)
    ));
    let result = File::create(&tmp)
        .and_then(|file| {
            let mut writer = BufWriter::new(file);
            JpegEncoder::new_with_quality(&mut writer, THUMBNAIL_QUALITY)
                .encode_image(&thumbnail)
                .map_err(io::Error::other)?;
            writer.flush()
        })
        .and_then(|()| fs::rename(&tmp, cached));
    if result.is_err() {
        let _ = fs::remove_file(&tmp);
    }
    result
}

// Not left to spawn_blocking alone: it would decode every requested image at once, ~37MB of pixels each.
struct GenerationSlot;

impl GenerationSlot {
    fn acquire() -> Self {
        let limit = thread::available_parallelism().map_or(2, |n| n.get());
        let (count, released) = &GENERATING;
        let mut count = count.lock().unwrap_or_else(PoisonError::into_inner);
        while *count >= limit {
            count = released.wait(count).unwrap_or_else(PoisonError::into_inner);
        }
        *count += 1;
        Self
    }
}

impl Drop for GenerationSlot {
    fn drop(&mut self) {
        let (count, released) = &GENERATING;
        *count.lock().unwrap_or_else(PoisonError::into_inner) -= 1;
        released.notify_one();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::{GenericImageView, RgbImage};
    use std::time::{Duration, SystemTime};
    use tempfile::tempdir;

    fn write_jpeg(path: &Path, width: u32, height: u32) {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        RgbImage::from_pixel(width, height, image::Rgb([200, 100, 50]))
            .save(path)
            .unwrap();
    }

    fn add_capture(captures: &Path, id: &str) {
        write_jpeg(&captures.join(id).join("left.jpg"), 640, 480);
        write_jpeg(&captures.join(id).join("right.jpg"), 640, 480);
    }

    fn jpeg_bytes(width: u32, height: u32) -> Vec<u8> {
        let mut bytes = Vec::new();
        RgbImage::from_pixel(width, height, image::Rgb([50, 100, 200]))
            .write_to(&mut Cursor::new(&mut bytes), ImageFormat::Jpeg)
            .unwrap();
        bytes
    }

    fn write_mjpeg(path: &Path, frames: &[(u32, u32)]) {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        let bytes: Vec<u8> = frames
            .iter()
            .flat_map(|&(width, height)| jpeg_bytes(width, height))
            .collect();
        fs::write(path, bytes).unwrap();
    }

    fn add_video(captures: &Path, id: &str, meta: &str) {
        let dir = captures.join(id);
        write_mjpeg(&dir.join("left.mjpeg"), &[(2028, 1520), (480, 640)]);
        write_mjpeg(&dir.join("right.mjpeg"), &[(2028, 1520), (480, 640)]);
        fs::write(
            dir.join("timestamps.csv"),
            "camera,frame_index,sensor_timestamp_ns\n",
        )
        .unwrap();
        fs::write(dir.join("meta.json"), meta).unwrap();
    }

    const VIDEO_META: &str =
        r#"{"schema_version": 2, "kind": "video", "recording": {"duration_ns": 83400000000}}"#;

    fn ids(captures: Vec<CaptureSummary>) -> Vec<String> {
        captures.into_iter().map(|capture| capture.id).collect()
    }

    fn dimensions(path: &Path) -> (u32, u32) {
        image::open(path).unwrap().dimensions()
    }

    fn set_modified(path: &Path, time: SystemTime) {
        File::options()
            .write(true)
            .open(path)
            .unwrap()
            .set_modified(time)
            .unwrap();
    }

    #[test]
    fn missing_captures_dir_lists_nothing() {
        let dir = tempdir().unwrap();
        assert_eq!(
            list_captures(&dir.path().join("captures")).unwrap(),
            Vec::<CaptureSummary>::new()
        );
    }

    #[test]
    fn lists_complete_captures_newest_first() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        add_capture(&captures, "20260101-090000-000");
        add_capture(&captures, "20260301-120000-500");
        add_capture(&captures, "20260201-100000-000");
        assert_eq!(
            ids(list_captures(&captures).unwrap()),
            vec![
                "20260301-120000-500",
                "20260201-100000-000",
                "20260101-090000-000"
            ]
        );
    }

    #[test]
    fn listing_skips_incomplete_folders_files_and_unexpected_names() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        add_capture(&captures, "20260101-090000-000");
        write_jpeg(&captures.join("20260102-090000-000").join("left.jpg"), 8, 8);
        write_jpeg(
            &captures.join("20260103-090000-000").join("right.jpg"),
            8,
            8,
        );
        fs::write(captures.join("20260104-090000-000"), "not a folder").unwrap();
        add_capture(&captures, ".hidden");
        assert_eq!(
            ids(list_captures(&captures).unwrap()),
            vec!["20260101-090000-000"]
        );
    }

    #[test]
    fn only_meta_of_kind_video_marks_a_video_capture() {
        let dir = tempdir().unwrap();
        for (name, meta, video) in [
            ("video", r#"{"schema_version": 2, "kind": "video"}"#, true),
            ("photo", r#"{"schema_version": 2, "kind": "photo"}"#, false),
            ("v1", r#"{"schema_version": 1}"#, false),
            ("partial", r#"{"schema_version": 2, "ki"#, false),
        ] {
            fs::create_dir_all(dir.path().join(name)).unwrap();
            fs::write(dir.path().join(name).join("meta.json"), meta).unwrap();
            assert_eq!(is_video_capture(&dir.path().join(name)), video, "{name}");
        }
        assert!(!is_video_capture(&dir.path().join("missing")));
    }

    #[test]
    fn listing_tells_videos_with_their_duration_from_v1_and_v2_photos() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        add_video(&captures, "20260103-090000-000", VIDEO_META);
        add_capture(&captures, "20260102-090000-000");
        fs::write(
            captures.join("20260102-090000-000").join("meta.json"),
            r#"{"schema_version": 2, "kind": "photo"}"#,
        )
        .unwrap();
        add_capture(&captures, "20260101-090000-000");
        fs::write(
            captures.join("20260101-090000-000").join("meta.json"),
            r#"{"schema_version": 1}"#,
        )
        .unwrap();

        assert_eq!(
            list_captures(&captures).unwrap(),
            vec![
                CaptureSummary {
                    id: "20260103-090000-000".into(),
                    kind: CaptureKind::Video,
                    duration_ns: Some(83_400_000_000),
                },
                CaptureSummary {
                    id: "20260102-090000-000".into(),
                    kind: CaptureKind::Photo,
                    duration_ns: None,
                },
                CaptureSummary {
                    id: "20260101-090000-000".into(),
                    kind: CaptureKind::Photo,
                    duration_ns: None,
                },
            ]
        );
    }

    #[test]
    fn listing_skips_videos_missing_a_file_or_their_meta() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        add_video(&captures, "20260101-090000-000", VIDEO_META);
        for (id, missing) in [
            ("20260102-090000-000", "left.mjpeg"),
            ("20260103-090000-000", "right.mjpeg"),
            ("20260104-090000-000", "timestamps.csv"),
            ("20260105-090000-000", "meta.json"),
        ] {
            add_video(&captures, id, VIDEO_META);
            fs::remove_file(captures.join(id).join(missing)).unwrap();
        }
        add_video(
            &captures,
            "20260106-090000-000",
            r#"{"schema_version": 2, "ki"#,
        );

        assert_eq!(
            ids(list_captures(&captures).unwrap()),
            vec!["20260101-090000-000"]
        );
    }

    #[test]
    fn video_without_a_duration_is_listed_without_one() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        add_video(&captures, "20260101-090000-000", r#"{"kind": "video"}"#);

        let listed = list_captures(&captures).unwrap();

        assert_eq!(listed[0].kind, CaptureKind::Video);
        assert_eq!(listed[0].duration_ns, None);
    }

    #[test]
    fn capture_summary_is_sent_in_camel_case_without_a_duration_for_photos() {
        let video = CaptureSummary {
            id: "20260101-090000-000".into(),
            kind: CaptureKind::Video,
            duration_ns: Some(1_500_000_000),
        };
        let photo = CaptureSummary {
            id: "20260101-090000-000".into(),
            kind: CaptureKind::Photo,
            duration_ns: None,
        };

        assert_eq!(
            serde_json::to_value(video).unwrap(),
            serde_json::json!({"id": "20260101-090000-000", "kind": "video", "durationNs": 1_500_000_000u64})
        );
        assert_eq!(
            serde_json::to_value(photo).unwrap(),
            serde_json::json!({"id": "20260101-090000-000", "kind": "photo"})
        );
    }

    #[test]
    fn video_thumbnail_and_preview_come_from_the_first_mjpeg_frame() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_video(&captures, id, VIDEO_META);

        let thumbnail = thumbnail(&captures, &cache, id, Side::Right).unwrap();
        let preview = preview(&captures, &cache, id, Side::Left).unwrap();

        assert_eq!(dimensions(&thumbnail), (320, 240));
        assert_eq!(dimensions(&preview.path), (1024, 767));
        assert_eq!((preview.width, preview.height), (2028, 1520));
    }

    #[test]
    fn video_thumbnail_is_regenerated_when_the_mjpeg_is_newer_than_cache() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_video(&captures, id, VIDEO_META);
        let cached = thumbnail(&captures, &cache, id, Side::Left).unwrap();
        let source = captures.join(id).join("left.mjpeg");
        write_mjpeg(&source, &[(480, 640)]);
        set_modified(
            &source,
            fs::metadata(&cached).unwrap().modified().unwrap() + Duration::from_secs(10),
        );

        thumbnail(&captures, &cache, id, Side::Left).unwrap();

        assert_eq!(dimensions(&cached), (240, 320));
    }

    #[test]
    fn video_thumbnail_of_an_mjpeg_without_frames_is_invalid_data() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_video(&captures, id, VIDEO_META);
        fs::write(captures.join(id).join("left.mjpeg"), "").unwrap();

        let err = thumbnail(&captures, &cache, id, Side::Left).unwrap_err();

        assert_eq!(err.kind(), io::ErrorKind::InvalidData);
    }

    #[test]
    fn side_accepts_only_left_and_right() {
        assert_eq!(
            serde_json::from_str::<Side>("\"left\"").unwrap(),
            Side::Left
        );
        assert_eq!(
            serde_json::from_str::<Side>("\"right\"").unwrap(),
            Side::Right
        );
        assert!(serde_json::from_str::<Side>("\"meta\"").is_err());
        assert!(serde_json::from_str::<Side>("\"../left\"").is_err());
    }

    #[test]
    fn thumbnail_rejects_ids_that_could_escape_captures_dir() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("library").join("captures");
        let cache = dir.path().join("cache");
        write_jpeg(&dir.path().join("library").join("left.jpg"), 8, 8);
        for id in ["", ".", "..", "../captures", "a/b", "a\\b", "/etc"] {
            let err = thumbnail(&captures, &cache, id, Side::Left).unwrap_err();
            assert_eq!(err.kind(), io::ErrorKind::InvalidInput, "id {id:?}");
        }
        assert!(!cache.exists());
    }

    #[test]
    fn thumbnail_of_missing_capture_is_not_found() {
        let dir = tempdir().unwrap();
        let cache = dir.path().join("cache");
        let err = thumbnail(
            &dir.path().join("captures"),
            &cache,
            "20260101-090000-000",
            Side::Left,
        )
        .unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::NotFound);
        assert!(!cache.exists());
    }

    #[test]
    fn thumbnail_is_downscaled_into_cache_without_touching_captures() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_capture(&captures, id);

        let cached = thumbnail(&captures, &cache, id, Side::Right).unwrap();

        assert_eq!(
            cached,
            cache
                .join("thumbnails")
                .join(captures_dir_key(&captures).unwrap())
                .join(id)
                .join("right.jpg")
        );
        assert_eq!(dimensions(&cached), (320, 240));
        let mut capture_files: Vec<_> = fs::read_dir(captures.join(id))
            .unwrap()
            .map(|entry| entry.unwrap().file_name())
            .collect();
        capture_files.sort();
        assert_eq!(capture_files, vec!["left.jpg", "right.jpg"]);
        let cache_files: Vec<_> = fs::read_dir(cached.parent().unwrap())
            .unwrap()
            .map(|entry| entry.unwrap().file_name())
            .collect();
        assert_eq!(cache_files, vec!["right.jpg"]);
    }

    #[test]
    fn cached_thumbnail_is_reused_while_source_is_unchanged() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_capture(&captures, id);
        let cached = thumbnail(&captures, &cache, id, Side::Left).unwrap();
        let marker = b"cached thumbnail".to_vec();
        fs::write(&cached, &marker).unwrap();
        let modified = fs::metadata(&cached).unwrap().modified().unwrap();

        assert_eq!(
            thumbnail(&captures, &cache, id, Side::Left).unwrap(),
            cached
        );

        assert_eq!(fs::read(&cached).unwrap(), marker);
        assert_eq!(fs::metadata(&cached).unwrap().modified().unwrap(), modified);
    }

    #[test]
    fn thumbnail_is_regenerated_when_source_is_newer_than_cache() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_capture(&captures, id);
        let cached = thumbnail(&captures, &cache, id, Side::Left).unwrap();
        let source = captures.join(id).join("left.jpg");
        write_jpeg(&source, 480, 640);
        set_modified(
            &source,
            fs::metadata(&cached).unwrap().modified().unwrap() + Duration::from_secs(10),
        );

        thumbnail(&captures, &cache, id, Side::Left).unwrap();

        assert_eq!(dimensions(&cached), (240, 320));
    }

    #[test]
    fn thumbnails_of_same_id_in_different_captures_dirs_are_cached_separately() {
        let dir = tempdir().unwrap();
        let first = dir.path().join("first").join("captures");
        let second = dir.path().join("second").join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        write_jpeg(&first.join(id).join("left.jpg"), 640, 480);
        write_jpeg(&second.join(id).join("left.jpg"), 480, 640);
        let first_thumbnail = thumbnail(&first, &cache, id, Side::Left).unwrap();
        set_modified(
            &second.join(id).join("left.jpg"),
            fs::metadata(&first_thumbnail).unwrap().modified().unwrap() - Duration::from_secs(10),
        );

        let second_thumbnail = thumbnail(&second, &cache, id, Side::Left).unwrap();

        assert_ne!(second_thumbnail, first_thumbnail);
        assert_eq!(dimensions(&second_thumbnail), (240, 320));
        assert_eq!(dimensions(&first_thumbnail), (320, 240));
    }

    #[test]
    fn preview_rejects_ids_that_could_escape_captures_dir() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("library").join("captures");
        let cache = dir.path().join("cache");
        write_jpeg(&dir.path().join("library").join("left.jpg"), 8, 8);
        for id in ["", ".", "..", "../captures", "a/b", "a\\b", "/etc"] {
            let err = preview(&captures, &cache, id, Side::Left).err().unwrap();
            assert_eq!(err.kind(), io::ErrorKind::InvalidInput, "id {id:?}");
        }
        assert!(!cache.exists());
    }

    #[test]
    fn preview_of_missing_capture_is_not_found() {
        let dir = tempdir().unwrap();
        let cache = dir.path().join("cache");
        let err = preview(
            &dir.path().join("captures"),
            &cache,
            "20260101-090000-000",
            Side::Left,
        )
        .err()
        .unwrap();
        assert_eq!(err.kind(), io::ErrorKind::NotFound);
        assert!(!cache.exists());
    }

    #[test]
    fn preview_is_downscaled_to_long_side_1024_and_reports_original_size() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        write_jpeg(&captures.join(id).join("left.jpg"), 2048, 1536);
        write_jpeg(&captures.join(id).join("right.jpg"), 2048, 1536);

        let preview = preview(&captures, &cache, id, Side::Left).unwrap();

        assert_eq!(
            preview.path,
            cache
                .join("previews")
                .join(captures_dir_key(&captures).unwrap())
                .join(id)
                .join("left.jpg")
        );
        assert_eq!(dimensions(&preview.path), (1024, 768));
        assert_eq!((preview.width, preview.height), (2048, 1536));
        let mut capture_files: Vec<_> = fs::read_dir(captures.join(id))
            .unwrap()
            .map(|entry| entry.unwrap().file_name())
            .collect();
        capture_files.sort();
        assert_eq!(capture_files, vec!["left.jpg", "right.jpg"]);
    }

    #[test]
    fn preview_and_thumbnail_are_cached_separately() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_capture(&captures, id);

        let thumbnail = thumbnail(&captures, &cache, id, Side::Right).unwrap();
        let preview = preview(&captures, &cache, id, Side::Right).unwrap();

        assert_eq!(dimensions(&thumbnail), (320, 240));
        assert_eq!(dimensions(&preview.path), (1024, 768));
    }

    #[test]
    fn cached_preview_is_reused_while_source_is_unchanged() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_capture(&captures, id);
        let cached = preview(&captures, &cache, id, Side::Left).unwrap().path;
        let marker = b"cached preview".to_vec();
        fs::write(&cached, &marker).unwrap();

        assert_eq!(
            preview(&captures, &cache, id, Side::Left).unwrap().path,
            cached
        );

        assert_eq!(fs::read(&cached).unwrap(), marker);
    }

    #[test]
    fn preview_is_regenerated_when_source_is_newer_than_cache() {
        let dir = tempdir().unwrap();
        let captures = dir.path().join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        add_capture(&captures, id);
        let cached = preview(&captures, &cache, id, Side::Left).unwrap().path;
        let source = captures.join(id).join("left.jpg");
        write_jpeg(&source, 1536, 2048);
        set_modified(
            &source,
            fs::metadata(&cached).unwrap().modified().unwrap() + Duration::from_secs(10),
        );

        let preview = preview(&captures, &cache, id, Side::Left).unwrap();

        assert_eq!(dimensions(&cached), (768, 1024));
        assert_eq!((preview.width, preview.height), (1536, 2048));
    }

    #[test]
    fn previews_of_same_id_in_different_captures_dirs_are_cached_separately() {
        let dir = tempdir().unwrap();
        let first = dir.path().join("first").join("captures");
        let second = dir.path().join("second").join("captures");
        let cache = dir.path().join("cache");
        let id = "20260101-090000-000";
        write_jpeg(&first.join(id).join("left.jpg"), 2048, 1536);
        write_jpeg(&second.join(id).join("left.jpg"), 1536, 2048);
        let first_preview = preview(&first, &cache, id, Side::Left).unwrap();
        set_modified(
            &second.join(id).join("left.jpg"),
            fs::metadata(&first_preview.path)
                .unwrap()
                .modified()
                .unwrap()
                - Duration::from_secs(10),
        );

        let second_preview = preview(&second, &cache, id, Side::Left).unwrap();

        assert_ne!(second_preview.path, first_preview.path);
        assert_eq!(dimensions(&second_preview.path), (768, 1024));
        assert_eq!((second_preview.width, second_preview.height), (1536, 2048));
        assert_eq!(dimensions(&first_preview.path), (1024, 768));
    }

    #[test]
    fn captures_dir_key_is_a_fixed_hex_digest_of_the_absolute_path() {
        let key = captures_dir_key(Path::new("/library/captures")).unwrap();

        assert_eq!(key.len(), 16);
        assert!(key.chars().all(|c| c.is_ascii_hexdigit()));
        assert_eq!(
            key,
            captures_dir_key(Path::new("/library/captures")).unwrap()
        );
        assert_ne!(key, captures_dir_key(Path::new("/other/captures")).unwrap());
    }
}
