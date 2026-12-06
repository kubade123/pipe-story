//! Where the data folder is. `PIPESTORY_HOME` wins; then `location.json` in the built-in
//! folder (`{"home": "D:\\PipeStory"}`, written by Settings > Storage > Move data folder);
//! else `%LOCALAPPDATA%\PipeStory`. The pipeline (config.py) and the collector
//! (collector/src/paths.rs) apply the same rules.

use std::path::PathBuf;

/// The built-in folder: it always holds `location.json`.
pub fn default_home() -> PathBuf {
    if let Some(l) = std::env::var_os("LOCALAPPDATA").filter(|v| !v.is_empty()) {
        return PathBuf::from(l).join("PipeStory");
    }
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_default();
    home.join(".local").join("share").join("PipeStory")
}

pub fn pointer_file() -> PathBuf {
    default_home().join("location.json")
}

/// The folder named in `location.json`, if any.
pub fn pointer_home() -> Option<PathBuf> {
    let text = std::fs::read_to_string(pointer_file()).ok()?;
    let v: serde_json::Value = serde_json::from_str(text.trim_start_matches('\u{feff}')).ok()?;
    let h = v.get("home")?.as_str()?.trim();
    (!h.is_empty()).then(|| PathBuf::from(h))
}

pub fn data_home() -> PathBuf {
    if let Some(h) = std::env::var_os("PIPESTORY_HOME").filter(|v| !v.is_empty()) {
        return PathBuf::from(h);
    }
    pointer_home().unwrap_or_else(default_home)
}
