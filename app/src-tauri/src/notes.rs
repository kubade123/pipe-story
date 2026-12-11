//! Note audio files (M4, docs/NOTES_FORMAT.md). The webview records (MediaRecorder,
//! Opus/WebM) and converts to a 16 kHz WAV for whisper; these commands only write
//! and read those files in `media/<date>/`, with names checked so nothing can
//! escape that folder. The note JSON, transcription and insights are the
//! pipeline's (`pipestory notes add|process`).

use base64::Engine;
use serde_json::{json, Value};

use crate::{data_home, valid_date};

/// 30 MB: a 10-minute 16 kHz WAV is about 19 MB.
const MAX_BYTES: usize = 30 * 1024 * 1024;

/// `note-YYYYMMDDTHHMMSSZ-<8..32 lowercase hex>`
pub fn valid_stem(s: &str) -> bool {
    let Some(rest) = s.strip_prefix("note-") else {
        return false;
    };
    let b = rest.as_bytes();
    if b.len() < 17 + 8 || b.len() > 17 + 32 || b[8] != b'T' || b[15] != b'Z' || b[16] != b'-' {
        return false;
    }
    b[..8].iter().all(u8::is_ascii_digit)
        && b[9..15].iter().all(u8::is_ascii_digit)
        && b[17..]
            .iter()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(c))
}

pub const EXTS: [&str; 6] = ["webm", "ogg", "opus", "m4a", "wav", "16k.wav"];

/// `<stem>.<ext>` with a known audio extension.
pub fn valid_audio_file(name: &str) -> Option<(&str, &str)> {
    let (stem, ext) = name.split_once('.')?;
    (valid_stem(stem) && EXTS.contains(&ext)).then_some((stem, ext))
}

pub fn mime(ext: &str) -> &'static str {
    match ext {
        "webm" => "audio/webm",
        "ogg" | "opus" => "audio/ogg",
        "m4a" => "audio/mp4",
        _ => "audio/wav",
    }
}

#[tauri::command]
pub fn write_note_audio(
    date: String,
    stem: String,
    ext: String,
    data: String,
) -> Result<Value, String> {
    if !valid_date(&date) || !valid_stem(&stem) || !EXTS.contains(&ext.as_str()) {
        return Err("bad note file name".into());
    }
    let bytes = base64::engine::general_purpose::STANDARD
        .decode(data.as_bytes())
        .map_err(|e| format!("audio is not base64: {e}"))?;
    if bytes.is_empty() || bytes.len() > MAX_BYTES {
        return Err(format!(
            "audio is empty or larger than {} MB",
            MAX_BYTES >> 20
        ));
    }
    let dir = data_home().join("media").join(&date);
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let name = format!("{stem}.{ext}");
    let tmp = dir.join(format!("{name}.tmp"));
    std::fs::write(&tmp, &bytes).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, dir.join(&name)).map_err(|e| e.to_string())?;
    Ok(json!({ "file": name, "bytes": bytes.len() }))
}

