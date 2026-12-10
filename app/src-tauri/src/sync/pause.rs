//! Pause for the PC and the phone (0.16). One place decides what is paused, for the
//! desktop app (tray, Health), the sync API the phone calls, and `pipestory-sync`.
//!
//! * `pause_until`: the collector's own pause file for the PC (absent = recording,
//!   `forever`, or an RFC 3339 UTC instant). Unchanged format.
//! * `phone_pause.json`: `{until: null | "forever" | "<UTC>", from_ms, updated_ms, by}`.
//!   The phone reads it over `GET /v1/pause` on app open and every sync and takes it
//!   over when `updated_ms` is newer than the last one it applied. A resume is kept as
//!   `until: null` (a newer `updated_ms`), so it reaches the phone too.
//! * `pause_log.jsonl`: every pause and resume, `{target, action, at_ms, until_ms, by}`.
//!   The pipeline turns it into paused windows and drops anything read later from inside
//!   them (Chrome history, phone usage and songs; pipeline/pipestory/pause.py).

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use super::store::{iso_utc, write_atomic};

/// None = recording; Some(None) = paused until resumed; Some(Some(ms)) = paused until ms.
pub type Until = Option<Option<u64>>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Scope {
    Both,
    Pc,
    Phone,
}

impl Scope {
    /// `both` (also a missing scope: the default), `pc`, `phone`.
    pub fn parse(s: Option<&str>) -> Option<Scope> {
        match s.unwrap_or("both") {
            "both" | "" => Some(Scope::Both),
            "pc" => Some(Scope::Pc),
            "phone" => Some(Scope::Phone),
            _ => None,
        }
    }
    pub fn pc(self) -> bool {
        self != Scope::Phone
    }
    pub fn phone(self) -> bool {
        self != Scope::Pc
    }
}

pub fn pc_path(home: &Path) -> PathBuf {
    home.join("pause_until")
}

pub fn phone_path(home: &Path) -> PathBuf {
    home.join("phone_pause.json")
}

pub fn log_path(home: &Path) -> PathBuf {
    home.join("pause_log.jsonl")
}

fn days_from_civil(y: i64, m: u32, d: u32) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = y.div_euclid(400);
    let yoe = y.rem_euclid(400);
    let mp = (m as i64 + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d as i64 - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + doe - 719_468
}

/// `2026-11-27T02:15:00Z`, `2026-11-27T02:15:00.123+07:00` -> epoch ms (no chrono here:
/// `pipestory-sync` builds this file without it).
pub fn parse_rfc3339_ms(s: &str) -> Option<u64> {
    let s = s.trim();
    let b = s.as_bytes();
    if b.len() < 20
        || b[4] != b'-'
        || b[7] != b'-'
        || !matches!(b[10], b'T' | b't' | b' ')
        || b[13] != b':'
        || b[16] != b':'
    {
        return None;
    }
    let num = |a: usize, z: usize| -> Option<i64> {
        let t = s.get(a..z)?;
        t.bytes()
            .all(|c| c.is_ascii_digit())
            .then(|| t.parse().ok())?
    };
    let (y, mo, d, h, mi, se) = (
        num(0, 4)?,
        num(5, 7)?,
        num(8, 10)?,
        num(11, 13)?,
        num(14, 16)?,
        num(17, 19)?,
    );
    if !(1..=12).contains(&mo) || !(1..=31).contains(&d) || h > 23 || mi > 59 || se > 60 {
        return None;
    }
    let mut i = 19;
    let mut frac_ms = 0i64;
    if b.get(i) == Some(&b'.') {
        i += 1;
        let start = i;
        while i < b.len() && b[i].is_ascii_digit() {
            i += 1;
        }
        let digits = &s[start..i];
        if digits.is_empty() {
            return None;
        }
        let ms3: String = digits.chars().chain("000".chars()).take(3).collect();
        frac_ms = ms3.parse().ok()?;
    }
    let offset_min = match s.get(i..)? {
        "Z" | "z" => 0,
        o if o.len() == 6 && (o.starts_with('+') || o.starts_with('-')) && &o[3..4] == ":" => {
            let hh: i64 = o[1..3].parse().ok()?;
            let mm: i64 = o[4..6].parse().ok()?;
            let v = hh * 60 + mm;
            if o.starts_with('-') {
                -v
            } else {
                v
            }
        }
        _ => return None,
    };
    let days = days_from_civil(y, mo as u32, d as u32);
    let secs = days * 86_400 + h * 3600 + mi * 60 + se - offset_min * 60;
    u64::try_from(secs * 1000 + frac_ms).ok()
}

