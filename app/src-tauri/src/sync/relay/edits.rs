//! The edit event log (docs/RELAY.md §5): `{op, target, value, device, hlc}` events from the
//! devices, applied in `hlc` order on the main PC, last writer wins per field. Applying an
//! event writes the same small inbox file the LAN call writes (`todos.rs`, `feedback.rs`,
//! `pause.rs`), so the pipeline does not change.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use super::super::store::{now_ms, read_json, write_json};
use super::super::{feedback, pause, todos};

/// `<wall ms, 15 digits>-<counter, 4 hex>-<device id>`: string order = time order.
pub fn hlc(wall_ms: u64, counter: u16, device: &str) -> String {
    format!("{wall_ms:015}-{counter:04x}-{device}")
}

/// (wall ms, counter, device) of a stamp; None when it is not one.
pub fn parse_hlc(s: &str) -> Option<(u64, u16, &str)> {
    let (wall, rest) = s.split_at_checked(15)?;
    let rest = rest.strip_prefix('-')?;
    let (ctr, dev) = rest.split_at_checked(4)?;
    let dev = dev.strip_prefix('-')?;
    if !wall.bytes().all(|c| c.is_ascii_digit())
        || !ctr
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
        || !super::super::api::valid_device_id(dev)
    {
        return None;
    }
    Some((wall.parse().ok()?, u16::from_str_radix(ctr, 16).ok()?, dev))
}

/// How far ahead of this PC's clock a stamp may be. A device whose clock is further ahead
/// would win every later edit and drag the PC's clock with it, so its events are refused.
pub const MAX_AHEAD_MS: u64 = 5 * 60_000;

/// A hybrid logical clock: `next` never goes back, `observe` takes in what others stamped.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Clock {
    pub wall: u64,
    pub counter: u16,
}

impl Clock {
    pub fn next(&mut self, now: u64, device: &str) -> String {
        if now > self.wall {
            self.wall = now;
            self.counter = 0;
        } else {
            self.counter = self.counter.saturating_add(1);
        }
        hlc(self.wall, self.counter, device)
    }

    /// Stamps more than `MAX_AHEAD_MS` ahead of `now` are ignored.
    pub fn observe(&mut self, stamp: &str, now: u64) {
        if let Some((w, c, _)) = parse_hlc(stamp) {
            if w <= now.saturating_add(MAX_AHEAD_MS) && (w, c) > (self.wall, self.counter) {
                self.wall = w;
                self.counter = c;
            }
        }
    }
}

/// A checked event and the field(s) it writes.
#[derive(Clone, Debug, PartialEq)]
pub struct Event {
    pub op: String,
    pub target: String,
    pub value: Value,
    pub device: String,
    pub hlc: String,
}

impl Event {
    pub fn fields(&self) -> Vec<String> {
        if self.op == "pause.set" && self.target == "both" {
            return vec!["pause.set|pc".into(), "pause.set|phone".into()];
        }
        vec![format!("{}|{}", self.op, self.target)]
    }

    fn wall_ms(&self) -> u64 {
        parse_hlc(&self.hlc).map(|h| h.0).unwrap_or(0)
    }

    pub fn to_json(&self) -> Value {
        json!({"op": self.op, "target": self.target, "value": self.value, "device": self.device, "hlc": self.hlc})
    }
}

/// Check one event from device `device` (the blob's owner). Err: why it is dropped.
pub fn check(v: &Value, device: &str) -> Result<Event, String> {
    let s = |k: &str| v.get(k).and_then(Value::as_str).unwrap_or("").to_string();
    let (op, target, stamp) = (s("op"), s("target"), s("hlc"));
    let value = v.get("value").cloned().unwrap_or(Value::Null);
    let (_, _, dev) = parse_hlc(&stamp).ok_or("bad hlc")?;
    if dev != device || s("device") != device {
        return Err("event of another device".into());
    }
    let ok = match op.as_str() {
        "todo.status" => {
            todos::valid_id(&target) && matches!(value.as_str(), Some("open" | "done"))
        }
        "bet.side" => {
            feedback::valid_date(&target)
                && matches!(value.as_str(), Some("agree" | "disagree" | "none"))
        }
        "rating.set" => {
            feedback::valid_date(&target)
                && matches!(
                    value.get("rating").and_then(Value::as_str),
                    Some("yes" | "so" | "no" | "none")
                )
        }
        "pause.set" => {
            matches!(target.as_str(), "phone" | "pc" | "both")
                && matches!(
                    value.get("action").and_then(Value::as_str),
                    Some("pause" | "resume")
                )
                && (value
                    .get("until_ms")
                    .is_none_or(|u| u.is_null() || u.is_u64()))
        }
        "moment.caption" => return Err("captions cannot be edited from a phone yet".into()),
        _ => return Err(format!("unknown op {op:?}")),
    };
    if !ok {
        return Err(format!("bad target or value for {op}"));
    }
    Ok(Event {
        op,
        target,
        value,
        device: device.to_string(),
        hlc: stamp,
    })
}

