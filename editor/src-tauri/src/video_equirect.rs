use crate::correction::{
    self, CAPTURE_HEIGHT_PX, CAPTURE_WIDTH_PX, CaptureCorrection, ImageCircle,
};
use crate::equirect::{Lut, SizeMismatch};
use image::RgbImage;
use std::io;
use std::path::Path;

pub const VIDEO_EYE_SIZE: u32 = 2048;

pub fn scale_to_frame(circle: &ImageCircle, frame_w: u32, frame_h: u32) -> ImageCircle {
    let sx = f64::from(frame_w) / f64::from(CAPTURE_WIDTH_PX);
    let sy = f64::from(frame_h) / f64::from(CAPTURE_HEIGHT_PX);
    ImageCircle {
        center_x_px: circle.center_x_px * sx,
        center_y_px: circle.center_y_px * sy,
        radius_px: circle.radius_px * sx,
        rotation_deg: circle.rotation_deg,
    }
}

pub struct VideoEquirect {
    eye_size: u32,
    left: Lut,
    right: Lut,
}

impl VideoEquirect {
    pub fn new(correction: &CaptureCorrection, frame_w: u32, frame_h: u32, eye_size: u32) -> Self {
        let lut = |circle| {
            Lut::new(
                &scale_to_frame(circle, frame_w, frame_h),
                frame_w,
                frame_h,
                eye_size,
                eye_size,
            )
        };
        let (left, right) = rayon::join(|| lut(&correction.left), || lut(&correction.right));
        Self {
            eye_size,
            left,
            right,
        }
    }

    pub fn load(
        corrections_dir: &Path,
        id: &str,
        frame_w: u32,
        frame_h: u32,
        eye_size: u32,
    ) -> io::Result<Self> {
        let correction = correction::load_capture_correction(corrections_dir, id)?;
        Ok(Self::new(&correction, frame_w, frame_h, eye_size))
    }