/// The pause file's text at `now` (the collector's rules: an instant in the past = recording).
pub fn until_from_text(text: Option<&str>, now: u64) -> Until {
    let s = text?.trim();
    if s == "forever" {
        return Some(None);
    }
    let t = parse_rfc3339_ms(s)?;
    (now < t).then_some(Some(t))
}

fn until_text(u: Option<u64>) -> String {
    match u {
        None => "forever".into(),
        Some(ms) => iso_utc(ms),
    }
}

pub fn pc(home: &Path, now: u64) -> Until {
    until_from_text(fs::read_to_string(pc_path(home)).ok().as_deref(), now)
}

/// The phone's pause as the PC knows it, and when it last changed (PC clock).
pub fn phone(home: &Path, now: u64) -> (Until, Value) {
    let v = fs::read_to_string(phone_path(home))
        .ok()
        .and_then(|t| serde_json::from_str::<Value>(&t).ok())
        .unwrap_or(Value::Null);
    let u = until_from_text(v.get("until").and_then(Value::as_str), now);
    (u, v)
}

fn side_json(u: Until) -> Value {
    let until = u.flatten();
    json!({
        "paused": u.is_some(),
        "forever": u == Some(None),
        "until_ms": until,
        "until_utc": until.map(iso_utc),
    })
}

/// What `GET /v1/pause` answers and the desktop UI shows.
pub fn state(home: &Path, now: u64) -> Value {
    let (ph, raw) = phone(home, now);
    let mut phone = side_json(ph);
    phone["updated_ms"] = json!(raw.get("updated_ms").and_then(Value::as_u64).unwrap_or(0));
    phone["from_ms"] = json!(raw.get("from_ms").and_then(Value::as_u64));
    json!({ "v": 1, "pc": side_json(pc(home, now)), "phone": phone, "server_time_ms": now })
}

fn log_line(
    home: &Path,
    target: &str,
    action: &str,
    at_ms: u64,
    until: Option<Option<u64>>,
    by: &str,
) {
    let line = json!({
        "v": 1, "target": target, "action": action, "at_ms": at_ms,
        "until_ms": until.flatten(), "forever": until == Some(None), "by": by,
    });
    let _ = fs::create_dir_all(home);
    if let Ok(mut f) = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(log_path(home))
    {
        let _ = writeln!(f, "{line}");
    }
}

/// `minutes`: Some(m > 0) = for m minutes, None (or 0) = until resumed.
pub fn until_for(minutes: Option<i64>, now: u64) -> Option<u64> {
    match minutes {
        Some(m) if m > 0 => Some(now + m as u64 * 60_000),
        _ => None,
    }
}

/// Pause (`pause = Some(until)`) or resume (`None`) the sides in `scope`. `at_ms` is when
/// it happened (a phone that was offline sends its own time; clamped to the last 3 days).
pub fn apply(
    home: &Path,
    scope: Scope,
    pause: Option<Option<u64>>,
    by: &str,
    at_ms: u64,
    now: u64,
) -> Result<Value, String> {
    let at = at_ms.clamp(now.saturating_sub(3 * 86_400_000), now);
    fs::create_dir_all(home).map_err(|e| e.to_string())?;
    if scope.pc() {
        match pause {
            Some(u) => {
                fs::write(pc_path(home), until_text(u)).map_err(|e| format!("cannot pause: {e}"))?
            }
            None => {
                let _ = fs::remove_file(pc_path(home));
            }
        }
        log_line(
            home,
            "pc",
            if pause.is_some() { "pause" } else { "resume" },
            at,
            pause,
            by,
        );
    }
    if scope.phone() {
        let doc = json!({
            "until": pause.map(until_text),
            "from_ms": pause.map(|_| at),
            "updated_ms": now,
            "by": by,
        });
        write_atomic(&phone_path(home), doc.to_string().as_bytes())
            .map_err(|e| format!("cannot pause the phone: {e}"))?;
        log_line(
            home,
            "phone",
            if pause.is_some() { "pause" } else { "resume" },
            at,
            pause,
            by,
        );
    }
    Ok(state(home, now))
}