#[tauri::command]
pub fn read_note_audio(date: String, file: String) -> Result<Value, String> {
    let Some((_, ext)) = valid_audio_file(&file) else {
        return Err("bad note file name".into());
    };
    if !valid_date(&date) {
        return Err("bad date".into());
    }
    let p = data_home().join("media").join(&date).join(&file);
    let bytes = std::fs::read(&p).map_err(|e| format!("cannot read {}: {e}", p.display()))?;
    Ok(json!({
        "mime": mime(ext),
        "data": base64::engine::general_purpose::STANDARD.encode(bytes),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn note_names_cannot_escape_the_media_folder() {
        assert!(valid_stem("note-20261128T013045Z-a1b2c3d4"));
        assert!(!valid_stem("note-20261128T013045Z-A1B2C3D4"));
        assert!(!valid_stem("note-20261128T013045Z-a1b2"));
        assert!(!valid_stem("../note-20261128T013045Z-a1b2c3d4"));
        assert!(!valid_stem("note-2026112xT013045Z-a1b2c3d4"));
        assert_eq!(
            valid_audio_file("note-20261128T013045Z-a1b2c3d4.16k.wav"),
            Some(("note-20261128T013045Z-a1b2c3d4", "16k.wav"))
        );
        assert!(valid_audio_file("note-20261128T013045Z-a1b2c3d4.json").is_none());
        assert!(valid_audio_file("note-20261128T013045Z-a1b2c3d4.webm/../../x").is_none());
        assert_eq!(mime("m4a"), "audio/mp4");
    }
}

/// `shot-YYYYMMDDTHHMMSSZ-<8 hex>.jpg` (M5 screenshots)
pub fn valid_shot_file(name: &str) -> bool {
    let Some(stem) = name.strip_suffix(".jpg") else {
        return false;
    };
    let Some(rest) = stem.strip_prefix("shot-") else {
        return false;
    };
    let b = rest.as_bytes();
    b.len() == 25
        && b[8] == b'T'
        && b[15] == b'Z'
        && b[16] == b'-'
        && b[..8].iter().all(u8::is_ascii_digit)
        && b[9..15].iter().all(u8::is_ascii_digit)
        && b[17..]
            .iter()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(c))
}

/// A chosen screenshot as a data URL (the webview never reads files itself).
#[tauri::command]
pub fn read_shot(date: String, file: String) -> Result<String, String> {
    let file = file.strip_prefix("shots/").unwrap_or(&file).to_string();
    if !valid_date(&date) || !valid_shot_file(&file) {
        return Err("bad screenshot name".into());
    }
    let p = data_home()
        .join("media")
        .join(&date)
        .join("shots")
        .join(&file);
    let bytes = std::fs::read(&p).map_err(|e| format!("cannot read {}: {e}", p.display()))?;
    Ok(format!(
        "data:image/jpeg;base64,{}",
        base64::engine::general_purpose::STANDARD.encode(bytes)
    ))
}

/// `reel-YYYY-MM-DD-9x16.mp4` / `-16x9.mp4` (story reel, pipeline/pipestory/reel.py)
pub fn valid_reel_file(date: &str, name: &str) -> bool {
    name == format!("reel-{date}-9x16.mp4") || name == format!("reel-{date}-16x9.mp4")
}

/// A day's story reel as base64 (the webview plays it from a Blob; it never reads files itself).
#[tauri::command]
pub fn read_reel(date: String, file: String) -> Result<String, String> {
    if !valid_date(&date) || !valid_reel_file(&date, &file) {
        return Err("bad reel name".into());
    }
    let p = data_home().join("reels").join(&date).join(&file);
    let bytes = std::fs::read(&p).map_err(|e| format!("cannot read {}: {e}", p.display()))?;
    Ok(base64::engine::general_purpose::STANDARD.encode(bytes))
}

#[cfg(test)]
mod shot_tests {
    use super::*;

    #[test]
    fn reel_names() {
        assert!(valid_reel_file("2026-11-27", "reel-2026-11-27-9x16.mp4"));
        assert!(valid_reel_file("2026-11-27", "reel-2026-11-27-16x9.mp4"));
        assert!(!valid_reel_file("2026-11-27", "reel-2026-11-28-9x16.mp4"));
        assert!(!valid_reel_file("2026-11-27", "../reel-2026-11-27-9.mp4"));
        assert!(!valid_reel_file("2026-11-27", "reel-2026-11-27-4x3.mp4"));
    }

    #[test]
    fn shot_names() {
        assert!(valid_shot_file("shot-20261127T020000Z-00000abc.jpg"));
        assert!(!valid_shot_file("shot-20261127T020000Z-00000abc.json"));
        assert!(!valid_shot_file("../shot-20261127T020000Z-00000abc.jpg"));
        assert!(!valid_shot_file("shot-20261127T020000Z-00000ABC.jpg"));
    }
}

/// `mine-<12 hex>.(jpg|png|gif)`: one of the owner's own pictures (0.13,
/// `pipestory photos add`), in `media/<date>/mine/`.
pub fn valid_photo_file(name: &str) -> Option<&'static str> {
    let (stem, ext) = name.split_once('.')?;
    let mime = match ext {
        "jpg" => "image/jpeg",
        "png" => "image/png",
        "gif" => "image/gif",
        _ => return None,
    };
    let hex = stem.strip_prefix("mine-")?;
    (hex.len() == 12
        && hex
            .bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)))
    .then_some(mime)
}

/// One of the owner's pictures as a data URL (the webview never reads files itself).
#[tauri::command]
pub fn read_photo(date: String, file: String) -> Result<String, String> {
    let Some(mime) = valid_photo_file(&file) else {
        return Err("bad picture name".into());
    };
    if !valid_date(&date) {
        return Err("bad date".into());
    }
    let p = data_home()
        .join("media")
        .join(&date)
        .join("mine")
        .join(&file);
    let bytes = std::fs::read(&p).map_err(|e| format!("cannot read {}: {e}", p.display()))?;
    Ok(format!(
        "data:{mime};base64,{}",
        base64::engine::general_purpose::STANDARD.encode(bytes)
    ))
}

#[cfg(test)]
mod photo_tests {
    use super::*;

    #[test]
    fn photo_names() {
        assert_eq!(
            valid_photo_file("mine-0123456789ab.jpg"),
            Some("image/jpeg")
        );
        assert_eq!(valid_photo_file("mine-0123456789ab.gif"), Some("image/gif"));
        assert!(valid_photo_file("mine-0123456789ab.json").is_none());
        assert!(valid_photo_file("mine-0123456789AB.png").is_none());
        assert!(valid_photo_file("../mine-0123456789ab.png").is_none());
        assert!(valid_photo_file("mine-0123456789ab.png/../../x").is_none());
        assert!(valid_photo_file("mine-0123.png").is_none());
    }
}
