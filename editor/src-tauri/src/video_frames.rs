use std::io::{self, BufRead, BufReader, Read};

const TIMESTAMPS_HEADER: &str = "camera,frame_index,sensor_timestamp_ns";

const SOI: u8 = 0xD8;
const EOI: u8 = 0xD9;
const SOS: u8 = 0xDA;
const TEM: u8 = 0x01;
const RST0: u8 = 0xD0;
const RST7: u8 = 0xD7;

#[derive(Debug, Default, PartialEq, Eq)]
pub struct FrameTimestamps {
    pub left: Vec<u64>,
    pub right: Vec<u64>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FramePair {
    pub left: usize,
    pub right: usize,
}

fn invalid_data(message: String) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

fn invalid_timestamps(reason: impl std::fmt::Display) -> io::Error {
    invalid_data(format!("timestamps.csv が不正です: {reason}"))
}

pub fn parse_timestamps(csv: &str) -> io::Result<FrameTimestamps> {
    // Not parsed when it lacks the trailing LF: a line cut by power loss can still look valid, e.g. with digits missing from the timestamp.
    let complete = csv.rfind('\n').map_or("", |end| &csv[..=end]);
    let mut lines = complete.lines();
    if lines.next() != Some(TIMESTAMPS_HEADER) {
        return Err(invalid_timestamps("ヘッダーが不正です"));
    }
    let mut left = Vec::new();
    let mut right = Vec::new();
    for (i, line) in lines.enumerate() {
        let line_number = i + 2;
        let invalid_row = || invalid_timestamps(format!("{line_number} 行目の形式が不正です"));
        let fields: Vec<&str> = line.split(',').collect();
        let [camera, frame_index, timestamp_ns] = fields[..] else {
            return Err(invalid_row());
        };
        let frame_index: usize = frame_index.parse().map_err(|_| invalid_row())?;
        let timestamp_ns: u64 = timestamp_ns.parse().map_err(|_| invalid_row())?;
        match camera {
            "left" => left.push((frame_index, timestamp_ns)),
            "right" => right.push((frame_index, timestamp_ns)),
            _ => return Err(invalid_row()),
        }
    }
    Ok(FrameTimestamps {
        left: in_frame_order("left", left)?,
        right: in_frame_order("right", right)?,
    })
}

fn in_frame_order(camera: &str, mut rows: Vec<(usize, u64)>) -> io::Result<Vec<u64>> {
    rows.sort_unstable();
    if rows.iter().enumerate().any(|(i, &(index, _))| i != index) {
        return Err(invalid_timestamps(format!(
            "{camera} の frame_index が 0 から 1 ずつ並んでいません"
        )));
    }
    if rows.windows(2).any(|pair| pair[0].1 >= pair[1].1) {
        return Err(invalid_timestamps(format!(
            "{camera} のセンサー時刻が frame_index の順に増えていません"
        )));
    }
    Ok(rows
        .into_iter()
        .map(|(_, timestamp_ns)| timestamp_ns)
        .collect())
}

pub fn pair_frames(left: &[u64], right: &[u64], fps: u32) -> io::Result<Vec<FramePair>> {
    if left.is_empty() || right.is_empty() {
        return Err(invalid_data(format!(
            "左右どちらかのフレームがありません（左 {} 枚、右 {} 枚）",
            left.len(),
            right.len()
        )));
    }
    if fps == 0 {
        return Err(invalid_data("fps が 0 です".to_string()));
    }
    let period_ns = 1e9 / f64::from(fps);
    let mut pairs = Vec::with_capacity(left.len());
    let mut previous_ns: Option<u64> = None;
    for (left_index, &left_ns) in left.iter().enumerate() {
        if let (Some(previous_ns), Some(&previous_pair)) = (previous_ns, pairs.last()) {
            let gap_ns = left_ns.saturating_sub(previous_ns) as f64;
            if gap_ns > 1.5 * period_ns {
                let repeats = (gap_ns / period_ns).round() as usize - 1;
                pairs.extend(std::iter::repeat_n(previous_pair, repeats));
            }
        }
        pairs.push(FramePair {
            left: left_index,
            right: nearest_index(right, left_ns),
        });
        previous_ns = Some(left_ns);
    }
    Ok(pairs)
}

fn nearest_index(sorted_ns: &[u64], target_ns: u64) -> usize {
    let after = sorted_ns.partition_point(|&ns| ns < target_ns);
    if after == 0 {
        return 0;
    }
    if after == sorted_ns.len() {
        return after - 1;
    }
    let before = after - 1;
    if target_ns - sorted_ns[before] <= sorted_ns[after] - target_ns {
        before
    } else {
        after
    }
}

pub struct MjpegFrames<R> {
    reader: BufReader<R>,
    finished: bool,
}

impl<R: Read> MjpegFrames<R> {
    pub fn new(reader: R) -> Self {
        Self {
            reader: BufReader::new(reader),
            finished: false,
        }
    }
}

impl<R: Read> Iterator for MjpegFrames<R> {
    type Item = io::Result<Vec<u8>>;

