# 撮影データのファイル

device が 1 回の撮影ごとに `captures/<YYYYMMDD-HHMMSS-NNN>/` に保存するファイルの形。方針は [ADR 0002](../docs/adr/0002-photo-only-mvp-jpeg-quality-100.md) と [ADR 0012](../docs/adr/0012-video-capture-method.md)。

写真か動画かは、`meta.json` の `kind` で見分ける。

| `kind` | ファイル |
|---|---|
| `photo` | `left.jpg`、`right.jpg`、`meta.json` |
| `video` | `left.mjpeg`、`right.mjpeg`、`timestamps.csv`、`meta.json` |

## meta.json

[`meta.schema.json`](./meta.schema.json) に合う JSON オブジェクト。`schema_version` は 2。

- 写真（`kind: "photo"`）: 左右の保存したフレームのセンサー時刻、時刻差、撮り直しの回数（`sync.attempts`）、露出/WB の値を持つ。
- 動画（`kind: "video"`）: 解像度・fps・JPEG 品質、開始時刻・録画時間・停止の理由、左右それぞれのフレーム数と落ちたフレームの推定数、左右の時刻差の統計、録画開始時に固定した露出/WB の値を持つ。
  - 落ちたフレームの推定数は、片方のカメラで連続するフレームのセンサー時刻の間隔が、フレーム周期（`1 / fps`）の 1.5 倍を超えた回数。
  - 時刻差の統計は、左の各フレームと、センサー時刻が最も近い右のフレームの時刻差の絶対値から求める。どちらかのフレーム数が 0 のときは、すべて 0 とする。
  - `meta.json` は録画を止めたあとに書く。

## left.mjpeg / right.mjpeg

左右それぞれのフレームを、JPEG のまま撮影した順に連結したファイル。区切りの情報は持たないので、読む側は JPEG の SOI（`FF D8`）と EOI（`FF D9`）で区切る。n 番目（0 始まり）の JPEG が、`timestamps.csv` の `frame_index` が n の行に対応する。

## timestamps.csv

左右のフレームごとのセンサー時刻を、1 つのファイルにまとめた CSV。録画中に 1 フレームごとに 1 行ずつ追記する。

```csv
camera,frame_index,sensor_timestamp_ns
left,0,123456789012345
right,0,123456789262345
left,1,123456822345678
right,1,123456822595678
```

- 文字コードは UTF-8、改行は LF。1 行目はヘッダー `camera,frame_index,sensor_timestamp_ns`。
- `camera`: `left` か `right`。
- `frame_index`: そのカメラの MJPEG ファイルの中で何番目のフレームか。0 始まりで、カメラごとに 1 ずつ増える。
- `sensor_timestamp_ns`: Picamera2 の SensorTimestamp（ナノ秒）。
- 行は左右が届いた順に並び、左右が交互になるとは限らない。左右の組み合わせは editor で行う。
- 録画が正常に終わったとき、カメラごとの行数は `meta.json` の `cameras.<camera>.frame_count` と一致する。