fn lww_path(home: &Path) -> PathBuf {
    home.join("relay").join("lww.json")
}

pub fn conflicts_path(home: &Path) -> PathBuf {
    home.join("relay").join("conflicts.jsonl")
}

#[derive(Debug, Default)]
pub struct Report {
    pub applied: usize,
    pub skipped: usize,
    pub failed: usize,
    /// events refused because their stamp is more than `MAX_AHEAD_MS` ahead of the PC
    pub ahead: usize,
    /// `{field, lost: event, kept: {hlc, value}, at_ms}` of each conflict, also in conflicts.jsonl;
    /// a refused event is one too, with `reason: "clock_ahead"` and no `kept`
    pub conflicts: Vec<Value>,
}

/// Write one event the way the LAN call would.
fn write(home: &Path, ev: &Event, now: u64) -> Result<(), String> {
    let ms = ev.wall_ms().min(now).max(1);
    match ev.op.as_str() {
        "todo.status" => todos::receive(
            home,
            &json!({"changes": [{"id": ev.target, "status": ev.value, "updated_ms": ms}]}),
        )
        .map(drop),
        "bet.side" => feedback::receive(
            home,
            &json!({"changes": [{"kind": "side", "date": ev.target, "side": ev.value, "updated_ms": ms}]}),
        )
        .map(drop),
        "rating.set" => feedback::receive(
            home,
            &json!({"changes": [{"kind": "rating", "date": ev.target, "rating": ev.value["rating"],
                "reasons": ev.value.get("reasons").cloned().unwrap_or(json!([])), "updated_ms": ms}]}),
        )
        .map(drop),
        "pause.set" => pause::from_phone(
            home,
            &ev.device,
            &json!({"scope": ev.target, "action": ev.value["action"], "until_ms": ev.value.get("until_ms"), "at_ms": ms}),
            now,
        )
        .map(drop),
        _ => Err("unknown op".into()),
    }
}

/// Apply events (any order; they are sorted here) with last-writer-wins per field.
/// `clock` takes in every stamp seen.
pub fn apply(home: &Path, mut events: Vec<Event>, clock: &mut Clock) -> Report {
    let mut lww: BTreeMap<String, Value> = read_json(&lww_path(home))
        .and_then(|v| v.as_object().cloned())
        .map(|m| m.into_iter().collect())
        .unwrap_or_default();
    events.sort_by(|a, b| a.hlc.cmp(&b.hlc));
    events.dedup_by(|a, b| a.hlc == b.hlc && a.op == b.op && a.target == b.target);
    let now = now_ms();
    let mut rep = Report::default();
    for ev in events {
        let fields = ev.fields();
        if ev.wall_ms() > now.saturating_add(MAX_AHEAD_MS) {
            rep.ahead += 1;
            let c = json!({"field": fields[0], "lost": ev.to_json(), "reason": "clock_ahead", "at_ms": now});
            append_conflict(home, &c);
            rep.conflicts.push(c);
            continue;
        }
        clock.observe(&ev.hlc, now);
        // the newest stamp any of its fields already has
        let newest = fields
            .iter()
            .filter_map(|f| lww.get(f))
            .max_by(|a, b| a["hlc"].as_str().cmp(&b["hlc"].as_str()))
            .cloned();
        if let Some(kept) = newest.filter(|k| k["hlc"].as_str() >= Some(ev.hlc.as_str())) {
            rep.skipped += 1;
            let kept_dev = kept["hlc"]
                .as_str()
                .and_then(parse_hlc)
                .map(|h| h.2.to_string());
            if kept["value"] != ev.value && kept_dev.as_deref() != Some(ev.device.as_str()) {
                let c =
                    json!({"field": fields[0], "lost": ev.to_json(), "kept": kept, "at_ms": now});
                append_conflict(home, &c);
                rep.conflicts.push(c);
            }
            continue;
        }
        match write(home, &ev, now) {
            Ok(()) => {
                rep.applied += 1;
                for f in fields {
                    lww.insert(f, json!({"hlc": ev.hlc, "value": ev.value}));
                }
            }
            Err(_) => rep.failed += 1,
        }
    }
    let _ = write_json(&lww_path(home), &Value::Object(lww.into_iter().collect()));
    rep
}

