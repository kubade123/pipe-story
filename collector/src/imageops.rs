//! Pixel work for screenshots (M5), platform-independent: BGRA buffers from the
//! capture, downscaling, blank-screen detection, a 64-bit perceptual hash
//! (dHash) for duplicates, pixelating OCR hits, the polaroid filter (light blur
//! and grain) and JPEG encoding.

#[derive(Clone)]
pub struct Img {
    pub w: u32,
    pub h: u32,
    /// BGRA, row-major, 4 bytes per pixel
    pub px: Vec<u8>,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Rect {
    pub x: u32,
    pub y: u32,
    pub w: u32,
    pub h: u32,
}

impl Img {
    pub fn new(w: u32, h: u32, px: Vec<u8>) -> Img {
        assert_eq!(px.len(), (w * h * 4) as usize, "pixel buffer size");
        Img { w, h, px }
    }

    fn at(&self, x: u32, y: u32) -> [u8; 4] {
        let i = ((y * self.w + x) * 4) as usize;
        [self.px[i], self.px[i + 1], self.px[i + 2], self.px[i + 3]]
    }

    pub fn luma(&self, x: u32, y: u32) -> f32 {
        let [b, g, r, _] = self.at(x, y);
        0.299 * r as f32 + 0.587 * g as f32 + 0.114 * b as f32
    }

    /// Box-filter downscale so the width is at most `max_w` (aspect kept).
    pub fn downscale(&self, max_w: u32) -> Img {
        if self.w <= max_w {
            return self.clone();
        }
        let nw = max_w;
        let nh = ((self.h as u64 * nw as u64) / self.w as u64).max(1) as u32;
        let mut out = vec![0u8; (nw * nh * 4) as usize];
        for y in 0..nh {
            let y0 = y * self.h / nh;
            let y1 = ((y + 1) * self.h / nh).max(y0 + 1);
            for x in 0..nw {
                let x0 = x * self.w / nw;
                let x1 = ((x + 1) * self.w / nw).max(x0 + 1);
                let mut acc = [0u32; 4];
                let n = (y1 - y0) * (x1 - x0);
                for yy in y0..y1 {
                    for xx in x0..x1 {
                        let p = self.at(xx, yy);
                        for c in 0..4 {
                            acc[c] += p[c] as u32;
                        }
                    }
                }
                let i = ((y * nw + x) * 4) as usize;
                for c in 0..4 {
                    out[i + c] = (acc[c] / n) as u8;
                }
            }
        }
        Img::new(nw, nh, out)
    }

    /// Standard deviation of the brightness: a blank/black/white screen is ~0.
    pub fn luma_stddev(&self) -> f32 {
        let step = ((self.w * self.h) / 20_000).max(1);
        let (mut n, mut s, mut s2) = (0f64, 0f64, 0f64);
        let mut i = 0;
        while i < self.w * self.h {
            let v = self.luma(i % self.w, i / self.w) as f64;
            s += v;
            s2 += v * v;
            n += 1.0;
            i += step;
        }
        let m = s / n;
        ((s2 / n - m * m).max(0.0)).sqrt() as f32
    }

    pub fn is_blank(&self) -> bool {
        self.luma_stddev() < 6.0
    }

    /// dHash: 9x8 grayscale, one bit per horizontal gradient.
    pub fn dhash(&self) -> u64 {
        let small = self.resize_exact(9, 8);
        let mut h = 0u64;
        for y in 0..8 {
            for x in 0..8 {
                h <<= 1;
                if small.luma(x, y) > small.luma(x + 1, y) {
                    h |= 1;
                }
            }
        }
        h
    }

    fn resize_exact(&self, nw: u32, nh: u32) -> Img {
        let mut out = vec![0u8; (nw * nh * 4) as usize];
        for y in 0..nh {
            let y0 = y * self.h / nh;
            let y1 = ((y + 1) * self.h / nh).max(y0 + 1).min(self.h);
            for x in 0..nw {
                let x0 = x * self.w / nw;
                let x1 = ((x + 1) * self.w / nw).max(x0 + 1).min(self.w);
                let mut acc = [0u64; 4];
                let n = ((y1 - y0) * (x1 - x0)).max(1) as u64;
                for yy in y0..y1 {
                    for xx in x0..x1 {
                        let p = self.at(xx, yy);
                        for c in 0..4 {
                            acc[c] += p[c] as u64;
                        }
                    }
                }
                let i = ((y * nw + x) * 4) as usize;
                for c in 0..4 {
                    out[i + c] = (acc[c] / n) as u8;
                }
            }
        }
        Img::new(nw, nh, out)
    }

