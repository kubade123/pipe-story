//! `apps.json` in the data folder: app key -> full executable path, so the
//! pipeline can draw each app's real icon on the snapshot cards (M3). Only apps
//! that passed the capture-time denylist are recorded; written when a new app
//! (or a new path) appears.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

pub fn apps_path(home: &Path) -> PathBuf {
    home.join("apps.json")
}

#[derive(Default)]
pub struct AppPaths {
    map: BTreeMap<String, String>,
    dirty: bool,
}

impl AppPaths {
    pub fn load(home: &Path) -> AppPaths {
        let map = std::fs::read_to_string(apps_path(home))
            .ok()
            .and_then(|s| serde_json::from_str::<BTreeMap<String, String>>(&s).ok())
            .unwrap_or_default();
        AppPaths { map, dirty: false }
    }

    /// Record `app_key` -> `path`; true if this changed anything.
    pub fn observe(&mut self, app_key: &str, path: &str) -> bool {
        if app_key.is_empty() || path.is_empty() || self.map.get(app_key).map(String::as_str) == Some(path) {
            return false;
        }
        self.map.insert(app_key.to_string(), path.to_string());
        self.dirty = true;
        true
    }

    pub fn get(&self, app_key: &str) -> Option<&str> {
        self.map.get(app_key).map(String::as_str)
    }

    /// Write atomically when something changed.
    pub fn save(&mut self, home: &Path) -> std::io::Result<()> {
        if !self.dirty {
            return Ok(());
        }
        std::fs::create_dir_all(home)?;
        let tmp = apps_path(home).with_extension("json.tmp");
        std::fs::write(&tmp, serde_json::to_vec_pretty(&self.map).unwrap_or_default())?;
        std::fs::rename(&tmp, apps_path(home))?;
        self.dirty = false;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn records_new_apps_and_survives_a_restart() {
        let home = std::env::temp_dir().join(format!("pipestory-apps-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&home);
        let mut a = AppPaths::load(&home);
        assert!(a.observe("Code.exe", r"C:\Users\x\AppData\Local\Programs\Microsoft VS Code\Code.exe"));
        assert!(!a.observe("Code.exe", r"C:\Users\x\AppData\Local\Programs\Microsoft VS Code\Code.exe"));
        assert!(!a.observe("", "x") && !a.observe("x.exe", ""));
        a.save(&home).unwrap();
        let b = AppPaths::load(&home);
        assert_eq!(
            b.get("Code.exe"),
            Some(r"C:\Users\x\AppData\Local\Programs\Microsoft VS Code\Code.exe")
        );
        std::fs::remove_dir_all(&home).unwrap();
    }
}
