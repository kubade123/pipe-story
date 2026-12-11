//! Bet sides and story ratings for the phone (F2/I1). `bets.json` and `ratings.json` are written only
//! by the pipeline (pipeline/pipestory/bets.py, ratings.py), `bets_view.json` too ("Prediksi kemarin" per
//! episode day and the score); this module reads them. A tap from the phone is dropped as a small file in
//! `feedback_inbox/` that the pipeline applies on its next read (the latest timestamp wins, so a change
//! made on the PC after the tap stays).
//!
//! * `GET /v1/feedback` -> `{days, score, sides, ratings, server_time_ms}` (pending taps applied).
//! * `POST /v1/feedback` `{changes: [event]}` -> the same answer. An event is
//!   `{kind:"side", date, side: agree|disagree|none, updated_ms}` or
//!   `{kind:"rating", date, rating: yes|so|no|none, reasons: [...], updated_ms}`.
//!   One bad event refuses the whole call (400); the same event twice is harmless.

use std::fs;
use std::path::Path;

use serde_json::{json, Map, Value};

use super::store::{now_ms, read_json, write_atomic};

const MAX_CHANGES: usize = 200;
const REASONS: [&str; 5] = [
    "too_long",
    "wrong_fact",
    "not_funny",
    "too_shallow",
    "other",
];

pub fn valid_date(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() != 10 || b[4] != b'-' || b[7] != b'-' {
        return false;
    }
    let digits = |r: std::ops::Range<usize>| b[r].iter().all(u8::is_ascii_digit);
    if !(digits(0..4) && digits(5..7) && digits(8..10)) {
        return false;
    }
    let (m, d) = (
        s[5..7].parse::<u32>().unwrap_or(0),
        s[8..10].parse::<u32>().unwrap_or(0),
    );
    (1..=12).contains(&m) && (1..=31).contains(&d)
}

fn inbox(home: &Path) -> std::path::PathBuf {
    home.join("feedback_inbox")
}

fn events(home: &Path) -> Vec<Value> {
    let mut ev: Vec<Value> = fs::read_dir(inbox(home))
        .map(|r| {
            r.flatten()
                .filter(|e| e.file_name().to_string_lossy().ends_with(".json"))
                .filter_map(|e| read_json(&e.path()))
                .collect()
        })
        .unwrap_or_default();
    ev.sort_by_key(|e| e["updated_ms"].as_u64().unwrap_or(0));
    ev
}

/// What the phone shows: the pipeline's files with the pending taps applied.
pub fn list(home: &Path) -> Value {
    let view = read_json(&home.join("bets_view.json")).unwrap_or(Value::Null);
    let bets = read_json(&home.join("bets.json")).unwrap_or(Value::Null);
    let rates = read_json(&home.join("ratings.json")).unwrap_or(Value::Null);
    let mut sides: Map<String, Value> = bets["sides"].as_object().cloned().unwrap_or_default();
    let mut side_ms: Map<String, Value> = bets["ms"].as_object().cloned().unwrap_or_default();
    let mut ratings: Map<String, Value> = rates["ratings"].as_object().cloned().unwrap_or_default();
    for ev in events(home) {
        let (Some(kind), Some(day), ms) = (
            ev["kind"].as_str(),
            ev["date"].as_str(),
            ev["updated_ms"].as_u64().unwrap_or(0),
        ) else {
            continue;
        };
        if kind == "side" {
            if ms <= side_ms.get(day).and_then(Value::as_u64).unwrap_or(0) {
                continue;
            }
            side_ms.insert(day.into(), json!(ms));
            match ev["side"].as_str() {
                Some(s @ ("agree" | "disagree")) => sides.insert(day.into(), json!(s)),
                _ => sides.remove(day),
            };
        } else if kind == "rating" {
            if ms <= ratings.get(day).and_then(|r| r["ms"].as_u64()).unwrap_or(0) {
                continue;
            }
            match ev["rating"].as_str() {
                Some(r @ ("yes" | "so" | "no")) => ratings.insert(
                    day.into(),
                    json!({"rating": r, "reasons": ev["reasons"], "ms": ms}),
                ),
                _ => ratings.remove(day),
            };
        }
    }
    json!({
        "days": view.get("days").cloned().unwrap_or_else(|| json!({})),
        "score": view.get("score").cloned().unwrap_or(Value::Null),
        "sides": sides,
        "ratings": ratings,
        "server_time_ms": now_ms(),
    })
}

fn clean(c: &Value, now: u64) -> Result<Value, String> {
    let day = c.get("date").and_then(Value::as_str).unwrap_or("");
    let ms = c.get("updated_ms").and_then(Value::as_u64).unwrap_or(0);
    if !valid_date(day) || ms == 0 {
        return Err("bad change".into());
    }
    // a phone clock running ahead must not outvote a later change on the PC
    let ms = ms.min(now);
    match c.get("kind").and_then(Value::as_str) {
        Some("side") => {
            let s = c.get("side").and_then(Value::as_str).unwrap_or("");
            if !matches!(s, "agree" | "disagree" | "none") {
                return Err("bad change".into());
            }
            Ok(json!({"kind": "side", "date": day, "side": s, "updated_ms": ms}))
        }
        Some("rating") => {
            let r = c.get("rating").and_then(Value::as_str).unwrap_or("");
            if !matches!(r, "yes" | "so" | "no" | "none") {
                return Err("bad change".into());
            }
            let mut why: Vec<&str> = Vec::new();
            for x in c
                .get("reasons")
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
            {
                let x = x
                    .as_str()
                    .filter(|x| REASONS.contains(x))
                    .ok_or("bad change")?;
                if !why.contains(&x) {
                    why.push(x);
                }
            }
            if matches!(r, "yes" | "none") {
                why.clear();
            }
            Ok(
                json!({"kind": "rating", "date": day, "rating": r, "reasons": why, "updated_ms": ms}),
            )
        }
        _ => Err("bad change".into()),
    }
}

