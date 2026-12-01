//! Real icons for the app and site lists (0.14): Stats, the app drill-down, the
//! Settings pickers, the cast and the Data page. Letter tiles stay the fallback.
//!
//! * PC apps: the icon of the app's own `.exe` (the collector records each app's path
//!   in `apps.json`), read with the Windows shell; a Store (UWP) app's logo from its
//!   package manifest. Cached as small PNGs in `icons/pc/`, named by a hash of the
//!   exe path and its modified time, so an updated app gets its new icon.
//! * Phone apps: what the companion sent over the paired sync (`sync::icons`).
//! * Sites: Chrome's own `Favicons` database on this PC (a copy, read only), for the
//!   scrubbed domains the app already shows. Never fetched from the internet.
//!
//! Everything stays on this PC: the icons go to the app's own window only, never to a
//! storyteller (LLM) or anywhere else. The app asks for them in the background
//! (the `app_icons` command in lib.rs), so a list is never held up by them. No Tauri
//! types here: the unit tests run without a window.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::SystemTime;

use base64::Engine;
use serde_json::{json, Map, Value};

use crate::sync::icons::{is_png, phone_icon};
use crate::sync::sha256_hex;

/// Side of the PC icons we keep (shown at 16-36 px, crisp on 2x screens).
pub const SIZE: u32 = 48;
const MAX_ICON_BYTES: usize = 64 * 1024;
const MAX_ASK: usize = 400;

pub fn icons_dir(home: &Path) -> PathBuf {
    home.join("icons")
}

pub fn data_uri(png: &[u8]) -> String {
    format!(
        "data:image/png;base64,{}",
        base64::engine::general_purpose::STANDARD.encode(png)
    )
}

// ------------------------------------------------------------------ apps --

/// `apps.json` (app key -> exe path), looked up without regard to case.
fn exe_paths(home: &Path) -> HashMap<String, String> {
    let m: HashMap<String, String> = fs::read_to_string(home.join("apps.json"))
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default();
    m.into_iter().map(|(k, v)| (k.to_lowercase(), v)).collect()
}

/// The cache file of one exe: a hash of its path (any case) and modified time.
pub fn cache_file(home: &Path, exe: &str, mtime: u64) -> PathBuf {
    let h = sha256_hex(format!("{}|{mtime}", exe.to_lowercase()).as_bytes());
    icons_dir(home).join("pc").join(format!("{}.png", &h[..32]))
}

fn mtime_secs(p: &Path) -> Option<u64> {
    let t = fs::metadata(p).ok()?.modified().ok()?;
    Some(t.duration_since(SystemTime::UNIX_EPOCH).ok()?.as_secs())
}

/// The icon of an exe: from the cache, else read from the file and cached. A file
/// without an icon is remembered too (`.none`), so it is not read again.
pub fn exe_icon(home: &Path, exe: &str) -> Option<Vec<u8>> {
    let p = Path::new(exe);
    let mtime = mtime_secs(p)?;
    let cached = cache_file(home, exe, mtime);
    if let Ok(b) = fs::read(&cached) {
        return is_png(&b).then_some(b);
    }
    let none = cached.with_extension("none");
    if none.exists() {
        return None;
    }
    let png = if is_store_app(exe) {
        store_logo(p).or_else(|| extract(exe))
    } else {
        extract(exe)
    };
    match png.filter(|b| b.len() <= MAX_ICON_BYTES) {
        Some(b) => {
            let _ = fs::create_dir_all(cached.parent()?);
            let _ = crate::sync::store::write_atomic(&cached, &b);
            Some(b)
        }
        None => {
            let _ = fs::create_dir_all(none.parent()?);
            let _ = fs::write(&none, b"");
            None
        }
    }
}

fn is_store_app(exe: &str) -> bool {
    exe.to_lowercase()
        .replace('/', "\\")
        .contains("\\windowsapps\\")
}

/// A Store (UWP) app: the `Square44x44Logo` (else `Logo`) of the `AppxManifest.xml`
/// next to the exe or a folder or two above it, the asset variant nearest 48 px.
pub fn store_logo(exe: &Path) -> Option<Vec<u8>> {
    let mut dir = exe.parent();
    for _ in 0..3 {
        let d = dir?;
        let manifest = d.join("AppxManifest.xml");
        if let Ok(xml) = fs::read_to_string(&manifest) {
            let rel = manifest_logo(&xml)?;
            let file = best_asset(d, &rel)?;
            return fit_png(&fs::read(file).ok()?);
        }
        dir = d.parent();
    }
    None
}