    fn next(&mut self) -> Option<Self::Item> {
        if self.finished {
            return None;
        }
        match self.reader.fill_buf() {
            Ok([]) => {
                self.finished = true;
                return None;
            }
            Ok(_) => {}
            Err(e) => {
                self.finished = true;
                return Some(Err(e));
            }
        }
        let mut frame = Vec::new();
        match read_jpeg(&mut self.reader, &mut frame) {
            Ok(()) => Some(Ok(frame)),
            Err(e) => {
                self.finished = true;
                if e.kind() == io::ErrorKind::UnexpectedEof {
                    None
                } else {
                    Some(Err(e))
                }
            }
        }
    }
}

fn invalid_mjpeg(reason: &str) -> io::Error {
    invalid_data(format!("MJPEG が不正です: {reason}"))
}

// Not a plain search for FF D9: an EXIF thumbnail in APP1 carries its own SOI and EOI.
fn read_jpeg(reader: &mut impl BufRead, frame: &mut Vec<u8>) -> io::Result<()> {
    read_into(reader, frame, 2)?;
    if frame[..] != [0xFF, SOI] {
        return Err(invalid_mjpeg("フレームが SOI で始まっていません"));
    }
    let mut marker = read_marker(reader, frame)?;
    loop {
        match marker {
            EOI => return Ok(()),
            TEM | RST0..=RST7 => marker = read_marker(reader, frame)?,
            _ => {
                let start = frame.len();
                read_into(reader, frame, 2)?;
                let length = usize::from(u16::from_be_bytes([frame[start], frame[start + 1]]));
                if length < 2 {
                    return Err(invalid_mjpeg("セグメントの長さが不正です"));
                }
                read_into(reader, frame, length - 2)?;
                marker = if marker == SOS {
                    read_entropy_coded_data(reader, frame)?
                } else {
                    read_marker(reader, frame)?
                };
            }
        }
    }
}

fn read_into(reader: &mut impl BufRead, frame: &mut Vec<u8>, len: usize) -> io::Result<()> {
    let read = reader.take(len as u64).read_to_end(frame)?;
    if read < len {
        return Err(io::ErrorKind::UnexpectedEof.into());
    }
    Ok(())
}

fn read_byte(reader: &mut impl BufRead, frame: &mut Vec<u8>) -> io::Result<u8> {
    read_into(reader, frame, 1)?;
    Ok(frame[frame.len() - 1])
}

fn read_marker(reader: &mut impl BufRead, frame: &mut Vec<u8>) -> io::Result<u8> {
    if read_byte(reader, frame)? != 0xFF {
        return Err(invalid_mjpeg("マーカーがあるべき位置にありません"));
    }
    let mut marker = read_byte(reader, frame)?;
    while marker == 0xFF {
        marker = read_byte(reader, frame)?;
    }
    if marker == 0x00 {
        return Err(invalid_mjpeg("マーカーがあるべき位置にありません"));
    }
    Ok(marker)
}

fn read_entropy_coded_data(reader: &mut impl BufRead, frame: &mut Vec<u8>) -> io::Result<u8> {
    loop {
        let (consumed, found_ff) = {
            let buf = reader.fill_buf()?;
            if buf.is_empty() {
                return Err(io::ErrorKind::UnexpectedEof.into());
            }
            match buf.iter().position(|&b| b == 0xFF) {
                Some(i) => {
                    frame.extend_from_slice(&buf[..=i]);
                    (i + 1, true)
                }
                None => {
                    frame.extend_from_slice(buf);
                    (buf.len(), false)
                }
            }
        };
        reader.consume(consumed);
        if !found_ff {
            continue;
        }
        let mut next = read_byte(reader, frame)?;
        while next == 0xFF {
            next = read_byte(reader, frame)?;
        }
        match next {
            0x00 | RST0..=RST7 => {}
            marker => return Ok(marker),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::codecs::jpeg::JpegEncoder;
    use image::{Rgb, RgbImage};

    fn timestamps(rows: &[&str]) -> String {
        let mut csv = format!("{TIMESTAMPS_HEADER}\n");
        for row in rows {
            csv.push_str(row);
            csv.push('\n');
        }
        csv
    }

    #[test]
    fn reads_each_cameras_timestamps_in_frame_index_order() {
        let csv = timestamps(&[
            "left,0,1000",
            "right,0,1250",
            "right,1,34583",
            "left,1,34333",
            "left,2,67666",
        ]);

        let parsed = parse_timestamps(&csv).unwrap();

        assert_eq!(
            parsed,
            FrameTimestamps {
                left: vec![1000, 34333, 67666],
                right: vec![1250, 34583],
            }
        );
    }

    #[test]
    fn rows_out_of_frame_index_order_are_sorted() {
        let csv = timestamps(&["left,1,2000", "left,0,1000"]);

        assert_eq!(parse_timestamps(&csv).unwrap().left, vec![1000, 2000]);
    }

    #[test]
    fn header_only_has_no_frames() {
        assert_eq!(
            parse_timestamps(&timestamps(&[])).unwrap(),
            FrameTimestamps::default()
        );
    }

    #[test]
    fn last_line_without_newline_is_ignored_as_cut_by_power_loss() {
        let csv = format!("{}left,1,20", timestamps(&["left,0,1000", "right,0,1250"]));

        let parsed = parse_timestamps(&csv).unwrap();

        assert_eq!(parsed.left, vec![1000]);
        assert_eq!(parsed.right, vec![1250]);
    }

    #[test]
    fn wrong_or_missing_header_is_invalid_data() {
        for csv in [
            "",
            "camera,frame_index,sensor_timestamp_ns",
            "camera,frame_index,timestamp_ns\nleft,0,1000\n",
            "left,0,1000\n",
        ] {
            let err = parse_timestamps(csv).unwrap_err();
            assert_eq!(err.kind(), io::ErrorKind::InvalidData, "{csv:?}");
        }
    }

    #[test]
    fn malformed_rows_are_invalid_data() {
        for row in [
            "",
            "center,0,1000",
            "left,0",
            "left,0,1000,1",
            "left,a,1000",
            "left,0,-1000",
            "left,0,1.5",
            " left,0,1000",
        ] {
            let err = parse_timestamps(&timestamps(&[row])).unwrap_err();
            assert_eq!(err.kind(), io::ErrorKind::InvalidData, "{row:?}");
        }
    }

    #[test]
    fn frame_indices_not_counting_up_from_zero_are_invalid_data() {
        for rows in [
            &["left,1,1000"][..],
            &["left,0,1000", "left,2,3000"],
            &["left,0,1000", "left,0,1000"],
            &["right,0,1000", "right,1,2000", "right,1,3000"],
        ] {
            let err = parse_timestamps(&timestamps(rows)).unwrap_err();
            assert_eq!(err.kind(), io::ErrorKind::InvalidData, "{rows:?}");
        }
    }

    #[test]
    fn timestamps_not_increasing_with_frame_index_are_invalid_data() {
        for rows in [
            &["left,0,2000", "left,1,1000"][..],
            &["right,0,1000", "right,1,1000"],
        ] {
            let err = parse_timestamps(&timestamps(rows)).unwrap_err();
            assert_eq!(err.kind(), io::ErrorKind::InvalidData, "{rows:?}");
        }
    }

    const PERIOD_NS: u64 = 1_000_000_000 / 25;

    fn frames_at(periods: &[f64], offset_ns: u64) -> Vec<u64> {
        periods
            .iter()
            .map(|p| (p * PERIOD_NS as f64) as u64 + offset_ns)
            .collect()
    }

    fn pairs(indices: &[(usize, usize)]) -> Vec<FramePair> {
        indices
            .iter()
            .map(|&(left, right)| FramePair { left, right })
            .collect()
    }

    #[test]
    fn each_left_frame_is_paired_with_the_right_frame_of_nearest_timestamp() {
        let left = frames_at(&[1.0, 2.0, 3.0], 0);
        let right = frames_at(&[0.0, 1.0, 2.0, 3.0], 1_000_000);

        let paired = pair_frames(&left, &right, 25).unwrap();

        assert_eq!(paired, pairs(&[(0, 1), (1, 2), (2, 3)]));
    }

    #[test]
    fn right_frame_is_reused_where_right_frames_were_dropped() {
        let left = frames_at(&[0.0, 1.0, 2.0, 3.0], 0);
        let right = frames_at(&[0.0, 3.0], 0);

        let paired = pair_frames(&left, &right, 25).unwrap();

        assert_eq!(paired, pairs(&[(0, 0), (1, 0), (2, 1), (3, 1)]));
    }

    #[test]
    fn earlier_right_frame_wins_a_tie() {
        let paired = pair_frames(&[1500], &[1000, 2000], 25).unwrap();

        assert_eq!(paired, pairs(&[(0, 0)]));
    }

    #[test]
    fn previous_pair_is_repeated_where_left_frames_were_dropped() {
        let left = frames_at(&[0.0, 1.0, 4.0, 5.0], 0);
        let right = frames_at(&[0.0, 1.0, 2.0, 3.0, 4.0, 5.0], 0);

        let paired = pair_frames(&left, &right, 25).unwrap();

        assert_eq!(
            paired,
            pairs(&[(0, 0), (1, 1), (1, 1), (1, 1), (2, 4), (3, 5)])
        );
    }

    #[test]
    fn repeats_are_the_gap_in_periods_rounded_minus_one() {
        let right = frames_at(&[0.0], 0);
        for (gap, expected_len) in [(1.5, 2), (1.6, 3), (2.4, 3), (2.6, 4)] {
            let left = frames_at(&[0.0, gap], 0);

            let paired = pair_frames(&left, &right, 25).unwrap();

            assert_eq!(paired.len(), expected_len, "gap {gap}");
        }
    }

    #[test]
    fn no_frames_on_either_camera_is_invalid_data() {
        for (left, right) in [(&[][..], &[1000][..]), (&[1000], &[]), (&[], &[])] {
            let err = pair_frames(left, right, 25).unwrap_err();
            assert_eq!(err.kind(), io::ErrorKind::InvalidData, "{left:?} {right:?}");
        }
    }

    #[test]
    fn zero_fps_is_invalid_data() {
        let err = pair_frames(&[1000], &[1000], 0).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::InvalidData);
    }

    fn encode_jpeg(color: Rgb<u8>) -> Vec<u8> {
        let mut image = RgbImage::from_pixel(64, 48, color);
        for (x, y, pixel) in image.enumerate_pixels_mut() {
            if (x / 4 + y / 4) % 2 == 0 {
                *pixel = Rgb([255, 255, 255]);
            }
        }
        let mut jpeg = Vec::new();
        JpegEncoder::new_with_quality(&mut jpeg, 90)
            .encode_image(&image)
            .unwrap();
        jpeg
    }

    fn segment(marker: u8, payload: &[u8]) -> Vec<u8> {
        let mut bytes = vec![0xFF, marker];
        bytes.extend_from_slice(&u16::try_from(payload.len() + 2).unwrap().to_be_bytes());
        bytes.extend_from_slice(payload);
        bytes
    }

    fn jpeg_with_eoi_like_bytes_inside() -> Vec<u8> {
        let mut jpeg = vec![0xFF, SOI];
        jpeg.extend(segment(0xE1, &[b'E', b'x', 0xFF, SOI, 0x00, 0xFF, EOI]));
        jpeg.extend(segment(0xDB, &[0xFF, EOI, 0x12]));
        jpeg.extend(segment(SOS, &[0x01, 0x01, 0x00, 0x00, 0x3F, 0x00]));
        jpeg.extend([
            0x12, 0xFF, 0x00, 0xD9, 0x34, 0xFF, 0xD0, 0xFF, 0xFF, 0xD7, 0x56,
        ]);
        jpeg.extend([0xFF, EOI]);
        jpeg
    }

    fn collect_frames(reader: impl Read) -> Vec<Vec<u8>> {
        MjpegFrames::new(reader)
            .collect::<io::Result<Vec<_>>>()
            .unwrap()
    }

    struct OneByteAtATime<'a>(&'a [u8]);

    impl Read for OneByteAtATime<'_> {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            let Some((&first, rest)) = self.0.split_first() else {
                return Ok(0);
            };
            buf[0] = first;
            self.0 = rest;
            Ok(1)
        }
    }

    #[test]
    fn concatenated_jpegs_are_split_into_the_original_frames() {
        let frames = [
            encode_jpeg(Rgb([255, 0, 0])),
            encode_jpeg(Rgb([0, 255, 0])),
            encode_jpeg(Rgb([0, 0, 255])),
        ];

        let split = collect_frames(frames.concat().as_slice());

        assert_eq!(split, frames);
        for frame in split {
            image::load_from_memory(&frame).unwrap();
        }
    }

    #[test]
    fn eoi_like_bytes_inside_segments_or_scan_data_do_not_end_the_frame() {
        let frames = [
            jpeg_with_eoi_like_bytes_inside(),
            jpeg_with_eoi_like_bytes_inside(),
        ];

        assert_eq!(collect_frames(frames.concat().as_slice()), frames);
    }

    #[test]
    fn frames_split_alike_when_the_reader_returns_one_byte_at_a_time() {
        let frames = [
            jpeg_with_eoi_like_bytes_inside(),
            encode_jpeg(Rgb([0, 0, 0])),
        ];
        let mjpeg = frames.concat();

        assert_eq!(collect_frames(OneByteAtATime(&mjpeg)), frames);
    }

    #[test]
    fn first_or_nth_frame_can_be_taken_without_reading_the_rest() {
        let frames = [
            encode_jpeg(Rgb([255, 0, 0])),
            encode_jpeg(Rgb([0, 255, 0])),
            encode_jpeg(Rgb([0, 0, 255])),
        ];
        let mut mjpeg = frames.concat();
        mjpeg.extend([0x00, 0x00]);

        let first = MjpegFrames::new(mjpeg.as_slice()).next().unwrap().unwrap();
        let third = MjpegFrames::new(mjpeg.as_slice()).nth(2).unwrap().unwrap();

        assert_eq!(first, frames[0]);
        assert_eq!(third, frames[2]);
    }

    #[test]
    fn empty_mjpeg_has_no_frames() {
        assert!(MjpegFrames::new(&[][..]).next().is_none());
    }

    #[test]
    fn last_frame_cut_by_power_loss_is_dropped_and_earlier_frames_are_kept() {
        let complete = encode_jpeg(Rgb([255, 0, 0]));
        let cut = jpeg_with_eoi_like_bytes_inside();
        for len in 1..cut.len() {
            let mjpeg = [&complete[..], &cut[..len]].concat();

            assert_eq!(
                collect_frames(mjpeg.as_slice()),
                std::slice::from_ref(&complete),
                "len {len}"
            );
        }
    }

    #[test]
    fn data_not_starting_with_soi_is_invalid_data_and_ends_the_frames() {
        let mjpeg = [&[0x00, 0x01][..], &encode_jpeg(Rgb([0, 0, 0]))].concat();
        let mut frames = MjpegFrames::new(mjpeg.as_slice());

        assert_eq!(
            frames.next().unwrap().unwrap_err().kind(),
            io::ErrorKind::InvalidData
        );
        assert!(frames.next().is_none());
    }

    #[test]
    fn bytes_where_a_marker_should_be_are_invalid_data() {
        let mut jpeg = vec![0xFF, SOI];
        jpeg.extend(segment(0xDB, &[0x00]));
        jpeg.extend([0x12, 0x34, 0xFF, EOI]);

        let err = MjpegFrames::new(jpeg.as_slice())
            .next()
            .unwrap()
            .unwrap_err();

        assert_eq!(err.kind(), io::ErrorKind::InvalidData);
    }
}
