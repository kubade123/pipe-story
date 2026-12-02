//! Stats for the phone (0.17, docs/ANDROID_COMPANION.md §3.7). The pipeline writes the
//! answers of the desktop Stats page for the recent days, weeks and months into
//! `stats/phone/` (`pipestory stats export`, pipeline/pipestory/stats_export.py); this
//! module only serves those files to a paired phone:
//!
//! * `GET /v1/stats` -> the index `{v, generated_utc, today, language, pages: {period: {from: hash}}}`
//! * `GET /v1/stats/<period>.<from>` -> one page (what the desktop Stats page shows)
//! * `POST /v1/icons/find` `{apps, names, sites}` -> `{apps, names, sites}`: data: URIs of the
//!   icons this PC has (PC apps, phone apps, sites) for the apps and sites on those pages.
//!
//! Nothing is computed here. When the pages are missing or older than `STALE_MS`, the
//! desktop app is asked (through `Hooks`) to export them again; a phone that finds no
//! pages yet waits for that. A headless service without hooks serves what is on disk.

use std::path::Path;
use std::time::Duration;

use serde_json::{json, Value};

use super::store::{now_ms, read_json};
use super::Shared;

/// Pages older than this are exported again in the background.
pub const STALE_MS: u64 = 10 * 60 * 1000;
/// A phone with no pages at all waits this long for the first export.
pub const FIRST_WAIT: Duration = Duration::from_secs(40);
const MAX_ASK: usize = 200;

fn err(code: u16, msg: &str) -> (u16, Value) {
    (code, json!({ "error": msg }))
}

fn dir(home: &Path) -> std::path::PathBuf {
    home.join("stats").join("phone")
}

/// `day.2026-11-29` (the name of a page file without `.json`).
pub fn valid_page(name: &str) -> bool {
    let Some((kind, from)) = name.split_once('.') else {
        return false;
    };
    let b = from.as_bytes();
    matches!(kind, "day" | "week" | "month")
        && b.len() == 10
        && b.iter().enumerate().all(|(i, c)| {
            if i == 4 || i == 7 {
                *c == b'-'
            } else {
                c.is_ascii_digit()
            }
        })
}

/// Age of the index in ms (None: no pages yet).
fn age_ms(home: &Path) -> Option<u64> {
    let m = std::fs::metadata(dir(home).join("index.json"))
        .ok()?
        .modified()
        .ok()?;
    let ms = m.duration_since(std::time::UNIX_EPOCH).ok()?.as_millis() as u64;
    Some(now_ms().saturating_sub(ms))
}

pub fn index(sh: &Shared) -> (u16, Value) {
    let age = age_ms(&sh.home);
    if let Some(h) = &sh.hooks {
        match age {
            None => (h.stats)(true),
            Some(a) if a > STALE_MS => (h.stats)(false),
            _ => {}
        }
    }
    match read_json(&dir(&sh.home).join("index.json")) {
        Some(v) => (200, v),
        None => err(404, "no stats on this PC yet"),
    }
}

pub fn page(home: &Path, name: &str) -> (u16, Value) {
    if !valid_page(name) {
        return err(400, "bad page");
    }
    match read_json(&dir(home).join(format!("{name}.json"))) {
        Some(v) => (200, v),
        None => err(404, "no such stats page"),
    }
}

/// `POST /v1/icons/find`
pub fn find_icons(sh: &Shared, b: &Value) -> (u16, Value) {
    let list = |k: &str| -> Vec<String> {
        b.get(k)
            .and_then(Value::as_array)
            .map(|a| {
                a.iter()
                    .filter_map(Value::as_str)
                    .filter(|s| !s.is_empty() && s.len() <= 200)
                    .take(MAX_ASK)
                    .map(str::to_string)
                    .collect()
            })
            .unwrap_or_default()
    };
    let (apps, names, sites) = (list("apps"), list("names"), list("sites"));
    match &sh.hooks {
        Some(h) => (200, (h.icons)(&apps, &names, &sites)),
        None => (200, json!({ "apps": {}, "names": {}, "sites": {} })),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn page_names() {
        assert!(valid_page("day.2026-11-29") && valid_page("month.2026-11-01"));
        assert!(!valid_page("year.2026-11-29") && !valid_page("day.2026-11-2"));
        assert!(!valid_page("day.../../x") && !valid_page("../index"));
        assert!(!valid_page("day.2026-11-29.json"));
    }
}