    /// Replace `r` (grown by `pad`) with coarse blocks of its average colour: the
    /// text underneath is unreadable.
    pub fn pixelate(&mut self, r: Rect, pad: u32) {
        let x0 = r.x.saturating_sub(pad);
        let y0 = r.y.saturating_sub(pad);
        let x1 = (r.x + r.w + pad).min(self.w);
        let y1 = (r.y + r.h + pad).min(self.h);
        if x1 <= x0 || y1 <= y0 {
            return;
        }
        let mut acc = [0u64; 4];
        let n = ((x1 - x0) * (y1 - y0)) as u64;
        for y in y0..y1 {
            for x in x0..x1 {
                let p = self.at(x, y);
                for c in 0..4 {
                    acc[c] += p[c] as u64;
                }
            }
        }
        let avg: Vec<u8> = acc.iter().map(|a| (a / n) as u8).collect();
        for y in y0..y1 {
            for x in x0..x1 {
                let i = ((y * self.w + x) * 4) as usize;
                // a faint stripe pattern shows that something was hidden here
                let shade = if ((x + y) / 6) % 2 == 0 { 0i16 } else { -14 };
                for c in 0..3 {
                    self.px[i + c] = (avg[c] as i16 + shade).clamp(0, 255) as u8;
                }
                self.px[i + 3] = 255;
            }
        }
    }

    /// Polaroid look: a light 3x3 blur and a little deterministic grain.
    pub fn polaroid(&mut self, seed: u64) {
        let src = self.px.clone();
        let (w, h) = (self.w as i64, self.h as i64);
        let mut rng = seed | 1;
        for y in 0..h {
            for x in 0..w {
                let mut acc = [0u32; 3];
                let mut n = 0;
                for dy in -1..=1 {
                    for dx in -1..=1 {
                        let (xx, yy) = (x + dx, y + dy);
                        if xx >= 0 && yy >= 0 && xx < w && yy < h {
                            let i = ((yy * w + xx) * 4) as usize;
                            for c in 0..3 {
                                acc[c] += src[i + c] as u32;
                            }
                            n += 1;
                        }
                    }
                }
                rng ^= rng << 13;
                rng ^= rng >> 7;
                rng ^= rng << 17;
                let grain = (rng % 13) as i32 - 6;
                let i = ((y * w + x) * 4) as usize;
                for c in 0..3 {
                    // 50/50 mix of the pixel and its blurred neighbourhood, plus grain
                    let v = (src[i + c] as i32 + (acc[c] / n) as i32) / 2 + grain;
                    self.px[i + c] = v.clamp(0, 255) as u8;
                }
            }
        }
    }

    pub fn to_rgb(&self) -> Vec<u8> {
        let mut out = Vec::with_capacity((self.w * self.h * 3) as usize);
        for p in self.px.as_chunks::<4>().0 {
            out.extend_from_slice(&[p[2], p[1], p[0]]);
        }
        out
    }

    pub fn to_jpeg(&self, quality: u8) -> Result<Vec<u8>, String> {
        let mut buf = Vec::new();
        let mut enc = image::codecs::jpeg::JpegEncoder::new_with_quality(&mut buf, quality);
        enc.encode(&self.to_rgb(), self.w, self.h, image::ExtendedColorType::Rgb8)
            .map_err(|e| e.to_string())?;
        Ok(buf)
    }
}

pub fn hamming(a: u64, b: u64) -> u32 {
    (a ^ b).count_ones()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn gradient(w: u32, h: u32) -> Img {
        let mut px = vec![];
        for y in 0..h {
            for x in 0..w {
                px.extend_from_slice(&[(x * 255 / w) as u8, (y * 255 / h) as u8, ((x + y) % 256) as u8, 255]);
            }
        }
        Img::new(w, h, px)
    }

    #[test]
    fn downscale_blank_and_hash() {
        let g = gradient(1920, 1080);
        let s = g.downscale(960);
        assert_eq!((s.w, s.h), (960, 540));
        assert!(!s.is_blank());
        assert!(Img::new(100, 50, vec![30; 100 * 50 * 4]).is_blank());
        // the same picture at another size hashes (nearly) the same; a different one does not
        assert!(hamming(g.dhash(), s.dhash()) <= 4);
        let mut flipped = s.clone();
        flipped.px.as_chunks_mut::<4>().0.iter_mut().for_each(|p| p.swap(0, 2));
        let other = gradient(400, 800);
        assert!(hamming(s.dhash(), other.dhash()) > 8);
        let _ = flipped;
    }

    #[test]
    fn pixelate_hides_the_area_and_polaroid_keeps_size() {
        let mut g = gradient(200, 100);
        let before = g.px.clone();
        g.pixelate(
            Rect {
                x: 20,
                y: 10,
                w: 40,
                h: 12,
            },
            2,
        );
        let i = ((15 * 200 + 30) * 4) as usize;
        assert_ne!(g.px[i..i + 3], before[i..i + 3]);
        let o = ((80 * 200 + 150) * 4) as usize;
        assert_eq!(g.px[o..o + 4], before[o..o + 4]);
        g.polaroid(42);
        assert_eq!(g.px.len(), 200 * 100 * 4);
        let jpg = g.to_jpeg(70).unwrap();
        assert_eq!(&jpg[..2], &[0xFF, 0xD8]);
    }
}
