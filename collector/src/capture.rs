//! Windows: capture the active window and read its text with Windows.Media.Ocr
//! (M5). Pure pixel/privacy logic lives in `shots` and `imageops`.

use windows::core::Interface;
use windows::Graphics::Imaging::{BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap};
use windows::Media::Ocr::OcrEngine;
use windows::Security::Cryptography::CryptographicBuffer;
use windows::Win32::Foundation::{HWND, RECT};
use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_EXTENDED_FRAME_BOUNDS};
use windows::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleBitmap, CreateCompatibleDC, DeleteDC, DeleteObject, GetDC, GetDIBits, ReleaseDC, SelectObject, BITMAPINFO,
    BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, SRCCOPY,
};
use windows::Win32::Storage::Xps::{PrintWindow, PRINT_WINDOW_FLAGS};
use windows::Win32::System::WinRT::{RoInitialize, RO_INIT_MULTITHREADED};
use windows::Win32::UI::WindowsAndMessaging::{GetForegroundWindow, GetWindowRect, IsIconic};

use crate::imageops::{Img, Rect};

/// WinRT on this thread (once per thread; repeated calls are harmless).
pub fn init_winrt() {
    unsafe {
        let _ = RoInitialize(RO_INIT_MULTITHREADED);
    }
}

pub fn foreground() -> HWND {
    unsafe { GetForegroundWindow() }
}

/// The window as it is drawn (PrintWindow with full content; BitBlt of the screen
/// as a fallback), cropped to its visible frame (no drop shadow).
pub fn capture(hwnd: HWND) -> Result<Img, String> {
    unsafe {
        if hwnd.0.is_null() || IsIconic(hwnd).as_bool() {
            return Err("no visible window".into());
        }
        let mut wr = RECT::default();
        GetWindowRect(hwnd, &mut wr).map_err(|e| format!("GetWindowRect: {e}"))?;
        let mut fr = wr;
        let _ = DwmGetWindowAttribute(
            hwnd,
            DWMWA_EXTENDED_FRAME_BOUNDS,
            &mut fr as *mut RECT as *mut _,
            std::mem::size_of::<RECT>() as u32,
        );
        let (w, h) = (wr.right - wr.left, wr.bottom - wr.top);
        if w < 64 || h < 64 || w > 16384 || h > 16384 {
            return Err(format!("window size {w}x{h} not captured"));
        }
        let screen = GetDC(None);
        let mem = CreateCompatibleDC(screen);
        let bmp = CreateCompatibleBitmap(screen, w, h);
        let old = SelectObject(mem, bmp);
        let printed = PrintWindow(hwnd, mem, PRINT_WINDOW_FLAGS(2)).as_bool(); // PW_RENDERFULLCONTENT
        if !printed {
            let _ = BitBlt(mem, 0, 0, w, h, screen, wr.left, wr.top, SRCCOPY);
        }
        let mut bmi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: w,
                biHeight: -h,
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB.0,
                ..Default::default()
            },
            ..Default::default()
        };
        let mut px = vec![0u8; (w * h * 4) as usize];
        let lines = GetDIBits(mem, bmp, 0, h as u32, Some(px.as_mut_ptr() as *mut _), &mut bmi, DIB_RGB_COLORS);
        SelectObject(mem, old);
        let _ = DeleteObject(bmp);
        let _ = DeleteDC(mem);
        ReleaseDC(None, screen);
        if lines == 0 {
            return Err("GetDIBits failed".into());
        }
        for p in px.as_chunks_mut::<4>().0.iter_mut() {
            p[3] = 255;
        }
        let full = Img::new(w as u32, h as u32, px);
        // crop to the visible frame
        let (cx, cy) = ((fr.left - wr.left).clamp(0, w - 1) as u32, (fr.top - wr.top).clamp(0, h - 1) as u32);
        let (cw, ch) = (
            ((fr.right - fr.left).clamp(1, w) as u32).min(w as u32 - cx),
            ((fr.bottom - fr.top).clamp(1, h) as u32).min(h as u32 - cy),
        );
        Ok(crop(&full, cx, cy, cw, ch))
    }
}

pub fn crop(img: &Img, x: u32, y: u32, w: u32, h: u32) -> Img {
    if x == 0 && y == 0 && w == img.w && h == img.h {
        return img.clone();
    }
    let mut px = Vec::with_capacity((w * h * 4) as usize);
    for yy in y..y + h {
        let s = ((yy * img.w + x) * 4) as usize;
        px.extend_from_slice(&img.px[s..s + (w * 4) as usize]);
    }
    Img::new(w, h, px)
}

/// OCR words (text, rectangle, line number). Err when Windows has no OCR
/// language installed or recognition fails: the caller drops the shot.
pub fn ocr(img: &Img) -> Result<Vec<(String, Rect, usize)>, String> {
    let engine = OcrEngine::TryCreateFromUserProfileLanguages().map_err(|e| format!("OCR not available: {e}"))?;
    if engine.as_raw().is_null() {
        return Err("OCR not available: no OCR language installed".into());
    }
    let max = OcrEngine::MaxImageDimension().unwrap_or(2600);
    let (src, scale) = if img.w.max(img.h) > max {
        let s = max as f32 / img.w.max(img.h) as f32;
        (img.downscale(((img.w as f32) * s) as u32), s)
    } else {
        (img.clone(), 1.0)
    };
    let buf = CryptographicBuffer::CreateFromByteArray(&src.px).map_err(|e| e.to_string())?;
    let sb = SoftwareBitmap::CreateCopyWithAlphaFromBuffer(
        &buf,
        BitmapPixelFormat::Bgra8,
        src.w as i32,
        src.h as i32,
        BitmapAlphaMode::Premultiplied,
    )
    .map_err(|e| e.to_string())?;
    let res = engine
        .RecognizeAsync(&sb)
        .map_err(|e| e.to_string())?
        .get()
        .map_err(|e| format!("OCR failed: {e}"))?;
    let mut out = vec![];
    for (li, line) in res.Lines().map_err(|e| e.to_string())?.into_iter().enumerate() {
        for w in line.Words().map_err(|e| e.to_string())? {
            let r = w.BoundingRect().map_err(|e| e.to_string())?;
            let text = w.Text().map_err(|e| e.to_string())?.to_string();
            let sc = |v: f32| (v / scale).max(0.0) as u32;
            out.push((
                text,
                Rect {
                    x: sc(r.X),
                    y: sc(r.Y),
                    w: sc(r.Width).max(1),
                    h: sc(r.Height).max(1),
                },
                li,
            ));
        }
    }
    Ok(out)
}
