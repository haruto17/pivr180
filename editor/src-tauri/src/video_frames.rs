use std::io;

const TIMESTAMPS_HEADER: &str = "camera,frame_index,sensor_timestamp_ns";

#[derive(Debug, Default, PartialEq, Eq)]
pub struct FrameTimestamps {
    pub left: Vec<u64>,
    pub right: Vec<u64>,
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

#[cfg(test)]
mod tests {
    use super::*;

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
}
