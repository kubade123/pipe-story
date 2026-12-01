//! Phone app icons (0.12, docs/ANDROID_COMPANION.md §3.6): the companion renders each
//! used app's launcher icon as a small PNG and sends it once per package over the
//! paired TLS connection; it sends it again only when the icon changed (another
//! SHA-256). Stored on this PC only, in `icons/phone/<package>.png` with an index
//! `icons/phone/index.json` (`{package: {"sha256", "label", "received_utc"}}`).
//! The app shows them next to phone apps; they never go anywhere else.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use base64::Engine;
use serde_json::{json, Map, Value};

use super::api::valid_package;
use super::sha256_hex;
use super::store::{iso_utc, now_ms, read_json, write_atomic};

/// One icon at most this big (a 96 px PNG is usually 3-15 KB).
pub const MAX_ICON_BYTES: usize = 64 * 1024;
/// Icons per request (the phone sends them in small batches).
pub const MAX_ICONS: usize = 24;
pub const MAX_ICONS_BODY: usize = 2 * 1024 * 1024;
const MAX_SIDE: u32 = 256;

static INDEX_LOCK: Mutex<()> = Mutex::new(());

pub fn phone_dir(home: &Path) -> PathBuf {
    home.join("icons").join("phone")
}

fn index_path(home: &Path) -> PathBuf {
    phone_dir(home).join("index.json")
}

pub fn load_index(home: &Path) -> Map<String, Value> {
    match read_json(&index_path(home)) {
        Some(Value::Object(m)) => m,
        _ => Map::new(),
    }
}

/// The stored icon of a phone package (None for anything that is not a package).
pub fn phone_icon(home: &Path, package: &str) -> Option<Vec<u8>> {
    if !valid_package(package) {
        return None;
    }
    let b = fs::read(phone_dir(home).join(format!("{package}.png"))).ok()?;
    is_png(&b).then_some(b)
}

pub fn is_png(b: &[u8]) -> bool {
    b.len() > 24 && b.starts_with(b"\x89PNG\r\n\x1a\n") && &b[12..16] == b"IHDR"
}

/// Width and height from the IHDR chunk.
pub fn png_size(b: &[u8]) -> Option<(u32, u32)> {
    if !is_png(b) {
        return None;
    }
    let be = |i: usize| u32::from_be_bytes([b[i], b[i + 1], b[i + 2], b[i + 3]]);
    Some((be(16), be(20)))
}

/// `GET /v1/icons`: which icons this PC has (package -> SHA-256), so a phone that
/// was paired again does not resend what is already here.
pub fn list(home: &Path) -> (u16, Value) {
    let idx = load_index(home);
    let out: Map<String, Value> = idx
        .iter()
        .filter_map(|(k, v)| v.get("sha256").map(|h| (k.clone(), h.clone())))
        .collect();
    (200, json!({ "icons": out }))
}

/// `POST /v1/icons` `{"icons": [{"package", "label", "sha256", "png_b64"}]}`.
pub fn receive(home: &Path, b: &Value) -> (u16, Value) {
    let Some(items) = b.get("icons").and_then(Value::as_array) else {
        return (400, json!({ "error": "icons missing" }));
    };
    if items.len() > MAX_ICONS {
        return (413, json!({ "error": "too many icons in one request" }));
    }
    let Ok(_g) = INDEX_LOCK.lock() else {
        return (500, json!({ "error": "internal error" }));
    };
    let mut idx = load_index(home);
    let (mut stored, mut unchanged, mut rejected) = (0usize, 0usize, 0usize);
    for it in items {
        let s = |k: &str| it.get(k).and_then(Value::as_str).unwrap_or("");
        let (pkg, sha) = (s("package"), s("sha256").to_ascii_lowercase());
        if !valid_package(pkg) || pkg.to_ascii_lowercase().ends_with(".exe") {
            rejected += 1;
            continue;
        }
        if idx
            .get(pkg)
            .and_then(|v| v.get("sha256"))
            .and_then(Value::as_str)
            == Some(sha.as_str())
            && phone_dir(home).join(format!("{pkg}.png")).exists()
        {
            unchanged += 1;
            continue;
        }
        let Ok(png) = base64::engine::general_purpose::STANDARD.decode(s("png_b64")) else {
            rejected += 1;
            continue;
        };
        let ok_size =
            png_size(&png).is_some_and(|(w, h)| w > 0 && h > 0 && w <= MAX_SIDE && h <= MAX_SIDE);
        if png.len() > MAX_ICON_BYTES || !ok_size || sha256_hex(&png) != sha {
            rejected += 1;
            continue;
        }
        if write_atomic(&phone_dir(home).join(format!("{pkg}.png")), &png).is_err() {
            return (500, json!({ "error": "cannot save the icon on the PC" }));
        }
        let label: String = s("label")
            .chars()
            .filter(|c| !c.is_control())
            .take(60)
            .collect();
        idx.insert(
            pkg.to_string(),
            json!({ "sha256": sha, "label": label.trim(), "received_utc": iso_utc(now_ms()) }),
        );
        stored += 1;
    }
    if stored > 0 {
        let bytes = serde_json::to_vec_pretty(&Value::Object(idx)).unwrap_or_default();
        if write_atomic(&index_path(home), &bytes).is_err() {
            return (
                500,
                json!({ "error": "cannot save the icon index on the PC" }),
            );
        }
    }
    (
        200,
        json!({ "stored": stored, "unchanged": unchanged, "rejected": rejected }),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A valid 1x1 PNG (IHDR + IDAT + IEND).
    pub fn tiny_png() -> Vec<u8> {
        base64::engine::general_purpose::STANDARD
            .decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
            .unwrap()
    }

    #[test]
    fn stores_once_and_refuses_bad_icons() {
        let home =
            std::env::temp_dir().join(format!("pipestory-phone-icons-{}", std::process::id()));
        let _ = fs::remove_dir_all(&home);
        let png = tiny_png();
        let b64 = base64::engine::general_purpose::STANDARD.encode(&png);
        let sha = sha256_hex(&png);
        let body = json!({ "icons": [
            { "package": "com.instagram.android", "label": "Instagram", "sha256": sha, "png_b64": b64 },
            { "package": "../../evil", "sha256": sha, "png_b64": b64 },
            { "package": "com.wrong.sha", "sha256": "00", "png_b64": b64 },
            { "package": "com.not.png", "sha256": sha256_hex(b"hello"), "png_b64": base64::engine::general_purpose::STANDARD.encode(b"hello") },
        ]});
        let (code, v) = receive(&home, &body);
        assert_eq!(code, 200);
        assert_eq!(
            (v["stored"].as_u64(), v["rejected"].as_u64()),
            (Some(1), Some(3))
        );
        assert_eq!(
            phone_icon(&home, "com.instagram.android"),
            Some(png.clone())
        );
        assert_eq!(phone_icon(&home, "../../evil"), None);
        // the same icon again: nothing written
        let (_, v) = receive(
            &home,
            &json!({ "icons": [{ "package": "com.instagram.android", "sha256": sha, "png_b64": "" }] }),
        );
        assert_eq!(v["unchanged"].as_u64(), Some(1));
        let (_, l) = list(&home);
        assert_eq!(
            l["icons"]["com.instagram.android"].as_str(),
            Some(sha.as_str())
        );
        assert_eq!(
            load_index(&home)["com.instagram.android"]["label"],
            "Instagram"
        );
        let many: Vec<Value> = (0..MAX_ICONS + 1).map(|_| json!({})).collect();
        assert_eq!(receive(&home, &json!({ "icons": many })).0, 413);
        let _ = fs::remove_dir_all(&home);
    }
}