/// `POST /v1/pause` from a phone: `{scope, action: "pause"|"resume", until_ms?, at_ms?}`
/// (`until_ms` missing or null = until resumed).
pub fn from_phone(home: &Path, dev: &str, b: &Value, now: u64) -> Result<Value, String> {
    let scope = Scope::parse(b.get("scope").and_then(Value::as_str)).ok_or("bad scope")?;
    let at = b.get("at_ms").and_then(Value::as_u64).unwrap_or(now);
    let pause = match b.get("action").and_then(Value::as_str) {
        Some("pause") => Some(b.get("until_ms").and_then(Value::as_u64)),
        Some("resume") => None,
        _ => return Err("bad action".into()),
    };
    if let Some(Some(u)) = pause {
        if u <= now {
            // already over on the PC's clock: nothing to pause any more, but log the window
            log_line(
                home,
                if scope.pc() { "pc" } else { "phone" },
                "expired",
                at,
                pause,
                dev,
            );
            return Ok(state(home, now));
        }
    }
    apply(home, scope, pause, dev, at, now)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn home(tag: &str) -> PathBuf {
        let h = std::env::temp_dir().join(format!("ps-pause-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&h);
        fs::create_dir_all(&h).unwrap();
        h
    }

    #[test]
    fn parses_what_chrono_and_the_collector_write() {
        let t = parse_rfc3339_ms("2026-11-27T02:15:00Z").unwrap();
        assert_eq!(iso_utc(t), "2026-11-27T02:15:00Z");
        assert_eq!(
            parse_rfc3339_ms("2026-11-27T02:15:00.500+00:00"),
            Some(t + 500)
        );
        assert_eq!(parse_rfc3339_ms("2026-11-27T09:15:00+07:00"), Some(t));
        assert_eq!(parse_rfc3339_ms("garbage"), None);
        assert_eq!(until_from_text(Some("forever\n"), t), Some(None));
        assert_eq!(
            until_from_text(Some("2026-11-27T02:15:00Z"), t - 1),
            Some(Some(t))
        );
        assert_eq!(until_from_text(Some("2026-11-27T02:15:00Z"), t), None);
        assert_eq!(Scope::parse(None), Some(Scope::Both));
        assert_eq!(Scope::parse(Some("tv")), None);
    }

    #[test]
    fn scopes_pause_and_resume_each_side() {
        let h = home("scopes");
        let now = parse_rfc3339_ms("2026-12-02T08:00:00Z").unwrap();
        let s = apply(
            &h,
            Scope::Pc,
            Some(until_for(Some(15), now)),
            "pc",
            now,
            now,
        )
        .unwrap();
        assert_eq!(s["pc"]["paused"], json!(true));
        assert_eq!(s["phone"]["paused"], json!(false));
        assert!(fs::read_to_string(pc_path(&h))
            .unwrap()
            .starts_with("2026-12-02T08:15:00"));
        let s = apply(&h, Scope::Both, Some(None), "pc", now + 1, now + 1).unwrap();
        assert_eq!(s["pc"]["forever"], json!(true));
        assert_eq!(s["phone"]["forever"], json!(true));
        assert_eq!(s["phone"]["updated_ms"], json!(now + 1));
        // the phone resumes only itself
        let s = from_phone(
            &h,
            "android-0123456789abcdef",
            &json!({"scope": "phone", "action": "resume"}),
            now + 2,
        )
        .unwrap();
        assert_eq!(s["pc"]["paused"], json!(true));
        assert_eq!(s["phone"]["paused"], json!(false));
        assert_eq!(
            s["phone"]["updated_ms"],
            json!(now + 2),
            "a resume is a newer state the phone takes over"
        );
        let log = fs::read_to_string(log_path(&h)).unwrap();
        assert_eq!(log.lines().count(), 4);
        assert!(from_phone(&h, "x", &json!({"action": "nap"}), now).is_err());
        let _ = fs::remove_dir_all(&h);
    }
}