    pub fn convert(&self, left: &RgbImage, right: &RgbImage) -> Result<RgbImage, SizeMismatch> {
        let left = self.left.remap(left)?;
        let right = self.right.remap(right)?;
        let mut sbs = RgbImage::new(self.eye_size * 2, self.eye_size);
        image::imageops::replace(&mut sbs, &left, 0, 0);
        image::imageops::replace(&mut sbs, &right, i64::from(self.eye_size), 0);
        Ok(sbs)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::correction::{CorrectionOverride, Overridden, StereoCorrection};
    use image::Rgb;
    use std::f64::consts::PI;
    use tempfile::tempdir;

    const ID: &str = "20260101-090000-000";
    const RED: Rgb<u8> = Rgb([220, 30, 30]);
    const GREEN: Rgb<u8> = Rgb([30, 200, 30]);
    const BLUE: Rgb<u8> = Rgb([30, 30, 220]);

    fn correction(left: ImageCircle, right: ImageCircle) -> CaptureCorrection {
        CaptureCorrection {
            left,
            right,
            overridden: Overridden {
                left: false,
                right: false,
            },
        }
    }

    fn circle(center_x_px: f64, center_y_px: f64, radius_px: f64) -> ImageCircle {
        ImageCircle {
            center_x_px,
            center_y_px,
            radius_px,
            rotation_deg: 0.0,
        }
    }

    fn wave(x: f64, y: f64) -> [f64; 3] {
        [
            127.5 + 100.0 * (2.0 * PI * x / 400.0).sin(),
            127.5 + 100.0 * (2.0 * PI * y / 300.0).sin(),
            127.5 + 100.0 * (2.0 * PI * (x + y) / 500.0).sin(),
        ]
    }

    fn photo() -> RgbImage {
        RgbImage::from_fn(CAPTURE_WIDTH_PX, CAPTURE_HEIGHT_PX, |x, y| {
            Rgb(wave(f64::from(x) + 0.5, f64::from(y) + 0.5).map(|v| v.round() as u8))
        })
    }

    fn bin_2x2(src: &RgbImage) -> RgbImage {
        RgbImage::from_fn(src.width() / 2, src.height() / 2, |x, y| {
            let mut sum = [0u32; 3];
            for (dx, dy) in [(0, 0), (1, 0), (0, 1), (1, 1)] {
                let pixel = src.get_pixel(x * 2 + dx, y * 2 + dy);
                for (s, &v) in sum.iter_mut().zip(&pixel.0) {
                    *s += u32::from(v);
                }
            }
            Rgb(sum.map(|s| ((s + 2) / 4) as u8))
        })
    }

    fn split_frame(w: u32, h: u32, left: Rgb<u8>, right: Rgb<u8>) -> RgbImage {
        RgbImage::from_fn(w, h, |x, _| if x < w / 2 { left } else { right })
    }

    #[test]
    fn circle_center_x_and_radius_scale_with_width_center_y_with_height_and_rotation_is_kept() {
        let photo = ImageCircle {
            center_x_px: 2028.0,
            center_y_px: 1520.0,
            radius_px: 1469.5,
            rotation_deg: -12.5,
        };
        assert_eq!(
            scale_to_frame(&photo, 2028, 1520),
            ImageCircle {
                center_x_px: 1014.0,
                center_y_px: 760.0,
                radius_px: 734.75,
                rotation_deg: -12.5,
            }
        );
        assert_eq!(
            scale_to_frame(&photo, 1014, 1520),
            ImageCircle {
                center_x_px: 507.0,
                center_y_px: 760.0,
                radius_px: 367.375,
                rotation_deg: -12.5,
            }
        );
    }

    #[test]
    fn binned_video_frame_converts_to_the_same_content_as_the_photo() {
        let correction = correction(
            ImageCircle {
                center_x_px: 2010.4,
                center_y_px: 1530.6,
                radius_px: 1460.0,
                rotation_deg: 7.0,
            },
            ImageCircle {
                center_x_px: 2061.0,
                center_y_px: 1497.2,
                radius_px: 1478.0,
                rotation_deg: -4.0,
            },
        );
        let eye = 96;
        let photo = photo();
        let frame = bin_2x2(&photo);
        let video = VideoEquirect::new(&correction, 2028, 1520, eye)
            .convert(&frame, &frame)
            .unwrap();

        for (x, circle) in [(0, &correction.left), (eye, &correction.right)] {
            let expected = Lut::new(circle, CAPTURE_WIDTH_PX, CAPTURE_HEIGHT_PX, eye, eye)
                .remap(&photo)
                .unwrap();
            for (i, j, pixel) in expected.enumerate_pixels() {
                let actual = video.get_pixel(x + i, j);
                for (&a, &e) in actual.0.iter().zip(&pixel.0) {
                    assert!(
                        a.abs_diff(e) <= 3,
                        "eye at x={x}, ({i}, {j}): video {actual:?}, photo {pixel:?}"
                    );
                }
            }
        }
    }

    #[test]
    fn left_eye_goes_to_the_left_half_and_right_eye_to_the_right_half() {
        let c = circle(2028.0, 1520.0, 1000.0);
        let converter = VideoEquirect::new(&correction(c, c), 2028, 1520, 16);
        let sbs = converter
            .convert(
                &RgbImage::from_pixel(2028, 1520, RED),
                &RgbImage::from_pixel(2028, 1520, BLUE),
            )
            .unwrap();
        assert_eq!(sbs.dimensions(), (32, 16));
        assert_eq!(*sbs.get_pixel(8, 8), RED);
        assert_eq!(*sbs.get_pixel(24, 8), BLUE);
    }

    #[test]
    fn one_converter_converts_every_frame_pair() {
        let c = circle(2028.0, 1520.0, 1000.0);
        let converter = VideoEquirect::new(&correction(c, c), 2028, 1520, 16);
        for (left, right) in [(RED, BLUE), (GREEN, RED), (BLUE, GREEN)] {
            let sbs = converter
                .convert(
                    &RgbImage::from_pixel(2028, 1520, left),
                    &RgbImage::from_pixel(2028, 1520, right),
                )
                .unwrap();
            assert_eq!(*sbs.get_pixel(8, 8), left);
            assert_eq!(*sbs.get_pixel(24, 8), right);
        }
    }

    #[test]
    fn capture_override_is_used_over_device_default() {
        let dir = tempdir().unwrap();
        let default = circle(1200.0, 1520.0, 400.0);
        correction::save_device_default(
            dir.path(),
            StereoCorrection {
                left: default,
                right: default,
            },
        )
        .unwrap();
        correction::save_capture_override(
            dir.path(),
            ID,
            CorrectionOverride {
                left: Some(circle(2900.0, 1520.0, 400.0)),
                right: None,
            },
        )
        .unwrap();

        let converter = VideoEquirect::load(dir.path(), ID, 2028, 1520, 16).unwrap();
        let frame = split_frame(2028, 1520, RED, GREEN);
        let sbs = converter.convert(&frame, &frame).unwrap();
        assert_eq!(*sbs.get_pixel(8, 8), GREEN);
        assert_eq!(*sbs.get_pixel(24, 8), RED);
    }

    #[test]
    fn frame_of_another_size_is_rejected() {
        let c = circle(2028.0, 1520.0, 1000.0);
        let converter = VideoEquirect::new(&correction(c, c), 2028, 1520, 16);
        let frame = RgbImage::new(2028, 1520);
        let photo = RgbImage::new(CAPTURE_WIDTH_PX, CAPTURE_HEIGHT_PX);
        let mismatch = SizeMismatch {
            expected: (2028, 1520),
            actual: (CAPTURE_WIDTH_PX, CAPTURE_HEIGHT_PX),
        };
        assert_eq!(converter.convert(&photo, &frame).unwrap_err(), mismatch);
        assert_eq!(converter.convert(&frame, &photo).unwrap_err(), mismatch);
    }
}