/// The logo path a manifest names: `Square44x44Logo="..."`, else `<Logo>...</Logo>`.
pub fn manifest_logo(xml: &str) -> Option<String> {
    let attr = |name: &str| {
        let i = xml.find(&format!("{name}=\""))? + name.len() + 2;
        let j = xml[i..].find('"')? + i;
        Some(xml[i..j].to_string())
    };
    let tag = || {
        let i = xml.find("<Logo>")? + "<Logo>".len();
        let j = xml[i..].find("</Logo>")? + i;
        Some(xml[i..j].trim().to_string())
    };
    attr("Square44x44Logo")
        .or_else(|| attr("Square150x150Logo"))
        .or_else(tag)
        .filter(|s| !s.is_empty() && !s.contains(".."))
}

/// `Assets\Square44x44Logo.png` is stored as variants (`.targetsize-48.png`,
/// `.scale-200.png`, `..._altform-unplated.png`): the one nearest 48 px, plain
/// (unplated) first.
pub fn best_asset(pkg: &Path, rel: &str) -> Option<PathBuf> {
    let rel = rel.replace('\\', "/");
    let full = pkg.join(&rel);
    let dir = full.parent()?.to_path_buf();
    let stem = full.file_stem()?.to_string_lossy().to_lowercase();
    let mut best: Option<(i64, PathBuf)> = None;
    for e in fs::read_dir(&dir).ok()?.flatten() {
        let name = e.file_name().to_string_lossy().to_lowercase();
        if !name.ends_with(".png")
            || !(name == format!("{stem}.png") || name.starts_with(&format!("{stem}.")))
        {
            continue;
        }
        let size = |key: &str| {
            let i = name.find(key)? + key.len();
            name[i..]
                .chars()
                .take_while(char::is_ascii_digit)
                .collect::<String>()
                .parse::<i64>()
                .ok()
        };
        let px = size("targetsize-")
            .or_else(|| size("scale-").map(|s| 44 * s / 100))
            .unwrap_or(44);
        let mut score = (px - SIZE as i64).abs() + if px < SIZE as i64 { 8 } else { 0 };
        if name.contains("contrast-") {
            score += 1000;
        }
        if name.contains("altform-unplated") {
            score -= 4;
        } else if name.contains("altform-") {
            score += 50;
        }
        if best.as_ref().is_none_or(|(s, _)| score < *s) {
            best = Some((score, e.path()));
        }
    }
    best.map(|(_, p)| p)
}

#[cfg(windows)]
fn extract(exe: &str) -> Option<Vec<u8>> {
    let (w, h, rgba) = win::exe_icon_rgba(exe, SIZE)?;
    encode_png(SIZE, SIZE, &resize(&rgba, w, h, SIZE, SIZE))
}

#[cfg(not(windows))]
fn extract(_exe: &str) -> Option<Vec<u8>> {
    None
}

// --------------------------------------------------------------- images --

/// Any PNG as RGBA pixels (width, height, 4 bytes per pixel).
pub fn decode_rgba(b: &[u8]) -> Option<(u32, u32, Vec<u8>)> {
    let mut dec = png::Decoder::new(std::io::Cursor::new(b));
    dec.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
    let mut r = dec.read_info().ok()?;
    let mut buf = vec![0; r.output_buffer_size()?];
    let info = r.next_frame(&mut buf).ok()?;
    let (w, h) = (info.width, info.height);
    if w == 0 || h == 0 || w > 4096 || h > 4096 {
        return None;
    }
    let px = &buf[..info.buffer_size()];
    let rgba: Vec<u8> = match info.color_type {
        png::ColorType::Rgba => px.to_vec(),
        png::ColorType::Rgb => px.chunks(3).flat_map(|c| [c[0], c[1], c[2], 255]).collect(),
        png::ColorType::GrayscaleAlpha => px
            .chunks(2)
            .flat_map(|c| [c[0], c[0], c[0], c[1]])
            .collect(),
        png::ColorType::Grayscale => px.iter().flat_map(|&g| [g, g, g, 255]).collect(),
        png::ColorType::Indexed => return None, // EXPAND turns palettes into RGB(A)
    };
    Some((w, h, rgba))
}

