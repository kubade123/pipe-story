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
    /// `[screenshots]` (M5, opt-in)
    pub screenshots: crate::shots::ShotConfig,
    /// `[music]` (0.15): what plays on this PC, the episode's soundtrack
    pub music: crate::media::MusicConfig,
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
            screenshots: crate::shots::ShotConfig::default(),
            music: crate::media::MusicConfig::default(),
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
        // Same leniency as the pipeline: a BOM and Markdown fence lines (```toml)
        // pasted from the guide are ignored.
        let text: String = text
            .chars()
            .filter_map(|c| match c {
                '\u{feff}' | '\u{200b}' | '\u{200c}' | '\u{200d}' | '\u{2060}' | '\u{ad}' | '\0' => None,
                '\u{a0}' | '\u{2007}' | '\u{202f}' | '\u{2002}' | '\u{2003}' | '\u{2009}' | '\u{3000}' => Some(' '),
                '\u{201c}' | '\u{201d}' | '\u{201e}' => Some('"'),
                '\u{2018}' | '\u{2019}' | '\u{201a}' => Some('\''),
                c => Some(c),
            })
            .collect();
        let cleaned: String = text
            .lines()
            .map(|l| if is_fence(l) { "" } else { l })
            .collect::<Vec<_>>()
            .join("\n");
        toml::from_str(&cleaned).map_err(|e| format!("invalid pipestory.toml: {e}"))
    }

    /// Load from `path`; a missing file gives the defaults. Accepts UTF-8 with or
    /// without BOM and UTF-16 with BOM (what Windows PowerShell 5.1 writes).
    pub fn load(path: &Path) -> Result<Config, String> {
        match std::fs::read(path) {
            Ok(bytes) => Config::parse(&decode_text(&bytes)?),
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

fn is_fence(line: &str) -> bool {
    let t = line.trim();
    (t.starts_with("```") || t.starts_with("~~~")) && t[3..].chars().all(|c| c.is_alphanumeric() || c == '-' || c == '_')
}

/// Bytes of pipestory.toml -> text: UTF-8 (BOM optional) or UTF-16 LE/BE with BOM.
pub fn decode_text(b: &[u8]) -> Result<String, String> {
    let utf16 = |le: bool| {
        let (pairs, _) = b[2..].as_chunks::<2>();
        let units: Vec<u16> = pairs
            .iter()
            .map(|c| if le { u16::from_le_bytes(*c) } else { u16::from_be_bytes(*c) })
            .collect();
        String::from_utf16(&units).map_err(|_| "pipestory.toml is not valid UTF-16".to_string())
    };
    if b.starts_with(&[0xFF, 0xFE]) {
        return utf16(true);
    }
    if b.starts_with(&[0xFE, 0xFF]) {
        return utf16(false);
    }
    let b = b.strip_prefix(&[0xEF, 0xBB, 0xBF]).unwrap_or(b);
    String::from_utf8(b.to_vec()).map_err(|_| "pipestory.toml is not saved as UTF-8".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bom_utf16_and_fences_are_accepted() {
        let toml = "```toml\n\u{200b}day_start\u{a0}= \u{201c}05:00\u{201d}\n```\n";
        let mut utf8_bom = vec![0xEF, 0xBB, 0xBF];
        utf8_bom.extend_from_slice(toml.as_bytes());
        let mut utf16 = vec![0xFF, 0xFE];
        for u in toml.encode_utf16() {
            utf16.extend_from_slice(&u.to_le_bytes());
        }
        for bytes in [utf8_bom, utf16] {
            let c = Config::parse(&decode_text(&bytes).unwrap()).unwrap();
            assert_eq!(c.day_start, "05:00");
        }
        assert!(decode_text(&[0x6E, 0xE9, 0x0A]).is_err());
    }

    #[test]
    fn defaults_when_empty() {
        let c = Config::parse("").unwrap();
        assert_eq!(c.day_start, "04:00");
        assert_eq!(c.poll_seconds, 5);
        assert_eq!(c.idle_threshold_seconds, 300);
        assert!(c.passive_apps.iter().any(|a| a == "Zoom.exe"));
        assert!(c.music.pc, "music from this PC is on by default");
        let off = Config::parse("[music]\npc = false\ncounts = \"music\"\n").unwrap();
        assert!(!off.music.pc);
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
