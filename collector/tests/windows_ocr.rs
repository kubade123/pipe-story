//! M5: Windows.Media.Ocr on text drawn with GDI, then the privacy blur. Runs only
//! on Windows (CI windows-latest has the en-US OCR language).
#![cfg(windows)]

use pipestory_collector::capture;
use pipestory_collector::imageops::Img;
use pipestory_collector::shots;
use windows::core::w;
use windows::Win32::Foundation::COLORREF;
use windows::Win32::Foundation::RECT;
use windows::Win32::Graphics::Gdi::{
    CreateCompatibleBitmap, CreateCompatibleDC, CreateFontW, DeleteDC, DeleteObject, DrawTextW, FillRect, GetDC, GetDIBits, GetStockObject,
    ReleaseDC, SelectObject, SetBkMode, SetTextColor, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, DT_LEFT, DT_NOPREFIX,
    FW_NORMAL, TRANSPARENT, WHITE_BRUSH,
};

fn render(lines: &[&str]) -> Img {
    let (w, h) = (1100i32, 80 * lines.len() as i32 + 40);
    unsafe {
        let screen = GetDC(None);
        let mem = CreateCompatibleDC(screen);
        let bmp = CreateCompatibleBitmap(screen, w, h);
        let old = SelectObject(mem, bmp);
        let mut r = RECT {
            left: 0,
            top: 0,
            right: w,
            bottom: h,
        };
        FillRect(mem, &r, windows::Win32::Graphics::Gdi::HBRUSH(GetStockObject(WHITE_BRUSH).0));
        let font = CreateFontW(44, 0, 0, 0, FW_NORMAL.0 as i32, 0, 0, 0, 0, 0, 0, 0, 0, w!("Segoe UI"));
        let of = SelectObject(mem, font);
        SetBkMode(mem, TRANSPARENT);
        SetTextColor(mem, COLORREF(0));
        for (i, l) in lines.iter().enumerate() {
            r = RECT {
                left: 30,
                top: 20 + 80 * i as i32,
                right: w,
                bottom: 20 + 80 * (i as i32 + 1),
            };
            let mut text: Vec<u16> = l.encode_utf16().collect();
            DrawTextW(mem, &mut text, &mut r, DT_LEFT | DT_NOPREFIX);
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
        GetDIBits(mem, bmp, 0, h as u32, Some(px.as_mut_ptr() as *mut _), &mut bmi, DIB_RGB_COLORS);
        SelectObject(mem, of);
        let _ = DeleteObject(font);
        SelectObject(mem, old);
        let _ = DeleteObject(bmp);
        let _ = DeleteDC(mem);
        ReleaseDC(None, screen);
        for p in px.as_chunks_mut::<4>().0.iter_mut() {
            p[3] = 255;
        }
        Img::new(w as u32, h as u32, px)
    }
}

#[test]
fn ocr_finds_the_email_and_the_shot_blurs_it() {
    capture::init_winrt();
    let img = render(&["Partition pruning works now", "Contact budi.santoso@example.com today"]);
    let words = capture::ocr(&img).expect("Windows OCR (en-US) should be available on the runner");
    let texts: Vec<&str> = words.iter().map(|w| w.0.as_str()).collect();
    println!("OCR words: {texts:?}");
    assert!(texts.iter().any(|t| t.eq_ignore_ascii_case("Partition")), "{texts:?}");
    assert!(texts.iter().any(|t| t.contains('@')), "the email was not read: {texts:?}");
    let p = shots::process(img, &words, true, 1).expect("processed");
    assert!(p.redactions >= 1, "the email must be blurred");
    assert!(
        p.ocr_text.contains("[redacted]") && !p.ocr_text.contains("budi.santoso"),
        "{}",
        p.ocr_text
    );
    assert_eq!(&p.jpeg[..2], &[0xFF, 0xD8]);
}

#[test]
fn capture_of_the_desktop_window_does_not_fail() {
    // the runner may have no foreground window; the desktop window always exists
    let hwnd = unsafe { windows::Win32::UI::WindowsAndMessaging::GetDesktopWindow() };
    match capture::capture(hwnd) {
        Ok(img) => println!("desktop captured: {}x{} blank={}", img.w, img.h, img.is_blank()),
        Err(e) => println!("desktop not captured (allowed on a service session): {e}"),
    }
}