/// Any PNG as a SIZE x SIZE RGBA PNG (logos come in many sizes and color types).
pub fn fit_png(b: &[u8]) -> Option<Vec<u8>> {
    let (w, h, rgba) = decode_rgba(b)?;
    if (w, h) == (SIZE, SIZE) {
        return encode_png(w, h, &rgba);
    }
    // a logo that is not square sits in the middle of a square
    let side = w.max(h);
    let mut sq = vec![0u8; (side * side * 4) as usize];
    let (ox, oy) = ((side - w) / 2, (side - h) / 2);
    for y in 0..h {
        let s = (y * w * 4) as usize;
        let d = (((y + oy) * side + ox) * 4) as usize;
        sq[d..d + (w * 4) as usize].copy_from_slice(&rgba[s..s + (w * 4) as usize]);
    }
    encode_png(SIZE, SIZE, &resize(&sq, side, side, SIZE, SIZE))
}

/// Area-average resize (alpha-weighted, so transparent edges do not darken).
pub fn resize(src: &[u8], sw: u32, sh: u32, dw: u32, dh: u32) -> Vec<u8> {
    if (sw, sh) == (dw, dh) {
        return src.to_vec();
    }
    let mut out = vec![0u8; (dw * dh * 4) as usize];
    for y in 0..dh {
        let (y0, y1) = (
            y * sh / dh,
            ((y + 1) * sh).div_ceil(dh).max(y * sh / dh + 1).min(sh),
        );
        for x in 0..dw {
            let (x0, x1) = (
                x * sw / dw,
                ((x + 1) * sw).div_ceil(dw).max(x * sw / dw + 1).min(sw),
            );
            let (mut r, mut g, mut b, mut a, mut n) = (0u64, 0u64, 0u64, 0u64, 0u64);
            for yy in y0..y1 {
                for xx in x0..x1 {
                    let i = ((yy * sw + xx) * 4) as usize;
                    let al = src[i + 3] as u64;
                    r += src[i] as u64 * al;
                    g += src[i + 1] as u64 * al;
                    b += src[i + 2] as u64 * al;
                    a += al;
                    n += 1;
                }
            }
            let o = ((y * dw + x) * 4) as usize;
            let d = a.max(1); // all transparent: r, g, b are 0 too
            out[o] = (r / d) as u8;
            out[o + 1] = (g / d) as u8;
            out[o + 2] = (b / d) as u8;
            out[o + 3] = (a / n.max(1)) as u8;
        }
    }
    out
}

pub fn encode_png(w: u32, h: u32, rgba: &[u8]) -> Option<Vec<u8>> {
    let mut out = Vec::new();
    {
        let mut e = png::Encoder::new(&mut out, w, h);
        e.set_color(png::ColorType::Rgba);
        e.set_depth(png::BitDepth::Eight);
        e.set_compression(png::Compression::High);
        let mut wr = e.write_header().ok()?;
        wr.write_image_data(rgba).ok()?;
    }
    Some(out)
}

// ----------------------------------------------------------------- sites --

/// Chrome's user data folder: PIPESTORY_CHROME_USER_DATA, else the default (as the pipeline).
pub fn chrome_user_data() -> PathBuf {
    if let Some(p) = std::env::var_os("PIPESTORY_CHROME_USER_DATA") {
        return PathBuf::from(p);
    }
    if let Some(l) = std::env::var_os("LOCALAPPDATA") {
        return PathBuf::from(l)
            .join("Google")
            .join("Chrome")
            .join("User Data");
    }
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_default();
    home.join(".config").join("google-chrome")
}

/// A scrubbed domain the app shows (no placeholders like `[ip]`, no paths).
pub fn valid_domain(d: &str) -> bool {
    !d.is_empty()
        && d.len() <= 253
        && d.contains('.')
        && d.bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'.' || b == b'-')
}

/// Favicons of these domains from every Chrome profile's `Favicons` database. The
/// database is locked while Chrome runs, so each is copied first and the copy read.
pub fn favicons(user_data: &Path, domains: &[String]) -> HashMap<String, Vec<u8>> {
    let mut out = HashMap::new();
    let want: Vec<&String> = domains.iter().filter(|d| valid_domain(d)).collect();
    if want.is_empty() {
        return out;
    }
    let mut dbs: Vec<PathBuf> = fs::read_dir(user_data)
        .map(|r| {
            r.flatten()
                .filter(|e| {
                    let n = e.file_name().to_string_lossy().to_string();
                    n == "Default" || n.starts_with("Profile ")
                })
                .map(|e| e.path().join("Favicons"))
                .filter(|p| p.exists())
                .collect()
        })
        .unwrap_or_default();
    dbs.sort();
    for db in dbs {
        let left: Vec<&String> = want
            .iter()
            .copied()
            .filter(|d| !out.contains_key(*d))
            .collect();
        if left.is_empty() {
            break;
        }
        let tmp =
            std::env::temp_dir().join(format!("pipestory-fav-{}", crate::sync::random_hex(6)));
        if fs::create_dir_all(&tmp).is_err() {
            continue;
        }
        let copy = tmp.join("Favicons");
        if fs::copy(&db, &copy).is_ok() {
            if let Ok(con) = rusqlite::Connection::open_with_flags(
                &copy,
                rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
            ) {
                for d in left {
                    if let Some(b) = favicon_of(&con, d) {
                        out.insert(d.clone(), b);
                    }
                }
            }
        }
        let _ = fs::remove_dir_all(&tmp);
    }
    out
}

