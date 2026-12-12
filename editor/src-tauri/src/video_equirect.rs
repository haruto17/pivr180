use crate::correction::{CAPTURE_HEIGHT_PX, CAPTURE_WIDTH_PX, ImageCircle};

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

#[cfg(test)]
mod tests {
    use super::*;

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
}
