//! Languages for what Rust shows itself: the tray menu and tooltip (docs/I18N.md).
//! The translation files (pipeline/pipestory/locales/<code>.json) are embedded at
//! build time (build.rs), so a new language needs no code. The webview tells us the
//! app language (`set_language`); before it does, `[language] app` of pipestory.toml
//! decides ("auto" = the Windows display language). The same code goes to every
//! pipeline CLI call as PIPESTORY_LANG, so its messages and toasts match.

use std::path::Path;
use std::sync::{OnceLock, RwLock};

use serde_json::Value;

include!(concat!(env!("OUT_DIR"), "/locales.rs"));

pub const DEFAULT: &str = "en";

fn catalogs() -> &'static Vec<(String, Value)> {
    static C: OnceLock<Vec<(String, Value)>> = OnceLock::new();
    C.get_or_init(|| {
        LOCALES
            .iter()
            .filter_map(|(code, text)| {
                serde_json::from_str::<Value>(text)
                    .ok()
                    .map(|v| (code.to_string(), v))
            })
            .collect()
    })
}

fn lang_cell() -> &'static RwLock<String> {
    static L: OnceLock<RwLock<String>> = OnceLock::new();
    L.get_or_init(|| RwLock::new(DEFAULT.to_string()))
}

/// "id-ID", "in", "id_ID.UTF-8", "Indonesian" -> "id"; None if there is no such file.
pub fn normalize(code: &str) -> Option<String> {
    let c = code.trim().to_lowercase().replace('_', "-");
    let mut c = c.split(['.', '-']).next().unwrap_or("").to_string();
    if c == "in" || c.starts_with("indonesian") {
        c = "id".into();
    } else if c.starts_with("english") {
        c = "en".into();
    }
    catalogs().iter().any(|(k, _)| *k == c).then_some(c)
}

pub fn set(code: &str) -> String {
    let n = normalize(code).unwrap_or_else(|| DEFAULT.to_string());
    *lang_cell().write().unwrap_or_else(|e| e.into_inner()) = n.clone();
    n
}

pub fn lang() -> String {
    lang_cell()
        .read()
        .map(|l| l.clone())
        .unwrap_or_else(|_| DEFAULT.into())
}

fn lookup<'a>(code: &str, key: &str) -> Option<&'a Value> {
    let (_, root) = catalogs().iter().find(|(k, _)| k == code)?;
    key.split('.').try_fold(root, |cur, part| cur.get(part))
}

fn fill(text: &str, params: &[(&str, String)]) -> String {
    let mut s = text.to_string();
    for (k, v) in params {
        s = s.replace(&format!("{{{k}}}"), v);
    }
    s
}

/// `key` in `code` (English if missing there); plural objects pick by `count`.
pub fn tr_in(code: &str, key: &str, params: &[(&str, String)]) -> String {
    let (code, v) = match lookup(code, key) {
        Some(v) => (code.to_string(), v),
        None => match lookup(DEFAULT, key) {
            Some(v) => (DEFAULT.to_string(), v),
            None => return key.to_string(),
        },
    };
    let text = match v {
        Value::String(s) => s.clone(),
        Value::Object(forms) => {
            let one_other = lookup(&code, "meta.plural").and_then(Value::as_str) != Some("other");
            let n = params
                .iter()
                .find(|(k, _)| *k == "count")
                .and_then(|(_, v)| v.parse::<f64>().ok())
                .unwrap_or(0.0);
            let form = if one_other && n == 1.0 {
                "one"
            } else {
                "other"
            };
            forms
                .get(form)
                .or_else(|| forms.get("other"))
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string()
        }
        other => other.to_string(),
    };
    fill(&text, params)
}

/// `key` in the app language.
pub fn tr(key: &str, params: &[(&str, String)]) -> String {
    tr_in(&lang(), key, params)
}

/// The Windows display language (HKCU\Control Panel\International\LocaleName), else LANG.
pub fn system_language() -> String {
    #[cfg(windows)]
    {
        use winreg::enums::HKEY_CURRENT_USER;
        if let Ok(k) =
            winreg::RegKey::predef(HKEY_CURRENT_USER).open_subkey("Control Panel\\International")
        {
            if let Ok(name) = k.get_value::<String, _>("LocaleName") {
                if let Some(n) = normalize(&name) {
                    return n;
                }
            }
        }
    }
    for var in ["LC_ALL", "LC_MESSAGES", "LANG"] {
        if let Some(n) = std::env::var(var).ok().and_then(|v| normalize(&v)) {
            return n;
        }
    }
    DEFAULT.into()
}

/// `[language] app` from pipestory.toml ("auto" or missing -> the system language).
pub fn from_settings(home: &Path) -> String {
    let text = std::fs::read_to_string(home.join("pipestory.toml")).unwrap_or_default();
    let mut section = false;
    for line in text.lines() {
        let l = line.trim();
        if l.starts_with('[') {
            section = l == "[language]";
        } else if section {
            if let Some((k, v)) = l.split_once('=') {
                if k.trim() == "app" {
                    let v = v.split('#').next().unwrap_or("").trim().trim_matches('"');
                    if let Some(n) = normalize(v) {
                        return n;
                    }
                }
            }
        }
    }
    system_language()
}

/// Keys the tray uses (checked by the test above in every language).
pub const TRAY_KEYS: &[&str] = &[
    "tray.open",
    "tray.note",
    "tray.pause",
    "tray.pause15",
    "tray.pause60",
    "tray.pause_forever",
    "tray.resume",
    "tray.resume_label",
    "tray.shots_on",
    "tray.shots_off",
    "tray.run",
    "tray.running",
    "tray.settings",
    "tray.quit",
    "tray.tip_tracking",
    "tray.tip_shots",
    "tray.tip_paused",
    "tray.paused_until",
    "tray.paused_forever",
    "tray.scope_both",
    "tray.scope_pc",
    "tray.scope_phone",
    "tray.pc_recording",
    "tray.pc_paused_until",
    "tray.pc_paused_forever",
    "tray.phone_recording",
    "tray.phone_paused_until",
    "tray.phone_paused_forever",
];

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_tray_key_exists_in_every_language() {
        assert!(catalogs().len() >= 2, "en and id are embedded");
        for (code, _) in catalogs() {
            for key in TRAY_KEYS {
                assert!(lookup(code, key).is_some(), "{code}: {key}");
            }
        }
    }

    #[test]
    fn translate_and_fall_back() {
        assert_eq!(normalize("id-ID").as_deref(), Some("id"));
        assert_eq!(normalize("in").as_deref(), Some("id"));
        assert_eq!(normalize("fr-FR"), None);
        assert_eq!(tr_in("en", "tray.open", &[]), "Open today's episode");
        assert_ne!(tr_in("id", "tray.open", &[]), tr_in("en", "tray.open", &[]));
        assert_eq!(tr_in("id", "no.such.key", &[]), "no.such.key");
        assert_eq!(
            tr_in("en", "ui.health.restarted", &[("count", "1".into())]),
            "Restarted 1 time since PipeStory started."
        );
        assert_eq!(
            tr_in("en", "ui.health.restarted", &[("count", "2".into())]),
            "Restarted 2 times since PipeStory started."
        );
        assert!(tr_in("id", "tray.paused_until", &[("time", "14:30".into())]).contains("14:30"));
        let dir = std::env::temp_dir().join(format!("pipestory-i18n-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(
            dir.join("pipestory.toml"),
            "[language]\napp = \"id\"\nstories = \"same\"\n",
        )
        .unwrap();
        assert_eq!(from_settings(&dir), "id");
        let _ = std::fs::remove_dir_all(&dir);
    }
}