fn favicon_of(con: &rusqlite::Connection, domain: &str) -> Option<Vec<u8>> {
    let mut st = con
        .prepare_cached(
            "SELECT b.image_data FROM icon_mapping m JOIN favicon_bitmaps b ON b.icon_id = m.icon_id \
             WHERE m.page_url LIKE ?1 OR m.page_url LIKE ?2 OR m.page_url LIKE ?3 OR m.page_url LIKE ?4 \
             ORDER BY abs(b.width - 32), b.last_updated DESC LIMIT 5",
        )
        .ok()?;
    let pats = [
        format!("https://{domain}/%"),
        format!("http://{domain}/%"),
        format!("https://www.{domain}/%"),
        format!("http://www.{domain}/%"),
    ];
    let mut rows = st
        .query_map(rusqlite::params![pats[0], pats[1], pats[2], pats[3]], |r| {
            r.get::<_, Option<Vec<u8>>>(0)
        })
        .ok()?;
    rows.find_map(|r| {
        r.ok()
            .flatten()
            .filter(|b| is_png(b) && b.len() <= MAX_ICON_BYTES)
    })
}

// ------------------------------------------------------------- the call --

/// Favicons are read again when a Favicons database changed (by mtime), else served
/// from memory: a page that lists the same sites again costs nothing.
type SiteMemo = Option<(u64, HashMap<String, Option<String>>)>;
static SITE_MEMO: Mutex<SiteMemo> = Mutex::new(None);

fn favicons_stamp(user_data: &Path) -> u64 {
    fs::read_dir(user_data)
        .map(|r| {
            r.flatten()
                .filter_map(|e| mtime_secs(&e.path().join("Favicons")))
                .fold(0u64, |a, t| a.wrapping_mul(31).wrapping_add(t))
        })
        .unwrap_or(0)
}

/// A phone app's label -> package, and an exe's name without `.exe` -> its key, so
/// lists that carry only names (the Data page) find their icons too.
fn by_name(home: &Path, exes: &HashMap<String, String>) -> HashMap<String, String> {
    let fold = |s: &str| {
        s.to_lowercase()
            .chars()
            .filter(|c| c.is_alphanumeric())
            .collect::<String>()
    };
    let mut m = HashMap::new();
    for k in exes.keys() {
        m.insert(fold(k.trim_end_matches(".exe")), k.clone());
    }
    for (pkg, v) in crate::sync::icons::load_index(home) {
        if let Some(l) = v
            .get("label")
            .and_then(Value::as_str)
            .filter(|l| !l.is_empty())
        {
            m.entry(fold(l)).or_insert(pkg);
        }
    }
    m
}

fn app_icon(home: &Path, exes: &HashMap<String, String>, key: &str) -> Option<Vec<u8>> {
    let k = key.to_lowercase();
    if !k.ends_with(".exe") {
        if let Some(b) = phone_icon(home, key) {
            return Some(b);
        }
    }
    exes.get(&k).and_then(|p| exe_icon(home, p))
}

