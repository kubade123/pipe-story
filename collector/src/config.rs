//! `pipestory.toml` loading (PRD §10). Only the keys the M1 collector needs are
//! read; every other key (profile, llm, ...) is ignored. Missing file or
//! missing keys fall back to the PRD defaults.

use serde::Deserialize;
use std::path::Path;

use crate::timeutil::{DayStart, Tz};

#[derive(Debug, Clone, Deserialize)]
#[serde(default)]
pub struct Config {
    pub timezone: String,
    pub day_start: String,
    pub poll_seconds: u64,
    pub idle_threshold_seconds: u64,
    pub passive_apps: Vec<String>,
    pub passive_title_patterns: Vec<String>,
    pub denylist_apps: Vec<String>,
    pub denylist_title_patterns: Vec<String>,
}

impl Default for Config {
    fn default() -> Self {
        Config {
            timezone: "system".into(),
            day_start: "04:00".into(),
            poll_seconds: 5,
            idle_threshold_seconds: 300,
            passive_apps: vec!["Zoom.exe".into(), "ms-teams.exe".into()],
            passive_title_patterns: vec!["YouTube".into(), "Netflix".into()],
            denylist_apps: vec![],
            denylist_title_patterns: vec![],
        }
    }
}

/// Config after validation, with parsed time settings.
#[derive(Debug, Clone)]
pub struct Settings {
    pub raw: Config,
    pub tz: Tz,
    pub day_start: DayStart,
}

impl Config {
    pub fn parse(text: &str) -> Result<Config, String> {
        toml::from_str(text).map_err(|e| format!("invalid pipestory.toml: {e}"))
    }

    /// Load from `path`; a missing file gives the defaults.
    pub fn load(path: &Path) -> Result<Config, String> {
        match std::fs::read_to_string(path) {
            Ok(text) => Config::parse(&text),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Config::default()),
            Err(e) => Err(format!("cannot read {}: {e}", path.display())),
        }
    }

    pub fn settings(self) -> Result<Settings, String> {
        let tz = Tz::parse(&self.timezone)?;
        let day_start = DayStart::parse(&self.day_start)?;
        if self.poll_seconds == 0 || self.poll_seconds > 60 {
            return Err("poll_seconds must be between 1 and 60".into());
        }
        Ok(Settings { raw: self, tz, day_start })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults_when_empty() {
        let c = Config::parse("").unwrap();
        assert_eq!(c.day_start, "04:00");
        assert_eq!(c.poll_seconds, 5);
        assert_eq!(c.idle_threshold_seconds, 300);
        assert!(c.passive_apps.iter().any(|a| a == "Zoom.exe"));
    }

    #[test]
    fn ignores_unrelated_sections() {
        let text = r#"
day_start = "05:30"
denylist_apps = ["KeePass.exe"]
stories_dir = "C:/x"
[profile]
name = "x"
[llm]
allow_cloud = false
"#;
        let s = Config::parse(text).unwrap().settings().unwrap();
        assert_eq!(s.raw.denylist_apps, vec!["KeePass.exe".to_string()]);
        assert_eq!(s.day_start.minutes(), 5 * 60 + 30);
    }

    #[test]
    fn rejects_bad_day_start() {
        let c = Config::parse("day_start = \"25:00\"").unwrap();
        assert!(c.settings().is_err());
    }
}
