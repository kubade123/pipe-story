//! Data folder layout. `%LOCALAPPDATA%\PipeStory` on Windows, overridable with
//! `PIPESTORY_HOME` (used by tests and on Linux) or by `location.json` in that folder
//! (a moved data folder, see the app's Settings > Storage).

use chrono::{DateTime, Utc};
use std::collections::hash_map::RandomState;
use std::hash::{BuildHasher, Hasher};
use std::path::{Path, PathBuf};

fn default_home() -> PathBuf {
    if let Some(l) = std::env::var_os("LOCALAPPDATA").filter(|v| !v.is_empty()) {
        return PathBuf::from(l).join("PipeStory");
    }
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
    home.join(".local").join("share").join("PipeStory")
}

/// The folder named in `<default folder>/location.json` (Settings > Storage > Move data folder).
fn pointer_home() -> Option<PathBuf> {
    let text = std::fs::read_to_string(default_home().join("location.json")).ok()?;
    let v: serde_json::Value = serde_json::from_str(text.trim_start_matches('\u{feff}')).ok()?;
    let h = v.get("home")?.as_str()?.trim();
    (!h.is_empty()).then(|| PathBuf::from(h))
}

/// `location.json` names a folder that is not there: the collector must not create it.
pub fn missing_pointer() -> Option<PathBuf> {
    if std::env::var_os("PIPESTORY_HOME").is_some_and(|v| !v.is_empty()) {
        return None;
    }
    let h = pointer_home()?;
    (!h.is_dir() && h != default_home()).then_some(h)
}

pub fn data_home() -> PathBuf {
    if let Some(h) = std::env::var_os("PIPESTORY_HOME").filter(|v| !v.is_empty()) {
        return PathBuf::from(h);
    }
    pointer_home().unwrap_or_else(default_home)
}

/// `create_dir_all(dir)` for a folder inside the data folder, but never the data folder itself:
/// when `home` is gone (drive unplugged, folder renamed) this fails instead of starting a new,
/// empty data folder.
pub fn create_dir_in_home(home: &Path, dir: &Path) -> std::io::Result<()> {
    if !home.is_dir() {
        return Err(std::io::Error::new(
            std::io::ErrorKind::NotFound,
            format!("data folder not found: {}", home.display()),
        ));
    }
    std::fs::create_dir_all(dir)
}

pub fn config_path(home: &Path) -> PathBuf {
    home.join("pipestory.toml")
}
pub fn spool_dir(home: &Path) -> PathBuf {
    home.join("spool")
}
pub fn log_path(home: &Path) -> PathBuf {
    home.join("logs").join("collector.log")
}
pub fn pause_path(home: &Path) -> PathBuf {
    home.join("pause_until")
}

/// Stable per-install device id stored in `<home>/device_id`, shared with the
/// pipeline. Generated once from OS randomness.
pub fn device_id(home: &Path) -> std::io::Result<String> {
    let p = home.join("device_id");
    if let Ok(s) = std::fs::read_to_string(&p) {
        let s = s.trim().to_string();
        if !s.is_empty() {
            return Ok(s);
        }
    }
    let mut h = RandomState::new().build_hasher();
    h.write_u128(
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos(),
    );
    h.write_u32(std::process::id());
    let id = format!("win-{:016x}", h.finish());
    std::fs::create_dir_all(home)?;
    std::fs::write(&p, &id)?;
    Ok(id)
}

/// Pause file: absent = not paused; `forever` = paused until resumed;
/// otherwise an RFC 3339 UTC instant.
pub fn is_paused(home: &Path, now: DateTime<Utc>) -> bool {
    match std::fs::read_to_string(pause_path(home)) {
        Err(_) => false,
        Ok(s) => {
            let s = s.trim();
            if s == "forever" {
                return true;
            }
            match DateTime::parse_from_rfc3339(s) {
                Ok(t) => now < t.with_timezone(&Utc),
                Err(_) => false,
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn device_id_is_stable_and_pause_file_works() {
        let home = std::env::temp_dir().join(format!("pipestory-paths-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&home);
        let a = device_id(&home).unwrap();
        let b = device_id(&home).unwrap();
        assert_eq!(a, b);
        assert!(a.starts_with("win-"));
        let now: DateTime<Utc> = "2026-11-27T02:00:00Z".parse().unwrap();
        assert!(!is_paused(&home, now));
        std::fs::write(pause_path(&home), "2026-11-27T02:15:00Z").unwrap();
        assert!(is_paused(&home, now));
        assert!(!is_paused(&home, "2026-11-27T02:15:00Z".parse().unwrap()));
        std::fs::write(pause_path(&home), "forever").unwrap();
        assert!(is_paused(&home, now));
        std::fs::remove_dir_all(&home).unwrap();
    }
}