/// Icons for app keys (`Code.exe`, `com.instagram.android`), names (`VS Code`) and
/// domains. Only found ones are in the answer; the app keeps its letter tiles for the rest.
pub fn lookup(
    home: &Path,
    user_data: &Path,
    apps: &[String],
    names: &[String],
    sites: &[String],
) -> Value {
    let exes = exe_paths(home);
    let mut out_apps = Map::new();
    for key in apps.iter().take(MAX_ASK) {
        if let Some(b) = app_icon(home, &exes, key) {
            out_apps.insert(key.clone(), json!(data_uri(&b)));
        }
    }
    let mut out_names = Map::new();
    if !names.is_empty() {
        let idx = by_name(home, &exes);
        let fold = |s: &str| {
            s.to_lowercase()
                .chars()
                .filter(|c| c.is_alphanumeric())
                .collect::<String>()
        };
        for n in names.iter().take(MAX_ASK) {
            let key = idx.get(&fold(n)).cloned().unwrap_or_else(|| n.clone());
            if let Some(b) = app_icon(home, &exes, &key) {
                out_names.insert(n.clone(), json!(data_uri(&b)));
            }
        }
    }
    let mut out_sites = Map::new();
    let sites: Vec<String> = sites.iter().take(MAX_ASK).cloned().collect();
    if !sites.is_empty() {
        let stamp = favicons_stamp(user_data);
        let mut memo = SITE_MEMO.lock().unwrap_or_else(|e| e.into_inner());
        if memo.as_ref().map(|(s, _)| *s) != Some(stamp) {
            *memo = Some((stamp, HashMap::new()));
        }
        let cache = &mut memo.as_mut().expect("set above").1;
        let missing: Vec<String> = sites
            .iter()
            .filter(|d| !cache.contains_key(*d))
            .cloned()
            .collect();
        if !missing.is_empty() {
            let found = favicons(user_data, &missing);
            for d in missing {
                cache.insert(d.clone(), found.get(&d).map(|b| data_uri(b)));
            }
        }
        for d in &sites {
            if let Some(Some(u)) = cache.get(d) {
                out_sites.insert(d.clone(), json!(u));
            }
        }
    }
    json!({ "apps": out_apps, "names": out_names, "sites": out_sites })
}

// --------------------------------------------------------------- Windows --

#[cfg(windows)]
mod win {
    //! An exe's icon as RGBA: the shell's icon of the size we want
    //! (SHDefExtractIconW), else the first large icon (ExtractIconExW).
    use std::ffi::c_void;
    use std::os::windows::ffi::OsStrExt;

    use windows_sys::Win32::Graphics::Gdi::{
        CreateCompatibleDC, DeleteDC, DeleteObject, GetDIBits, GetObjectW, BITMAP, BITMAPINFO,
        BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, HBITMAP,
    };
    use windows_sys::Win32::UI::Shell::{ExtractIconExW, SHDefExtractIconW};
    use windows_sys::Win32::UI::WindowsAndMessaging::{DestroyIcon, GetIconInfo, HICON, ICONINFO};

    fn wide(s: &str) -> Vec<u16> {
        std::ffi::OsStr::new(s)
            .encode_wide()
            .chain(Some(0))
            .collect()
    }

    pub fn exe_icon_rgba(exe: &str, size: u32) -> Option<(u32, u32, Vec<u8>)> {
        let path = wide(exe);
        let mut icon: HICON = std::ptr::null_mut();
        unsafe {
            let hr = SHDefExtractIconW(path.as_ptr(), 0, 0, &mut icon, std::ptr::null_mut(), size);
            if hr != 0 || icon.is_null() {
                icon = std::ptr::null_mut();
                if ExtractIconExW(path.as_ptr(), 0, &mut icon, std::ptr::null_mut(), 1) == 0
                    || icon.is_null()
                {
                    return None;
                }
            }
            let out = icon_rgba(icon);
            DestroyIcon(icon);
            out
        }
    }

    unsafe fn bits(dc: *mut c_void, bmp: HBITMAP) -> Option<(u32, u32, Vec<u8>)> {
        let mut bm: BITMAP = std::mem::zeroed();
        if GetObjectW(
            bmp,
            std::mem::size_of::<BITMAP>() as i32,
            &mut bm as *mut _ as *mut c_void,
        ) == 0
        {
            return None;
        }
        let (w, h) = (bm.bmWidth, bm.bmHeight);
        if w <= 0 || h <= 0 || w > 1024 || h > 1024 {
            return None;
        }
        let mut bi: BITMAPINFO = std::mem::zeroed();
        bi.bmiHeader = BITMAPINFOHEADER {
            biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
            biWidth: w,
            biHeight: -h, // top-down
            biPlanes: 1,
            biBitCount: 32,
            biCompression: BI_RGB,
            ..std::mem::zeroed()
        };
        let mut buf = vec![0u8; (w * h * 4) as usize];
        if GetDIBits(
            dc,
            bmp,
            0,
            h as u32,
            buf.as_mut_ptr() as *mut c_void,
            &mut bi,
            DIB_RGB_COLORS,
        ) == 0
        {
            return None;
        }
        Some((w as u32, h as u32, buf))
    }