/// Store the phone's taps. `Err` = a bad request (the whole call is refused).
pub fn receive(home: &Path, b: &Value) -> Result<Value, String> {
    let changes = b
        .get("changes")
        .and_then(Value::as_array)
        .ok_or("changes missing")?;
    if changes.len() > MAX_CHANGES {
        return Err("too many changes".into());
    }
    let now = now_ms();
    let ok: Vec<Value> = changes
        .iter()
        .map(|c| clean(c, now))
        .collect::<Result<_, _>>()?;
    let dir = inbox(home);
    for (i, ev) in ok.iter().enumerate() {
        let name = format!("{}-{}-{}.json", now, i, super::random_hex(4));
        write_atomic(&dir.join(name), ev.to_string().as_bytes()).map_err(|e| e.to_string())?;
    }
    Ok(list(home))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn home(tag: &str) -> std::path::PathBuf {
        let h = std::env::temp_dir().join(format!("ps-feedback-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&h);
        fs::create_dir_all(&h).unwrap();
        h
    }

    #[test]
    fn dates() {
        assert!(valid_date("2026-11-27"));
        for bad in [
            "2026-13-01",
            "2026-11-32",
            "26-11-27",
            "2026-11-2x",
            "../../etc/pw",
            "2026/11/27",
            "",
        ] {
            assert!(!valid_date(bad), "{bad}");
        }
    }

    #[test]
    fn taps_show_at_once_and_the_pc_wins_when_later() {
        let h = home("a");
        let now = now_ms();
        fs::write(
            h.join("bets.json"),
            json!({"v":1,"sides":{"2026-11-26":"agree"},"ms":{"2026-11-26": now - 1_000}})
                .to_string(),
        )
        .unwrap();
        fs::write(
            h.join("ratings.json"),
            json!({"v":1,"ratings":{"2026-11-25":{"rating":"yes","reasons":[],"ms":now - 1_000}}})
                .to_string(),
        )
        .unwrap();
        fs::write(
            h.join("bets_view.json"),
            json!({"v":1,"days":{"2026-11-27":{"yesterday":{"date":"2026-11-26","prediction":"p","verdict":"hit"},"checkable":true}},"score":{"narrator":{"hit":1,"of":1}}}).to_string(),
        )
        .unwrap();
        let r = receive(
            &h,
            &json!({"changes":[
                {"kind":"side","date":"2026-11-26","side":"disagree","updated_ms":now - 5_000},
                {"kind":"side","date":"2026-11-27","side":"agree","updated_ms":now - 5_000},
                {"kind":"rating","date":"2026-11-27","rating":"no","reasons":["too_long","too_long"],"updated_ms":now - 5_000},
                {"kind":"rating","date":"2026-11-25","rating":"no","updated_ms":now - 5_000}
            ]}),
        )
        .unwrap();
        assert_eq!(r["sides"]["2026-11-26"], "agree", "the PC changed it later");
        assert_eq!(r["sides"]["2026-11-27"], "agree");
        assert_eq!(r["ratings"]["2026-11-27"]["rating"], "no");
        assert_eq!(r["ratings"]["2026-11-27"]["reasons"], json!(["too_long"]));
        assert_eq!(r["ratings"]["2026-11-25"]["rating"], "yes");
        assert_eq!(r["days"]["2026-11-27"]["yesterday"]["verdict"], "hit");
        assert_eq!(fs::read_dir(inbox(&h)).unwrap().count(), 4);
    }

    #[test]
    fn a_tap_can_be_taken_back() {
        let h = home("c");
        let now = now_ms();
        let r = receive(&h, &json!({"changes":[
            {"kind":"rating","date":"2026-11-27","rating":"so","reasons":["other"],"updated_ms":now - 9_000},
            {"kind":"rating","date":"2026-11-27","rating":"none","updated_ms":now - 8_000}
        ]})).unwrap();
        assert!(r["ratings"].get("2026-11-27").is_none());
    }

    #[test]
    fn bad_changes_are_refused_whole() {
        let h = home("b");
        for b in [
            json!({}),
            json!({"changes":[{"kind":"side","date":"2026-11-27","side":"agree"}]}),
            json!({"changes":[{"kind":"side","date":"../x","side":"agree","updated_ms":5}]}),
            json!({"changes":[{"kind":"side","date":"2026-11-27","side":"maybe","updated_ms":5}]}),
            json!({"changes":[{"kind":"rating","date":"2026-11-27","rating":"great","updated_ms":5}]}),
            json!({"changes":[{"kind":"rating","date":"2026-11-27","rating":"no","reasons":["rm -rf"],"updated_ms":5}]}),
            json!({"changes":[{"kind":"boom","date":"2026-11-27","updated_ms":5}]}),
            // one good, one bad: nothing is stored
            json!({"changes":[{"kind":"side","date":"2026-11-27","side":"agree","updated_ms":5},{"kind":"side","date":"x","side":"agree","updated_ms":5}]}),
        ] {
            assert!(receive(&h, &b).is_err(), "{b}");
        }
        assert!(!inbox(&h).exists());
        let many = json!({"changes": (0..201).map(|_| json!({"kind":"side","date":"2026-11-27","side":"agree","updated_ms":5})).collect::<Vec<_>>()});
        assert!(receive(&h, &many).is_err());
    }
}