fn append_conflict(home: &Path, c: &Value) {
    use std::io::Write;
    let p = conflicts_path(home);
    let _ = std::fs::create_dir_all(p.parent().unwrap_or(home));
    if let Ok(mut f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(p)
    {
        let _ = writeln!(f, "{c}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    const A: &str = "android-00000000000000aa";
    const B: &str = "android-00000000000000bb";

    fn home(tag: &str) -> PathBuf {
        let h = std::env::temp_dir().join(format!("ps-relay-edits-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&h);
        fs::create_dir_all(&h).unwrap();
        h
    }

    fn ev(dev: &str, wall: u64, ctr: u16, op: &str, target: &str, value: Value) -> Event {
        check(
            &json!({"op": op, "target": target, "value": value, "device": dev, "hlc": hlc(wall, ctr, dev)}),
            dev,
        )
        .unwrap()
    }

    #[test]
    fn hlc_orders_as_strings_and_never_goes_back() {
        assert!(hlc(999, 0, A) < hlc(1000, 0, A));
        assert!(hlc(1000, 0, B) < hlc(1000, 1, A));
        assert_eq!(parse_hlc(&hlc(1234, 10, A)), Some((1234, 10, A)));
        for bad in [
            "",
            "123-0000-x",
            "00000000000123x-0000-android-00000000000000aa",
        ] {
            assert!(parse_hlc(bad).is_none(), "{bad}");
        }
        let mut c = Clock::default();
        let a = c.next(1000, "pc-1");
        let b = c.next(900, "pc-1"); // the wall clock went back
        assert!(b > a);
        c.observe(&hlc(5000, 3, A), 1000);
        assert!(c.next(1000, "pc-1") > hlc(5000, 3, A));
        // a stamp far in the future does not move the clock
        c.observe(&hlc(5000 + MAX_AHEAD_MS + 1_000_000, 0, A), 1000);
        assert!(c.next(1000, "pc-1") < hlc(1_000_000, 0, A));
    }

    #[test]
    fn bad_events_are_dropped_alone() {
        let now = now_ms();
        for (e, why) in [
            (
                json!({"op":"todo.status","target":"../x","value":"done","device":A,"hlc":hlc(now,0,A)}),
                "target",
            ),
            (
                json!({"op":"todo.status","target":"td-aa","value":"dropped","device":A,"hlc":hlc(now,0,A)}),
                "value",
            ),
            (
                json!({"op":"bet.side","target":"2026-12-01","value":"agree","device":A,"hlc":hlc(now,0,B)}),
                "other device's stamp",
            ),
            (
                json!({"op":"rm","target":"x","value":1,"device":A,"hlc":hlc(now,0,A)}),
                "op",
            ),
            (
                json!({"op":"moment.caption","target":"m1","value":"hi","device":A,"hlc":hlc(now,0,A)}),
                "reserved",
            ),
            (
                json!({"op":"pause.set","target":"pc","value":{"action":"stop"},"device":A,"hlc":hlc(now,0,A)}),
                "pause",
            ),
        ] {
            assert!(check(&e, A).is_err(), "{why}");
        }
    }

    /// A phone whose clock is years ahead must not win every later edit: its event is
    /// refused (a Jobs entry), the PC clock stays, and a later honest edit applies.
    #[test]
    fn stamps_far_ahead_are_refused() {
        let h = home("ahead");
        let now = now_ms();
        fs::write(
            h.join("todos.json"),
            json!({"v":1,"todos":[{"id":"td-aaaa","text":"x","status":"open","updated_ms":now - 3_600_000}]}).to_string(),
        )
        .unwrap();
        let mut clock = Clock::default();
        let year = 365 * 86_400_000;
        let r = apply(
            &h,
            vec![
                ev(A, now + year, 0, "todo.status", "td-aaaa", json!("done")),
                // a little ahead is fine (clocks drift)
                ev(B, now + 60_000, 0, "bet.side", "2026-12-01", json!("agree")),
            ],
            &mut clock,
        );
        assert_eq!((r.applied, r.ahead, r.conflicts.len()), (1, 1, 1));
        assert_eq!(r.conflicts[0]["reason"], "clock_ahead");
        assert_eq!(r.conflicts[0]["lost"]["device"], A);
        assert!(
            clock.wall <= now + 60_000,
            "the PC clock was not dragged forward"
        );
        assert!(fs::read_to_string(conflicts_path(&h))
            .unwrap()
            .contains("clock_ahead"));
        // B's honest edit later on the same field wins: the refused one left no trace in LWW
        let r = apply(
            &h,
            vec![ev(
                B,
                now + 1_000,
                0,
                "todo.status",
                "td-aaaa",
                json!("open"),
            )],
            &mut clock,
        );
        assert_eq!((r.applied, r.skipped), (1, 0));
    }

    #[test]
    fn last_writer_wins_in_hlc_order_and_conflicts_are_logged() {
        let h = home("lww");
        let now = now_ms();
        fs::write(
            h.join("todos.json"),
            json!({"v":1,"todos":[{"id":"td-aaaa","text":"x","status":"open","updated_ms":now - 3_600_000}]}).to_string(),
        )
        .unwrap();
        let mut clock = Clock::default();
        // delivered out of order: B's later "open" must win over A's earlier "done"
        let r = apply(
            &h,
            vec![
                ev(B, now - 1_000, 0, "todo.status", "td-aaaa", json!("open")),
                ev(A, now - 2_000, 0, "todo.status", "td-aaaa", json!("done")),
                ev(A, now - 2_000, 0, "bet.side", "2026-12-01", json!("agree")),
            ],
            &mut clock,
        );
        assert_eq!((r.applied, r.skipped), (3, 0));
        assert_eq!(todos::list(&h)["todos"][0]["status"], "open");
        assert_eq!(feedback::list(&h)["sides"]["2026-12-01"], "agree");
        // A's old edit arrives again (re-delivery): skipped, a conflict (it wanted another value)
        let r = apply(
            &h,
            vec![ev(
                A,
                now - 2_000,
                0,
                "todo.status",
                "td-aaaa",
                json!("done"),
            )],
            &mut clock,
        );
        assert_eq!((r.applied, r.skipped, r.conflicts.len()), (0, 1, 1));
        assert_eq!(r.conflicts[0]["kept"]["value"], "open");
        assert_eq!(
            fs::read_to_string(conflicts_path(&h))
                .unwrap()
                .lines()
                .count(),
            1
        );
        // B's own edit again: skipped, no conflict
        let r = apply(
            &h,
            vec![ev(
                B,
                now - 1_000,
                0,
                "todo.status",
                "td-aaaa",
                json!("open"),
            )],
            &mut clock,
        );
        assert_eq!((r.skipped, r.conflicts.len()), (1, 0));
        assert!(clock.wall >= now - 1_000);
    }

    #[test]
    fn pause_from_the_relay() {
        let h = home("pause");
        let now = now_ms();
        let mut clock = Clock::default();
        let r = apply(
            &h,
            vec![ev(
                A,
                now - 5_000,
                0,
                "pause.set",
                "both",
                json!({"action":"pause","until_ms":null}),
            )],
            &mut clock,
        );
        assert_eq!(r.applied, 1);
        let st = pause::state(&h, now_ms());
        assert_eq!(st["pc"]["paused"], true);
        assert_eq!(st["phone"]["paused"], true);
        // an older phone-only resume loses to the newer "both" pause
        let r = apply(
            &h,
            vec![ev(
                B,
                now - 9_000,
                0,
                "pause.set",
                "phone",
                json!({"action":"resume"}),
            )],
            &mut clock,
        );
        assert_eq!((r.applied, r.conflicts.len()), (0, 1));
        let r = apply(
            &h,
            vec![ev(
                B,
                now - 1_000,
                0,
                "pause.set",
                "pc",
                json!({"action":"resume"}),
            )],
            &mut clock,
        );
        assert_eq!(r.applied, 1);
        let st = pause::state(&h, now_ms());
        assert_eq!(st["pc"]["paused"], false);
        assert_eq!(st["phone"]["paused"], true);
    }
}