    unsafe fn icon_rgba(icon: HICON) -> Option<(u32, u32, Vec<u8>)> {
        let mut ii: ICONINFO = std::mem::zeroed();
        if GetIconInfo(icon, &mut ii) == 0 {
            return None;
        }
        let dc = CreateCompatibleDC(std::ptr::null_mut());
        let color = if ii.hbmColor.is_null() {
            None
        } else {
            bits(dc, ii.hbmColor)
        };
        let mask = if ii.hbmMask.is_null() {
            None
        } else {
            bits(dc, ii.hbmMask)
        };
        DeleteDC(dc);
        if !ii.hbmColor.is_null() {
            DeleteObject(ii.hbmColor);
        }
        if !ii.hbmMask.is_null() {
            DeleteObject(ii.hbmMask);
        }
        let (w, h, mut px) = color?;
        // BGRA -> RGBA; an icon without alpha takes it from its mask (white = transparent)
        let has_alpha = px.chunks(4).any(|p| p[3] != 0);
        for (i, p) in px.chunks_mut(4).enumerate() {
            p.swap(0, 2);
            if !has_alpha {
                let transparent = mask
                    .as_ref()
                    .is_some_and(|(mw, _, m)| *mw == w && m.get(i * 4).is_some_and(|v| *v != 0));
                p[3] = if transparent { 0 } else { 255 };
            }
        }
        Some((w, h, px))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!(
            "pipestory-icons-{name}-{}",
            crate::sync::random_hex(4)
        ));
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn square(side: u32, rgba: [u8; 4]) -> Vec<u8> {
        let px: Vec<u8> = (0..side * side).flat_map(|_| rgba).collect();
        encode_png(side, side, &px).unwrap()
    }

