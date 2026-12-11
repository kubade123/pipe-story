//! A data folder that is gone (location.json names a folder that is not there: a drive that was
//! unplugged, a folder that was renamed). Kept out of location.rs, which the phone sync tool
//! shares and which must stay small.

use crate::location::{default_home, pointer_file, pointer_home};
use std::path::PathBuf;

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

/// Tests that change process environment variables take this lock (they run in threads).
#[cfg(test)]
pub static ENV_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

#[cfg(test)]
mod tests {
    use super::*;
    use crate::location::data_home;

    #[test]
    fn missing_pointer_rules() {
        // it changes process environment variables
        let _g = super::ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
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
