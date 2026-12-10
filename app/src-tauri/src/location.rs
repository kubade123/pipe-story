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

/// `location.json` names a data folder that is not there (a drive that was unplugged, a folder
/// that was renamed). Never create it: that would start a new, empty data folder.
pub fn missing_pointer() -> Option<PathBuf> {
    if std::env::var_os("PIPESTORY_HOME").is_some_and(|v| !v.is_empty()) {
        return None;
    }
    let h = pointer_home()?;
    (!h.is_dir() && h != default_home()).then_some(h)
}

/// `create_dir_all(dir)` for the data folder, unless that is the missing folder of the pointer.
pub fn ensure_dir(dir: &std::path::Path) -> bool {
    if missing_pointer().is_some_and(|m| dir.starts_with(&m)) {
        return false;
    }
    std::fs::create_dir_all(dir).is_ok()
}

/// Point `location.json` at an existing folder, or (`None`) back at the built-in one.
pub fn write_pointer(home: Option<&std::path::Path>) -> Result<(), String> {
    let doc = match home {
        Some(h) => {
            if !h.is_dir() {
                return Err(format!("{} is not a folder", h.display()));
            }
            serde_json::json!({ "home": h.to_string_lossy() })
        }
        None => serde_json::json!({}),
    };
    let f = pointer_file();
    std::fs::create_dir_all(default_home()).map_err(|e| e.to_string())?;
    let tmp = f.with_extension("json.tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(&doc).unwrap_or_default())
        .map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, &f).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_pointer_rules() {
        // one test: it changes process environment variables
        let base = std::env::temp_dir().join(format!("ps-miss-{}", std::process::id()));
        let default = base.join("PipeStory");
        std::fs::create_dir_all(&default).unwrap();
        std::env::remove_var("PIPESTORY_HOME");
        std::env::set_var("LOCALAPPDATA", &base);
        assert_eq!(missing_pointer(), None); // no pointer
        let gone = base.join("usb").join("PipeStory");
        std::fs::write(
            default.join("location.json"),
            format!(
                r#"{{"home": {}}}"#,
                serde_json::json!(gone.to_string_lossy())
            ),
        )
        .unwrap();
        assert_eq!(missing_pointer(), Some(gone.clone()));
        assert!(
            !ensure_dir(&gone.join("logs")),
            "must not create the missing folder"
        );
        assert!(!base.join("usb").exists());
        std::env::set_var("PIPESTORY_HOME", base.join("env"));
        assert_eq!(missing_pointer(), None); // the env var wins
        std::env::remove_var("PIPESTORY_HOME");
        assert!(write_pointer(Some(&gone)).is_err()); // only an existing folder
        std::fs::create_dir_all(&gone).unwrap(); // the drive is back
        assert_eq!(missing_pointer(), None);
        assert!(ensure_dir(&gone.join("logs")));
        std::fs::remove_dir_all(&gone).unwrap();
        write_pointer(None).unwrap(); // use the default folder
        assert_eq!(missing_pointer(), None);
        assert_eq!(data_home(), default);
        let _ = std::fs::remove_dir_all(&base);
    }
}