    #[test]
    fn exe_icons_come_from_the_cache_keyed_by_path_and_time() {
        let home = tmp("cache");
        let exe = home.join("Code.exe");
        fs::write(&exe, b"MZ").unwrap();
        let exe_s = exe.to_string_lossy().to_string();
        fs::write(
            home.join("apps.json"),
            serde_json::to_vec(&json!({ "Code.exe": exe_s })).unwrap(),
        )
        .unwrap();
        let icon = square(SIZE, [0, 120, 215, 255]);
        let f = cache_file(&home, &exe_s, mtime_secs(&exe).unwrap());
        fs::create_dir_all(f.parent().unwrap()).unwrap();
        fs::write(&f, &icon).unwrap();
        let v = lookup(
            &home,
            &home,
            &["code.exe".into(), "Nope.exe".into()],
            &[],
            &[],
        );
        assert_eq!(v["apps"]["code.exe"], json!(data_uri(&icon)));
        assert!(v["apps"].get("Nope.exe").is_none());
        // another path or another modified time is another file
        assert_ne!(cache_file(&home, &exe_s, 1), f);
        assert_eq!(
            cache_file(&home, &exe_s.to_uppercase(), mtime_secs(&exe).unwrap()),
            f
        );
        // by name: "Code" finds Code.exe
        let v = lookup(&home, &home, &[], &["code".into()], &[]);
        assert_eq!(v["names"]["code"], json!(data_uri(&icon)));
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn phone_icons_by_package_and_label() {
        let home = tmp("phone");
        let png = square(96, [200, 50, 120, 255]);
        let body = json!({ "icons": [{ "package": "com.instagram.android", "label": "Instagram",
            "sha256": sha256_hex(&png), "png_b64": base64::engine::general_purpose::STANDARD.encode(&png) }] });
        assert_eq!(crate::sync::icons::receive(&home, &body).0, 200);
        let v = lookup(
            &home,
            &home,
            &["com.instagram.android".into()],
            &["Instagram".into()],
            &[],
        );
        assert_eq!(v["apps"]["com.instagram.android"], json!(data_uri(&png)));
        assert_eq!(v["names"]["Instagram"], json!(data_uri(&png)));
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn favicons_from_a_copy_of_chromes_database() {
        let ud = tmp("chrome");
        fs::create_dir_all(ud.join("Default")).unwrap();
        let db = ud.join("Default").join("Favicons");
        let con = rusqlite::Connection::open(&db).unwrap();
        con.execute_batch(
            "CREATE TABLE icon_mapping(id INTEGER PRIMARY KEY, page_url LONGVARCHAR NOT NULL, icon_id INTEGER);
             CREATE TABLE favicon_bitmaps(id INTEGER PRIMARY KEY, icon_id INTEGER NOT NULL, last_updated INTEGER DEFAULT 0,
               image_data BLOB, width INTEGER DEFAULT 0, height INTEGER DEFAULT 0);",
        )
        .unwrap();
        let (p16, p32) = (square(16, [1, 2, 3, 255]), square(32, [9, 9, 9, 255]));
        con.execute("INSERT INTO icon_mapping(page_url, icon_id) VALUES ('https://www.github.com/x', 1), ('https://evil.example/', 2)", []).unwrap();
        con.execute("INSERT INTO favicon_bitmaps(icon_id, image_data, width) VALUES (1, ?1, 16), (1, ?2, 32), (2, X'00', 16)", rusqlite::params![p16, p32]).unwrap();
        drop(con);
        let home = tmp("sites");
        let v = lookup(
            &home,
            &ud,
            &[],
            &[],
            &[
                "github.com".into(),
                "evil.example".into(),
                "[ip]".into(),
                "nope.org".into(),
            ],
        );
        assert_eq!(
            v["sites"]["github.com"],
            json!(data_uri(&p32)),
            "the 32 px one"
        );
        assert!(v["sites"].get("evil.example").is_none(), "not a PNG");
        assert_eq!(v["sites"].as_object().unwrap().len(), 1);
        let _ = fs::remove_dir_all(&ud);
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn store_app_logo_nearest_48_px() {
        let pkg = tmp("uwp");
        let assets = pkg.join("Assets");
        fs::create_dir_all(&assets).unwrap();
        fs::write(
            pkg.join("AppxManifest.xml"),
            r#"<Package><Properties><Logo>Assets\StoreLogo.png</Logo></Properties>
               <uap:VisualElements DisplayName="Calc" Square150x150Logo="Assets\Med.png" Square44x44Logo="Assets\Small.png"/></Package>"#,
        )
        .unwrap();
        assert_eq!(
            manifest_logo(&fs::read_to_string(pkg.join("AppxManifest.xml")).unwrap()).as_deref(),
            Some("Assets\\Small.png")
        );
        for (n, side) in [
            ("Small.scale-100.png", 44),
            ("Small.targetsize-48.png", 48),
            ("Small.targetsize-48_altform-unplated.png", 48),
            ("Small.targetsize-256.png", 256),
            ("Small.targetsize-48_contrast-white.png", 48),
        ] {
            fs::write(assets.join(n), square(side, [10, 10, 10, 255])).unwrap();
        }
        let best = best_asset(&pkg, "Assets\\Small.png").unwrap();
        assert_eq!(
            best.file_name().unwrap(),
            "Small.targetsize-48_altform-unplated.png"
        );
        let exe = pkg.join("Calc.exe");
        fs::write(&exe, b"MZ").unwrap();
        let png = store_logo(&exe).unwrap();
        assert_eq!(crate::sync::icons::png_size(&png), Some((SIZE, SIZE)));
        let _ = fs::remove_dir_all(&pkg);
    }

    #[test]
    fn fit_and_resize() {
        // a 2:1 logo lands centered in a square, transparent around it
        let wide: Vec<u8> = (0..96 * 48).flat_map(|_| [255u8, 0, 0, 255]).collect();
        let png = fit_png(&encode_png(96, 48, &wide).unwrap()).unwrap();
        assert_eq!(crate::sync::icons::png_size(&png), Some((SIZE, SIZE)));
        let r = resize(&[0, 0, 0, 0, 255, 255, 255, 255], 2, 1, 1, 1);
        assert_eq!(
            r,
            vec![255, 255, 255, 127],
            "transparent pixels do not darken"
        );
        assert!(
            valid_domain("github.com")
                && !valid_domain("[ip]")
                && !valid_domain("GitHub.com")
                && !valid_domain("a/b.c")
        );
    }

    /// Real icons from real files on a Windows PC (CI's runner image): the exes' own
    /// icons and one Store app's logo, each a decodable 48 px PNG with real content.
    /// PIPESTORY_ICON_TEST_OUT=<dir> keeps the PNGs (a CI artifact).
    #[cfg(windows)]
    #[test]
    fn real_exes_and_a_store_app_have_real_icons() {
        let home = tmp("win");
        let out = std::env::var_os("PIPESTORY_ICON_TEST_OUT").map(PathBuf::from);
        let keep = |name: &str, png: &[u8]| {
            if let Some(d) = &out {
                let _ = fs::create_dir_all(d);
                let _ = fs::write(d.join(format!("{name}.png")), png);
            }
        };
        // decodable, 48 px, at least 5 % drawn, more than one colour
        let quality = |name: &str, png: &[u8]| -> Result<(), String> {
            let (w, h, px) = decode_rgba(png).ok_or(format!("{name}: not a decodable PNG"))?;
            let opaque: Vec<&[u8]> = px.chunks(4).filter(|p| p[3] > 32).collect();
            let colors: std::collections::HashSet<[u8; 4]> = opaque
                .iter()
                .map(|p| [p[0] >> 3, p[1] >> 3, p[2] >> 3, p[3] >> 5])
                .collect();
            println!(
                "{name}: {} bytes, {w}x{h}, {} pixels drawn, {} colors",
                png.len(),
                opaque.len(),
                colors.len()
            );
            if (w, h) != (SIZE, SIZE) {
                return Err(format!("{name}: {w}x{h}"));
            }
            if opaque.len() * 20 < (w * h) as usize {
                return Err(format!("{name}: (almost) blank"));
            }
            if colors.len() < 4 {
                return Err(format!("{name}: a single colour"));
            }
            Ok(())
        };
        let real = |name: &str, png: &[u8]| quality(name, png).unwrap_or_else(|e| panic!("{e}"));
        let env = |k: &str, d: &str| std::env::var(k).unwrap_or_else(|_| d.to_string());
        let win = env("SystemRoot", "C:\\Windows");
        let (pf, pf86) = (
            env("ProgramFiles", "C:\\Program Files"),
            env("ProgramFiles(x86)", "C:\\Program Files (x86)"),
        );
        let required = [
            format!("{win}\\explorer.exe"),
            format!("{win}\\System32\\notepad.exe"),
        ];
        let optional = [
            format!("{pf86}\\Microsoft\\Edge\\Application\\msedge.exe"),
            format!("{pf}\\Microsoft\\Edge\\Application\\msedge.exe"),
            format!("{pf}\\Google\\Chrome\\Application\\chrome.exe"),
            format!("{pf86}\\Google\\Chrome\\Application\\chrome.exe"),
        ];
        let mut done = 0;
        for (exe, must) in required
            .iter()
            .map(|e| (e, true))
            .chain(optional.iter().map(|e| (e, false)))
        {
            if !must && !Path::new(exe).exists() {
                continue;
            }
            let name = Path::new(exe)
                .file_stem()
                .unwrap()
                .to_string_lossy()
                .to_string();
            let png = exe_icon(&home, exe).unwrap_or_else(|| panic!("no icon from {exe}"));
            real(&name, &png);
            keep(&name, &png);
            // cached: the second time comes from icons/pc/
            assert!(
                cache_file(&home, exe, mtime_secs(Path::new(exe)).unwrap()).exists(),
                "{name} cached"
            );
            assert_eq!(exe_icon(&home, exe), Some(png));
            done += 1;
        }
        assert!(done >= 3, "explorer, notepad and a browser ({done} icons)");
        // a Store (UWP) app: the first installed package whose manifest names a logo we can read
        let ps = std::process::Command::new("powershell")
            .args(["-NoProfile", "-Command", "Get-AppxPackage | Where-Object { -not $_.IsFramework } | ForEach-Object { $_.InstallLocation }"])
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).to_string())
            .unwrap_or_default();
        let pkgs: Vec<PathBuf> = ps
            .lines()
            .map(|l| PathBuf::from(l.trim()))
            .filter(|p| p.join("AppxManifest.xml").exists())
            .collect();
        println!("{} Store packages with a manifest", pkgs.len());
        let uwp_name = |p: &Path| {
            format!(
                "uwp-{}",
                p.file_name()
                    .unwrap_or_default()
                    .to_string_lossy()
                    .split('_')
                    .next()
                    .unwrap_or("app")
            )
        };
        let logos: Vec<(PathBuf, Vec<u8>)> = pkgs
            .iter()
            .filter_map(|p| store_logo(&p.join("app.exe")).map(|png| (p.clone(), png)))
            .collect();
        println!("{} of them gave a logo", logos.len());
        match logos
            .iter()
            .find(|(p, png)| quality(&uwp_name(p), png).is_ok())
        {
            Some((p, png)) => keep(&uwp_name(p), png),
            None => assert!(
                pkgs.is_empty(),
                "no real logo from any of {} Store packages ({} logos read)",
                pkgs.len(),
                logos.len()
            ),
        }
        let _ = fs::remove_dir_all(&home);
    }
}
