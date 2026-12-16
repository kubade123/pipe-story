//! The sync API (docs/ANDROID_COMPANION.md §3). Every handler returns (status, JSON).
//! What the phone sends lands in inbox files; DuckDB is never touched here.

use std::fs;
use std::io::Write;
use std::net::IpAddr;
use std::path::Path;
use std::time::Instant;

use base64::Engine;
use serde_json::{json, Value};

use super::http::Request;
use super::store::{self, iso_utc, log, now_ms, utc_date};
use super::{ct_eq, random_hex, sha256_hex, Shared};

pub const MAX_USAGE_BODY: usize = 2 * 1024 * 1024;
pub const MAX_NOTE_BODY: usize = 12 * 1024 * 1024;
pub const MAX_MEDIA_BODY: usize = 2 * 1024 * 1024;
const MAX_EVENTS: usize = 5000;
const MAX_TRACKS: usize = 2000;
pub const MAX_HEALTH_BODY: usize = 1024 * 1024;
const MAX_SLEEPS: usize = 200;
const MAX_STEP_HOURS: usize = 2000;
const MAX_SLEEP_MS: u64 = 24 * 3600 * 1000;
const MAX_HOUR_STEPS: u64 = 50_000;
const MAX_SESSION_MS: u64 = 12 * 3600 * 1000;
const MAX_AGE_MS: u64 = 45 * 86_400 * 1000;
const MAX_WRONG_SECRETS: u32 = 5;

pub fn max_body(path: &str) -> usize {
    match path {
        "/v1/notes" => MAX_NOTE_BODY,
        "/v1/usage" => MAX_USAGE_BODY,
        "/v1/icons" => super::icons::MAX_ICONS_BODY,
        "/v1/media" => MAX_MEDIA_BODY,
        "/v1/health" => MAX_HEALTH_BODY,
        _ => 16 * 1024,
    }
}

fn err(code: u16, msg: &str) -> (u16, Value) {
    (code, json!({ "error": msg }))
}

pub fn valid_device_id(s: &str) -> bool {
    s.len() == 24
        && s.starts_with("android-")
        && s[8..]
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

pub fn valid_package(s: &str) -> bool {
    let parts: Vec<&str> = s.split('.').collect();
    s.len() <= 200
        && parts.len() >= 2
        && parts
            .iter()
            .all(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_'))
        && parts[0].as_bytes()[0].is_ascii_alphabetic()
}

/// A real calendar day as YYYY-MM-DD (`2026-13-45` and `2026-02-30` are refused).
fn valid_date(s: &str) -> bool {
    let b = s.as_bytes();
    let shape = b.len() == 10
        && b.iter().enumerate().all(|(i, c)| {
            if i == 4 || i == 7 {
                *c == b'-'
            } else {
                c.is_ascii_digit()
            }
        });
    if !shape {
        return false;
    }
    let num = |r: std::ops::Range<usize>| s[r].parse::<u32>().unwrap_or(0);
    let (y, m, d) = (num(0..4), num(5..7), num(8..10));
    let leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
    let days = match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 if leap => 29,
        2 => 28,
        _ => return false,
    };
    y >= 1970 && (1..=days).contains(&d)
}

/// An episode id: the day, or the day and `-p2`..`-p9` (several episodes a day).
fn valid_episode_id(s: &str) -> bool {
    match s.len() {
        10 => valid_date(s),
        13 => valid_date(&s[..10]) && matches!(s.as_bytes()[10..], [b'-', b'p', b'2'..=b'9']),
        _ => false,
    }
}

fn valid_id(s: &str, max: usize) -> bool {
    !s.is_empty() && s.len() <= max && s.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')
}

/// Printable text only, collapsed whitespace, capped.
fn clean_text(s: &str, max: usize) -> String {
    let t: String = s
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    t.split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(max)
        .collect()
}

pub fn handle(sh: &Shared, peer: IpAddr, req: &Request) -> (u16, Value) {
    let body = || serde_json::from_slice::<Value>(&req.body).unwrap_or(Value::Null);
    match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/v1/pair") => pair(sh, peer, &body()),
        (m, p) => {
            let Some(dev) = authenticate(sh, req.bearer.as_deref()) else {
                log(
                    &sh.home,
                    &format!("rejected {m} {p} from {peer}: unknown or revoked token"),
                );
                return err(
                    401,
                    "This phone is not paired with this PC (or was unpaired). Pair again.",
                );
            };
            match (m, p) {
                ("GET", "/v1/status") => status(sh, &dev),
                ("POST", "/v1/usage") => usage(sh, &dev, &body()),
                ("POST", "/v1/notes") => notes(sh, &dev, &body()),
                ("GET" | "POST", "/v1/icons") if sh.no_icons => {
                    log(
                        &sh.home,
                        &format!("{m} /v1/icons from {dev}: answered as a PC before 0.14 (404)"),
                    );
                    err(404, "no such call")
                }
                ("GET", "/v1/icons") => super::icons::list(&sh.home),
                ("POST", "/v1/icons") => super::icons::receive(&sh.home, &body()),
                // 0.17 Stats on the phone (a PC before 0.17 answers 404; the phone shows no Stats tab)
                ("GET", "/v1/stats") => {
                    touch(sh, &dev, |_| {});
                    super::stats::index(sh)
                }
                ("GET", p) if p.starts_with("/v1/stats/") => {
                    super::stats::page(&sh.home, &p["/v1/stats/".len()..])
                }
                ("POST", "/v1/icons/find") => super::stats::find_icons(sh, &body()),
                ("POST", "/v1/media") => media(sh, &dev, &body()),
                ("POST", "/v1/health") => health(sh, &dev, &body()),
                // 0.16 pause for PC + phone (a PC before 0.16 answers 404; the phone ignores it)
                ("GET", "/v1/pause") => {
                    touch(sh, &dev, |_| {});
                    (200, super::pause::state(&sh.home, now_ms()))
                }
                ("POST", "/v1/pause") => {
                    match super::pause::from_phone(&sh.home, &dev, &body(), now_ms()) {
                        Ok(v) => {
                            log(
                                &sh.home,
                                &format!(
                                    "pause change from {dev}: {}",
                                    String::from_utf8_lossy(&req.body)
                                        .chars()
                                        .take(200)
                                        .collect::<String>()
                                ),
                            );
                            (200, v)
                        }
                        Err(e) => err(400, &e),
                    }
                }
                // 0.24 to-dos from notes (a PC before 0.24 answers 404; the phone shows what it has)
                ("GET", "/v1/todos") => (200, super::todos::list(&sh.home)),
                ("POST", "/v1/todos") => match super::todos::receive(&sh.home, &body()) {
                    Ok(v) => (200, v),
                    Err(e) => err(400, &e),
                },
                // F2/I1 bet sides and story ratings (a PC before this answers 404; the phone keeps its queue)
                ("GET", "/v1/feedback") => (200, super::feedback::list(&sh.home)),
                ("POST", "/v1/feedback") => match super::feedback::receive(&sh.home, &body()) {
                    Ok(v) => (200, v),
                    Err(e) => err(400, &e),
                },
                ("GET", "/v1/episodes") => episodes(&sh.home),
                // 0.16.1 episode photos: the owner's list, and one picture's bytes
                ("GET", p) if p.starts_with("/v1/episodes/") && p.ends_with("/photos") => photos(
                    &sh.home,
                    &p["/v1/episodes/".len()..p.len() - "/photos".len()],
                ),
                // 0.20 a small copy (about 480 px, JPEG) for the phone's lists and reader
                ("GET", p) if p.starts_with("/v1/episodes/") && p.contains("/thumb/") => {
                    let rest = &p["/v1/episodes/".len()..];
                    let (date, tail) = rest.split_once("/thumb/").unwrap_or(("", ""));
                    thumb(&sh.home, date, tail)
                }
                ("GET", p) if p.starts_with("/v1/episodes/") && p.contains("/photo/") => {
                    let rest = &p["/v1/episodes/".len()..];
                    let (date, tail) = rest.split_once("/photo/").unwrap_or(("", ""));
                    photo(&sh.home, date, tail)
                }
                // 0.21.1 the day's notes (scrubbed text) and, per voice note, its words and audio
                ("GET", p) if p.starts_with("/v1/episodes/") && p.ends_with("/notes") => day_notes(
                    &sh.home,
                    &p["/v1/episodes/".len()..p.len() - "/notes".len()],
                ),
                ("GET", p) if p.starts_with("/v1/episodes/") && p.contains("/note/") => {
                    let rest = &p["/v1/episodes/".len()..];
                    let (date, tail) = rest.split_once("/note/").unwrap_or(("", ""));
                    note_part(&sh.home, date, tail)
                }
                ("GET", p) if p.starts_with("/v1/episodes/") && p.ends_with("/modes") => modes(
                    &sh.home,
                    &p["/v1/episodes/".len()..p.len() - "/modes".len()],
                ),
                ("GET", p) if p.starts_with("/v1/episodes/") => {
                    episode(&sh.home, &p["/v1/episodes/".len()..])
                }
                // relay (docs/RELAY.md §2.2): the key for a paired phone, while the relay is on
                ("GET", "/v1/relay") => {
                    log(&sh.home, &format!("relay key asked by {dev}"));
                    (200, super::relay::for_phone(&sh.home, &sh.pc_id))
                }
                ("POST", "/v1/unpair") => {
                    super::unpair(&sh.home, &dev);
                    log(&sh.home, &format!("unpaired {dev} from the phone ({peer})"));
                    (200, json!({ "ok": true }))
                }
                _ => err(404, "no such call"),
            }
        }
    }
}

/// An upload that came through the relay (docs/RELAY.md §4) instead of the LAN: the same
/// code and limits, no token (the blob was sealed with the library key and its device is
/// paired), and only what a phone uploads.
pub fn relay_call(sh: &Shared, dev: &str, path: &str, body: &Value) -> (u16, Value) {
    if body.to_string().len() > max_body(path) {
        return err(413, "too big");
    }
    match path {
        "/v1/usage" => usage(sh, dev, body),
        "/v1/media" => media(sh, dev, body),
        "/v1/notes" => notes(sh, dev, body),
        "/v1/health" => health(sh, dev, body),
        "/v1/icons" => super::icons::receive(&sh.home, body),
        _ => err(404, "no such call"),
    }
}

/// The answer of a GET call, for publishing it into the relay (docs/RELAY.md §6).
pub fn relay_get(sh: &Shared, path: &str) -> (u16, Value) {
    match path {
        "/v1/episodes" => return episodes(&sh.home),
        "/v1/pause" => return (200, super::pause::state(&sh.home, now_ms())),
        "/v1/todos" => return (200, super::todos::list(&sh.home)),
        "/v1/feedback" => return (200, super::feedback::list(&sh.home)),
        "/v1/stats" => return super::stats::index(sh),
        _ => {}
    }
    if let Some(page) = path.strip_prefix("/v1/stats/") {
        return super::stats::page(&sh.home, page);
    }
    let Some(rest) = path.strip_prefix("/v1/episodes/") else {
        return err(404, "no such call");
    };
    if let Some((date, tail)) = rest.split_once("/thumb/") {
        thumb(&sh.home, date, tail)
    } else if let Some(d) = rest.strip_suffix("/photos") {
        photos(&sh.home, d)
    } else if let Some(d) = rest.strip_suffix("/notes") {
        day_notes(&sh.home, d)
    } else if let Some(d) = rest.strip_suffix("/modes") {
        modes(&sh.home, d)
    } else {
        episode(&sh.home, rest)
    }
}

/// A known device token (checked before a big body is read, mod.rs `serve`).
pub fn authorized(sh: &Shared, token: Option<&str>) -> bool {
    authenticate(sh, token).is_some()
}

fn authenticate(sh: &Shared, token: Option<&str>) -> Option<String> {
    let t = token?;
    if t.len() != 64 {
        return None;
    }
    let h = sha256_hex(t.as_bytes());
    let _g = sh.devices_lock.lock().ok()?;
    store::load_devices(&sh.home)
        .iter()
        .find(|d| {
            d.get("token_sha256")
                .and_then(Value::as_str)
                .is_some_and(|x| ct_eq(x.as_bytes(), h.as_bytes()))
        })
        .and_then(|d| d.get("device_id").and_then(Value::as_str).map(String::from))
}

/// Update one device's record under the devices lock.
fn touch(sh: &Shared, dev: &str, f: impl FnOnce(&mut Value)) {
    let Ok(_g) = sh.devices_lock.lock() else {
        return;
    };
    let mut devs = store::load_devices(&sh.home);
    if let Some(d) = devs
        .iter_mut()
        .find(|d| d.get("device_id").and_then(Value::as_str) == Some(dev))
    {
        d["last_seen_utc"] = json!(iso_utc(now_ms()));
        f(d);
        let _ = store::save_devices(&sh.home, &devs);
    }
}

fn pair(sh: &Shared, peer: IpAddr, b: &Value) -> (u16, Value) {
    if !sh
        .pair_window
        .lock()
        .map(|mut w| w.allow())
        .unwrap_or(false)
    {
        log(
            &sh.home,
            &format!("pairing refused from {peer}: too many attempts"),
        );
        return err(429, "Too many pairing attempts. Wait a minute.");
    }
    let s = |k: &str| b.get(k).and_then(Value::as_str).unwrap_or("").to_string();
    let (secret, device_id) = (s("secret"), s("device_id"));
    if !valid_device_id(&device_id) {
        return err(400, "bad device id");
    }
    let mut pending = match sh.pending.lock() {
        Ok(p) => p,
        Err(_) => return err(500, "internal error"),
    };
    let Some(p) = pending.as_mut() else {
        log(
            &sh.home,
            &format!("pairing from {peer} refused: no pairing code is open"),
        );
        return err(
            403,
            "No pairing code is open on the PC. Show a new QR code in Settings.",
        );
    };
    if Instant::now() > p.expires {
        *pending = None;
        log(
            &sh.home,
            &format!("pairing from {peer} refused: the code expired"),
        );
        return err(
            403,
            "This pairing code expired. Show a new QR code on the PC.",
        );
    }
    if !ct_eq(secret.as_bytes(), p.secret.as_bytes()) {
        p.wrong += 1;
        log(
            &sh.home,
            &format!(
                "pairing from {peer}: wrong code ({} of {MAX_WRONG_SECRETS})",
                p.wrong
            ),
        );
        if p.wrong >= MAX_WRONG_SECRETS {
            *pending = None;
            log(
                &sh.home,
                "pairing code invalidated after too many wrong tries",
            );
        }
        return err(403, "Wrong pairing code.");
    }
    *pending = None; // one-time
    drop(pending);
    let token = random_hex(32);
    let name = {
        let n = clean_text(&s("device_name"), 60);
        if n.is_empty() {
            "Android phone".to_string()
        } else {
            n
        }
    };
    let now = iso_utc(now_ms());
    {
        let Ok(_g) = sh.devices_lock.lock() else {
            return err(500, "internal error");
        };
        let mut devs = store::load_devices(&sh.home);
        devs.retain(|d| d.get("device_id").and_then(Value::as_str) != Some(device_id.as_str()));
        devs.push(json!({
            "device_id": device_id,
            "name": name,
            "app_version": clean_text(&s("app_version"), 20),
            "token_sha256": sha256_hex(token.as_bytes()),
            "paired_utc": now,
            "last_seen_utc": now,
            "events_received": 0,
            "notes_received": 0,
            "recent_batches": [],
        }));
        if store::save_devices(&sh.home, &devs).is_err() {
            return err(500, "cannot save the device on the PC");
        }
    }
    log(
        &sh.home,
        &format!("paired {device_id} ({name}) from {peer}"),
    );
    (
        200,
        json!({ "token": token, "pc_id": sh.pc_id, "pc_name": sh.pc_name, "api": 1 }),
    )
}

/// `[music] phone` in pipestory.toml (0.15; off unless the owner turned it on). Read
/// only: the pipeline writes the file.
pub fn music_phone_on(home: &Path) -> bool {
    phone_flag(home, "[music]")
}

/// `[health] phone`: sleep and steps from Health Connect (off unless turned on).
pub fn health_phone_on(home: &Path) -> bool {
    phone_flag(home, "[health]")
}

/// `phone = true` inside one section of pipestory.toml.
fn phone_flag(home: &Path, section: &str) -> bool {
    let Ok(text) = fs::read_to_string(home.join("pipestory.toml")) else {
        return false;
    };
    let mut in_section = false;
    for line in text.lines() {
        let l = line.trim().trim_start_matches('\u{feff}');
        if l.starts_with('[') {
            in_section = l.split('#').next().unwrap_or("").trim() == section;
        } else if in_section {
            if let Some((k, v)) = l.split_once('=') {
                if k.trim() == "phone" {
                    return v.split('#').next().unwrap_or("").trim() == "true";
                }
            }
        }
    }
    false
}

/// The PC's `day_start` ("HH:MM", top of pipestory.toml; "04:00" when not set): the
/// phone's default note day follows it.
pub fn day_start(home: &Path) -> String {
    let text = fs::read_to_string(home.join("pipestory.toml")).unwrap_or_default();
    for line in text.lines() {
        let l = line.trim().trim_start_matches('\u{feff}');
        if l.starts_with('[') {
            break; // only the top level
        }
        if let Some((k, v)) = l.split_once('=') {
            if k.trim() == "day_start" {
                let v = v
                    .split('#')
                    .next()
                    .unwrap_or("")
                    .trim()
                    .trim_matches(|c| c == '"' || c == '\'');
                let ok = v.split_once(':').is_some_and(|(h, m)| {
                    h.parse::<u32>().is_ok_and(|h| h < 24)
                        && m.len() == 2
                        && m.parse::<u32>().is_ok_and(|m| m < 60)
                });
                if ok {
                    return format!("{:0>5}", v);
                }
            }
        }
    }
    "04:00".into()
}

fn status(sh: &Shared, dev: &str) -> (u16, Value) {
    let mut out = json!({ "pc_name": sh.pc_name, "pc_id": sh.pc_id, "server_time_ms": now_ms(), "server_time_utc": iso_utc(now_ms()), "music": music_phone_on(&sh.home), "day_start": day_start(&sh.home) });
    touch(sh, dev, |d| {
        out["device_name"] = d.get("name").cloned().unwrap_or(Value::Null);
        out["last_upload_utc"] = d.get("last_upload_utc").cloned().unwrap_or(Value::Null);
    });
    (200, out)
}

fn usage(sh: &Shared, dev: &str, b: &Value) -> (u16, Value) {
    let batch = b.get("batch_id").and_then(Value::as_str).unwrap_or("");
    if !valid_id(batch, 64) {
        return err(400, "bad batch_id");
    }
    let Some(events) = b.get("events").and_then(Value::as_array) else {
        return err(400, "events missing");
    };
    if events.len() > MAX_EVENTS {
        return err(413, "too many events in one batch");
    }
    let mut seen = false;
    touch(sh, dev, |d| {
        seen = d["recent_batches"]
            .as_array()
            .is_some_and(|a| a.iter().any(|x| x.as_str() == Some(batch)));
    });
    if seen {
        return (
            200,
            json!({ "accepted": 0, "duplicates": events.len(), "batch": "already received" }),
        );
    }
    let now = now_ms();
    let mut by_day: std::collections::BTreeMap<String, Vec<String>> = Default::default();
    let mut rejected = 0usize;
    for e in events {
        let id = e.get("id").and_then(Value::as_str).unwrap_or("");
        let pkg = e.get("package").and_then(Value::as_str).unwrap_or("");
        let (s, en) = (
            e.get("start_ms").and_then(Value::as_u64).unwrap_or(0),
            e.get("end_ms").and_then(Value::as_u64).unwrap_or(0),
        );
        if !valid_id(id, 64)
            || !valid_package(pkg)
            || en <= s
            || en - s > MAX_SESSION_MS
            || s + MAX_AGE_MS < now
            || s > now + 86_400_000
        {
            rejected += 1;
            continue;
        }
        let label = e
            .get("label")
            .and_then(Value::as_str)
            .map(|l| clean_text(l, 100));
        let line = json!({
            "v": 1, "id": id, "device_id": dev, "package": pkg, "label": label,
            "start_ms": s, "end_ms": en, "batch_id": batch, "received_ms": now,
        });
        by_day
            .entry(utc_date(s))
            .or_default()
            .push(line.to_string());
    }
    let dir = sh.home.join("inbox").join("android").join(dev);
    if let Err(e) = fs::create_dir_all(&dir) {
        return err(500, &format!("cannot write the inbox: {e}"));
    }
    let mut accepted = 0usize;
    for (day, lines) in &by_day {
        let p = dir.join(format!("usage-{day}.jsonl"));
        let r = fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&p)
            .and_then(|mut f| {
                f.write_all((lines.join("\n") + "\n").as_bytes())?;
                f.sync_all()
            });
        if let Err(e) = r {
            return err(500, &format!("cannot write the inbox: {e}"));
        }
        accepted += lines.len();
    }
    touch(sh, dev, |d| {
        let mut rb: Vec<Value> = d["recent_batches"].as_array().cloned().unwrap_or_default();
        rb.push(json!(batch));
        let n = rb.len();
        if n > store::MAX_RECENT_BATCHES {
            rb.drain(..n - store::MAX_RECENT_BATCHES);
        }
        d["recent_batches"] = json!(rb);
        d["last_upload_utc"] = json!(iso_utc(now));
        d["events_received"] = json!(d["events_received"].as_u64().unwrap_or(0) + accepted as u64);
    });
    (
        200,
        json!({ "accepted": accepted, "rejected": rejected, "duplicates": 0 }),
    )
}

/// 0.15 music: songs that played on the phone, `{batch_id, tracks: [{id, package, label,
/// title, artist, album, start_ms, end_ms}]}` -> `inbox/android/<dev>/media-<UTC date>.jsonl`.
/// With `[music] phone` off on the PC nothing is stored (`music: false` tells the phone).
fn media(sh: &Shared, dev: &str, b: &Value) -> (u16, Value) {
    let batch = b.get("batch_id").and_then(Value::as_str).unwrap_or("");
    if !valid_id(batch, 64) {
        return err(400, "bad batch_id");
    }
    let Some(tracks) = b.get("tracks").and_then(Value::as_array) else {
        return err(400, "tracks missing");
    };
    if tracks.len() > MAX_TRACKS {
        return err(413, "too many tracks in one batch");
    }
    if !music_phone_on(&sh.home) {
        return (
            200,
            json!({ "accepted": 0, "ignored": tracks.len(), "music": false }),
        );
    }
    let mut seen = false;
    touch(sh, dev, |d| {
        seen = d["recent_batches"]
            .as_array()
            .is_some_and(|a| a.iter().any(|x| x.as_str() == Some(batch)));
    });
    if seen {
        return (
            200,
            json!({ "accepted": 0, "duplicates": tracks.len(), "batch": "already received", "music": true }),
        );
    }
    let now = now_ms();
    let mut by_day: std::collections::BTreeMap<String, Vec<String>> = Default::default();
    let mut rejected = 0usize;
    for t in tracks {
        let id = t.get("id").and_then(Value::as_str).unwrap_or("");
        let pkg = t.get("package").and_then(Value::as_str).unwrap_or("");
        let (s, en) = (
            t.get("start_ms").and_then(Value::as_u64).unwrap_or(0),
            t.get("end_ms").and_then(Value::as_u64).unwrap_or(0),
        );
        let text = |k: &str, max: usize| {
            t.get(k)
                .and_then(Value::as_str)
                .map(|v| clean_text(v, max))
                .filter(|v| !v.is_empty())
        };
        let Some(title) = text("title", 200) else {
            rejected += 1;
            continue;
        };
        if !valid_id(id, 64)
            || !valid_package(pkg)
            || en <= s
            || en - s > MAX_SESSION_MS
            || s + MAX_AGE_MS < now
            || s > now + 86_400_000
        {
            rejected += 1;
            continue;
        }
        let line = json!({
            "v": 1, "id": id, "device_id": dev, "package": pkg, "label": text("label", 100),
            "title": title, "artist": text("artist", 200), "album": text("album", 200),
            "start_ms": s, "end_ms": en, "batch_id": batch, "received_ms": now,
        });
        by_day
            .entry(utc_date(s))
            .or_default()
            .push(line.to_string());
    }
    let dir = sh.home.join("inbox").join("android").join(dev);
    if let Err(e) = fs::create_dir_all(&dir) {
        return err(500, &format!("cannot write the inbox: {e}"));
    }
    let mut accepted = 0usize;
    for (day, lines) in &by_day {
        let p = dir.join(format!("media-{day}.jsonl"));
        let r = fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&p)
            .and_then(|mut f| {
                f.write_all((lines.join("\n") + "\n").as_bytes())?;
                f.sync_all()
            });
        if let Err(e) = r {
            return err(500, &format!("cannot write the inbox: {e}"));
        }
        accepted += lines.len();
    }
    touch(sh, dev, |d| {
        let mut rb: Vec<Value> = d["recent_batches"].as_array().cloned().unwrap_or_default();
        rb.push(json!(batch));
        let n = rb.len();
        if n > store::MAX_RECENT_BATCHES {
            rb.drain(..n - store::MAX_RECENT_BATCHES);
        }
        d["recent_batches"] = json!(rb);
        d["last_upload_utc"] = json!(iso_utc(now));
        d["tracks_received"] = json!(d["tracks_received"].as_u64().unwrap_or(0) + accepted as u64);
    });
    (
        200,
        json!({ "accepted": accepted, "rejected": rejected, "duplicates": 0, "music": true }),
    )
}

/// Sleep sessions and hourly step counts from Health Connect, `{batch_id, sleep: [{id,
/// start_ms, end_ms}], steps: [{id, start_ms, end_ms, count}]}` ->
/// `inbox/android/<dev>/health-<UTC date>.jsonl`. An id comes again when its value changes
/// (the pipeline keeps the latest). With `[health] phone` off nothing is stored
/// (`health: false` tells the phone).
fn health(sh: &Shared, dev: &str, b: &Value) -> (u16, Value) {
    let batch = b.get("batch_id").and_then(Value::as_str).unwrap_or("");
    if !valid_id(batch, 64) {
        return err(400, "bad batch_id");
    }
    let list = |k: &str| b.get(k).and_then(Value::as_array).cloned();
    let (Some(sleep), Some(steps)) = (list("sleep"), list("steps")) else {
        return err(400, "sleep or steps missing");
    };
    if sleep.len() > MAX_SLEEPS || steps.len() > MAX_STEP_HOURS {
        return err(413, "too many records in one batch");
    }
    let total = sleep.len() + steps.len();
    if !health_phone_on(&sh.home) {
        return (
            200,
            json!({ "accepted": 0, "ignored": total, "health": false }),
        );
    }
    let mut seen = false;
    touch(sh, dev, |d| {
        seen = d["recent_batches"]
            .as_array()
            .is_some_and(|a| a.iter().any(|x| x.as_str() == Some(batch)));
    });
    if seen {
        return (
            200,
            json!({ "accepted": 0, "duplicates": total, "batch": "already received", "health": true }),
        );
    }
    let now = now_ms();
    let mut by_day: std::collections::BTreeMap<String, Vec<String>> = Default::default();
    let mut rejected = 0usize;
    let items = sleep
        .iter()
        .map(|v| ("sleep", v))
        .chain(steps.iter().map(|v| ("steps", v)));
    for (kind, v) in items {
        let id = v.get("id").and_then(Value::as_str).unwrap_or("");
        let num = |k: &str| v.get(k).and_then(Value::as_u64);
        let (s, en) = (num("start_ms").unwrap_or(0), num("end_ms").unwrap_or(0));
        let max = if kind == "sleep" {
            MAX_SLEEP_MS
        } else {
            3600 * 1000
        };
        let count = num("count").filter(|c| *c <= MAX_HOUR_STEPS);
        if !valid_id(id, 64)
            || en <= s
            || en - s > max
            || (kind == "steps" && count.is_none())
            || s + MAX_AGE_MS < now
            || s > now + 86_400_000
        {
            rejected += 1;
            continue;
        }
        let mut line = json!({
            "v": 1, "type": kind, "id": id, "device_id": dev,
            "start_ms": s, "end_ms": en, "batch_id": batch, "received_ms": now,
        });
        if kind == "steps" {
            line["count"] = json!(count);
        }
        by_day
            .entry(utc_date(s))
            .or_default()
            .push(line.to_string());
    }
    let dir = sh.home.join("inbox").join("android").join(dev);
    if let Err(e) = fs::create_dir_all(&dir) {
        return err(500, &format!("cannot write the inbox: {e}"));
    }
    let mut accepted = 0usize;
    for (day, lines) in &by_day {
        let p = dir.join(format!("health-{day}.jsonl"));
        let r = fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&p)
            .and_then(|mut f| {
                f.write_all((lines.join("\n") + "\n").as_bytes())?;
                f.sync_all()
            });
        if let Err(e) = r {
            return err(500, &format!("cannot write the inbox: {e}"));
        }
        accepted += lines.len();
    }
    touch(sh, dev, |d| {
        let mut rb: Vec<Value> = d["recent_batches"].as_array().cloned().unwrap_or_default();
        rb.push(json!(batch));
        let n = rb.len();
        if n > store::MAX_RECENT_BATCHES {
            rb.drain(..n - store::MAX_RECENT_BATCHES);
        }
        d["recent_batches"] = json!(rb);
        d["last_upload_utc"] = json!(iso_utc(now));
    });
    (
        200,
        json!({ "accepted": accepted, "rejected": rejected, "duplicates": 0, "health": true }),
    )
}

/// `2026-11-28T01:30:45Z` -> `20261128T013045Z` (the note file stem, docs/NOTES_FORMAT.md §1).
pub fn compact_utc(s: &str) -> Option<String> {
    let b = s.as_bytes();
    let shape = b.len() == 20
        && b.iter().enumerate().all(|(i, c)| match i {
            4 | 7 => *c == b'-',
            10 => *c == b'T',
            13 | 16 => *c == b':',
            19 => *c == b'Z',
            _ => c.is_ascii_digit(),
        });
    shape.then(|| s.replace(['-', ':'], ""))
}

/// A phone note, delivered as docs/NOTES_FORMAT.md v1 says: into
/// `media/<story_date>/note-<recorded>-<hex>.json` (+ audio with the same stem),
/// audio first, the JSON last through a `.tmp` rename. The desktop pipeline ingests it.
fn notes(sh: &Shared, dev: &str, b: &Value) -> (u16, Value) {
    let s = |k: &str| b.get(k).and_then(Value::as_str).unwrap_or("").to_string();
    let (id, kind, day) = (s("note_id"), s("kind"), s("story_date"));
    let hex: String = id
        .chars()
        .filter(|c| *c != '-')
        .collect::<String>()
        .to_ascii_lowercase();
    let recorded = if s("recorded_utc").is_empty() {
        s("created_utc")
    } else {
        s("recorded_utc")
    };
    let Some(compact) = compact_utc(&recorded) else {
        return err(400, "bad recorded_utc");
    };
    if !valid_id(&id, 64)
        || hex.len() < 8
        || !hex.bytes().all(|c| c.is_ascii_hexdigit())
        || !valid_date(&day)
        || !matches!(kind.as_str(), "text" | "voice" | "photo")
    {
        return err(400, "bad note_id, kind or story_date");
    }
    if kind == "photo" {
        return phone_photo(sh, dev, b, &id, &hex, &recorded, &day);
    }
    let stem = format!("note-{compact}-{}", &hex[..hex.len().min(16)]);
    let dir = sh.home.join("media").join(&day);
    let meta = dir.join(format!("{stem}.json"));
    if meta.exists() {
        return (200, json!({ "stored": true, "duplicate": true }));
    }
    let text = clean_text_keep_lines(&s("text"), 5000);
    let mut audio = Value::Null;
    let mut duration = Value::Null;
    if kind == "voice" {
        let ext = match s("audio_mime").as_str() {
            "audio/mp4" | "audio/m4a" | "audio/aac" => "m4a",
            "audio/webm" => "webm",
            "audio/ogg" => "ogg",
            "audio/wav" => "wav",
            _ => return err(400, "unsupported audio type"),
        };
        let Ok(bytes) = base64::engine::general_purpose::STANDARD.decode(s("audio_b64")) else {
            return err(400, "audio is not base64");
        };
        if bytes.is_empty() {
            return err(400, "empty audio");
        }
        let name = format!("{stem}.{ext}");
        if let Err(e) = store::write_atomic(&dir.join(&name), &bytes) {
            return err(500, &format!("cannot save the audio: {e}"));
        }
        audio = json!(name);
        duration = json!(b
            .get("duration_sec")
            .and_then(Value::as_u64)
            .unwrap_or(1)
            .clamp(1, 600));
    } else if text.trim().is_empty() {
        return err(400, "empty note");
    }
    let language = match s("language").as_str() {
        l @ ("en" | "id") => json!(l),
        _ => Value::Null,
    };
    let doc = json!({
        "v": 1,
        "note_id": format!("{dev}-{}", &stem["note-".len()..]),
        "device_id": dev,
        "source": "android",
        "kind": kind,
        "recorded_utc": recorded,
        "story_date": day,
        "duration_sec": duration,
        "audio": audio,
        "text": if text.is_empty() { Value::Null } else { json!(text) },
        "language": language,
    });
    if let Err(e) = store::write_json(&meta, &doc) {
        return err(500, &format!("cannot save the note: {e}"));
    }
    touch(sh, dev, |d| {
        d["notes_received"] = json!(d["notes_received"].as_u64().unwrap_or(0) + 1)
    });
    log(
        &sh.home,
        &format!("note {stem} ({kind}) for {day} from {dev}"),
    );
    (200, json!({ "stored": true }))
}

/// "Share into PipeStory": a picture the phone shared (already downscaled, no metadata) is
/// dropped next to the notes as `media/<day>/phone-photos/phone-<recorded>-<hex>.<ext>` + `.json`
/// (JSON last, through a rename); `pipestory notes process` (every run) adds it to the day's own
/// pictures. A picture the pipeline cannot use is dropped there, never retried by the phone.
fn phone_photo(
    sh: &Shared,
    dev: &str,
    b: &Value,
    id: &str,
    hex: &str,
    recorded: &str,
    day: &str,
) -> (u16, Value) {
    let s = |k: &str| b.get(k).and_then(Value::as_str).unwrap_or("");
    let Some(compact) = compact_utc(recorded) else {
        return err(400, "bad recorded_utc");
    };
    let ext = match s("image_mime") {
        "image/jpeg" => "jpg",
        "image/png" => "png",
        "image/gif" => "gif",
        _ => return err(400, "unsupported picture type"),
    };
    let Ok(bytes) = base64::engine::general_purpose::STANDARD.decode(s("image_b64")) else {
        return err(400, "picture is not base64");
    };
    if bytes.is_empty() || bytes.len() > 8 * 1024 * 1024 {
        return err(400, "empty or too big picture");
    }
    let stem = format!("phone-{compact}-{}", &hex[..hex.len().min(16)]);
    let dir = sh.home.join("media").join(day).join("phone-photos");
    let meta = dir.join(format!("{stem}.json"));
    if meta.exists() || dir.join(format!("{stem}.done")).exists() {
        return (200, json!({ "stored": true, "duplicate": true }));
    }
    let name = format!("{stem}.{ext}");
    if let Err(e) = store::write_atomic(&dir.join(&name), &bytes) {
        return err(500, &format!("cannot save the picture: {e}"));
    }
    let doc = json!({
        "v": 1,
        "note_id": id,
        "device_id": dev,
        "kind": "photo",
        "recorded_utc": recorded,
        "story_date": day,
        "image": name,
        "caption": clean_text_keep_lines(s("caption"), 140).replace('\n', " "),
    });
    if let Err(e) = store::write_json(&meta, &doc) {
        return err(500, &format!("cannot save the picture: {e}"));
    }
    touch(sh, dev, |d| {
        d["notes_received"] = json!(d["notes_received"].as_u64().unwrap_or(0) + 1)
    });
    log(&sh.home, &format!("picture {stem} for {day} from {dev}"));
    (200, json!({ "stored": true }))
}

/// Notes keep their line breaks.
fn clean_text_keep_lines(s: &str, max: usize) -> String {
    s.chars()
        .filter(|c| *c == '\n' || !c.is_control())
        .take(max)
        .collect::<String>()
        .trim()
        .to_string()
}

fn episodes(home: &Path) -> (u16, Value) {
    let mut list = store::read_json(&home.join("episodes").join("index.json"))
        .and_then(|v| v.get("episodes").cloned())
        .unwrap_or_else(|| json!([]));
    // 0.9: the phone's Library lists episodes starred on the PC (stars.json: the episode
    // or one of its acts)
    let starred: std::collections::HashSet<String> = store::read_json(&home.join("stars.json"))
        .and_then(|v| v.get("stars").and_then(|s| s.as_array().cloned()))
        .unwrap_or_default()
        .iter()
        .filter_map(|s| s.get("date").and_then(|d| d.as_str()).map(str::to_string))
        .collect();
    if let Some(items) = list.as_array_mut() {
        for e in items.iter_mut() {
            let d = e
                .get("story_date")
                .and_then(|d| d.as_str())
                .unwrap_or("")
                .to_string();
            if let Some(o) = e.as_object_mut() {
                o.insert("starred".into(), Value::Bool(starred.contains(&d)));
            }
        }
    }
    (200, json!({ "episodes": list }))
}

fn episode(home: &Path, date: &str) -> (u16, Value) {
    // 0.17: `date` is an episode id: the day, or the day and `-pN` for a later episode of it
    if !valid_episode_id(date) {
        return err(400, "bad date");
    }
    match store::read_json(&home.join("episodes").join(format!("{date}.json"))) {
        Some(v) => (200, v),
        None => err(404, "no episode for that day"),
    }
}

/// `shot-YYYYMMDDTHHMMSSZ-<8 hex>.jpg` (the same rule as notes.rs, which this module
/// cannot import: the sync service also builds without the desktop app).
fn valid_shot(name: &str) -> bool {
    let Some(rest) = name
        .strip_suffix(".jpg")
        .and_then(|s| s.strip_prefix("shot-"))
    else {
        return false;
    };
    let b = rest.as_bytes();
    b.len() == 25
        && b[8] == b'T'
        && b[15] == b'Z'
        && b[16] == b'-'
        && b[..8].iter().all(u8::is_ascii_digit)
        && b[9..15].iter().all(u8::is_ascii_digit)
        && b[17..]
            .iter()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(c))
}

/// `mine-<12 hex>.(jpg|png|gif)` -> its MIME type.
fn mine_mime(name: &str) -> Option<&'static str> {
    let (stem, ext) = name.split_once('.')?;
    let mime = match ext {
        "jpg" => "image/jpeg",
        "png" => "image/png",
        "gif" => "image/gif",
        _ => return None,
    };
    let hex = stem.strip_prefix("mine-")?;
    (hex.len() == 12
        && hex
            .bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)))
    .then_some(mime)
}

/// Most pictures the phone gets per episode (the owner's own limit too).
const MAX_PHOTOS: usize = 12;

/// 0.16.1: the owner's own pictures of a day (`media/<date>/mine/mine.json`), at most 12.
/// The manifest never holds the original's location data: the pipeline strips it on add.
fn photos(home: &Path, date: &str) -> (u16, Value) {
    if !valid_date(date) {
        return err(400, "bad date");
    }
    let m = store::read_json(&home.join("media").join(date).join("mine").join("mine.json"))
        .unwrap_or(Value::Null);
    let keys = [
        "photo_id",
        "file",
        "source",
        "taken_local",
        "taken_from",
        "beat_id",
        "caption",
        "width",
        "height",
        "animated",
    ];
    let list: Vec<Value> = m
        .get("photos")
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .filter(|p| {
                    p.get("file")
                        .and_then(Value::as_str)
                        .is_some_and(|f| mine_mime(f).is_some())
                })
                .take(MAX_PHOTOS)
                .map(|p| {
                    let mut o = serde_json::Map::new();
                    for k in keys {
                        o.insert(k.into(), p.get(k).cloned().unwrap_or(Value::Null));
                    }
                    Value::Object(o)
                })
                .collect()
        })
        .unwrap_or_default();
    (
        200,
        json!({ "date": date, "max": MAX_PHOTOS, "photos": list }),
    )
}

/// 0.16.1: one picture, `<date>/photo/<shot|mine>/<file>` -> `{mime, data}` (base64).
/// Only the exact file names the PC itself writes are served.
fn photo(home: &Path, date: &str, tail: &str) -> (u16, Value) {
    if !valid_date(date) {
        return err(400, "bad date");
    }
    let Some((kind, file)) = tail.split_once('/') else {
        return err(400, "bad picture");
    };
    let (sub, mime) = match kind {
        "shot" if valid_shot(file) => ("shots", "image/jpeg"),
        "mine" => match mine_mime(file) {
            Some(m) => ("mine", m),
            None => return err(400, "bad picture"),
        },
        _ => return err(400, "bad picture"),
    };
    match fs::read(home.join("media").join(date).join(sub).join(file)) {
        Ok(b) if b.len() <= 12 * 1024 * 1024 => (
            200,
            json!({ "mime": mime, "data": base64::engine::general_purpose::STANDARD.encode(b) }),
        ),
        Ok(_) => err(413, "picture too big"),
        Err(_) => err(404, "no such picture"),
    }
}

/// Longest side of a phone thumbnail, in pixels.
const THUMB_PX: u32 = 480;

/// A picture as a JPEG whose longest side is at most `max_px`. `None` when it cannot be decoded
/// (a GIF, a broken file): the caller then sends the original.
fn shrink(bytes: &[u8], max_px: u32) -> Option<Vec<u8>> {
    let img = image::load_from_memory(bytes).ok()?;
    let small = if img.width().max(img.height()) > max_px {
        img.thumbnail(max_px, max_px)
    } else {
        img
    };
    let mut out = Vec::new();
    let enc = image::codecs::jpeg::JpegEncoder::new_with_quality(&mut out, 78);
    small.to_rgb8().write_with_encoder(enc).ok()?;
    Some(out)
}

/// 0.20: `<date>/thumb/<shot|mine>/<file>` -> `{mime, data}` like [`photo`], shrunk to a JPEG of
/// about 480 px (about 40 KB instead of a few MB). Same strict names as [`photo`].
fn thumb(home: &Path, date: &str, tail: &str) -> (u16, Value) {
    let (code, full) = photo(home, date, tail);
    if code != 200 {
        return (code, full);
    }
    let Some(bytes) = full["data"]
        .as_str()
        .and_then(|d| base64::engine::general_purpose::STANDARD.decode(d).ok())
    else {
        return (code, full);
    };
    match shrink(&bytes, THUMB_PX) {
        Some(small) => (
            200,
            json!({ "mime": "image/jpeg", "thumb": true, "data": base64::engine::general_purpose::STANDARD.encode(small) }),
        ),
        None => (code, full),
    }
}

/// `note-YYYYMMDDTHHMMSSZ-<8..32 hex>` (same rule as notes.rs).
fn valid_note_stem(s: &str) -> bool {
    let Some(rest) = s.strip_prefix("note-") else {
        return false;
    };
    let b = rest.as_bytes();
    (25..=49).contains(&b.len())
        && b[8] == b'T'
        && b[15] == b'Z'
        && b[16] == b'-'
        && b[..8].iter().all(u8::is_ascii_digit)
        && b[9..15].iter().all(u8::is_ascii_digit)
        && b[17..]
            .iter()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(c))
}

fn note_audio_mime(ext: &str) -> Option<&'static str> {
    match ext {
        "webm" => Some("audio/webm"),
        "ogg" | "opus" => Some("audio/ogg"),
        "m4a" => Some("audio/mp4"),
        "wav" => Some("audio/wav"),
        _ => None,
    }
}

/// The valid notes of one day: `(stem, note json, transcript, insights)`.
fn read_day_notes(home: &Path, date: &str) -> Vec<(String, Value, Value, Value)> {
    let dir = home.join("media").join(date);
    let mut names: Vec<String> = fs::read_dir(&dir)
        .map(|r| {
            r.flatten()
                .filter_map(|e| e.file_name().into_string().ok())
                .filter_map(|n| n.strip_suffix(".json").map(str::to_string))
                .filter(|stem| valid_note_stem(stem))
                .collect()
        })
        .unwrap_or_default();
    names.sort();
    let mut out = Vec::new();
    for stem in names {
        let Some(n) = store::read_json(&dir.join(format!("{stem}.json"))) else {
            continue;
        };
        let ok = n.get("note_id").and_then(Value::as_str).is_some()
            && matches!(
                n.get("kind").and_then(Value::as_str),
                Some("voice" | "text")
            )
            && n.get("story_date").and_then(Value::as_str) == Some(date);
        if !ok {
            continue;
        }
        let tr =
            store::read_json(&dir.join(format!("{stem}.transcript.json"))).unwrap_or(Value::Null);
        let ins =
            store::read_json(&dir.join(format!("{stem}.insights.json"))).unwrap_or(Value::Null);
        out.push((stem, n, tr, ins));
    }
    out.sort_by(|a, b| {
        let k = |v: &Value| v["recorded_utc"].as_str().unwrap_or("").to_string();
        (k(&a.1), &a.0).cmp(&(k(&b.1), &b.0))
    });
    out
}

/// 0.21.1: the notes of a day for the phone: scrubbed text, mood, promises; no raw words
/// here (those come per note from `note_part`). Mirrors `pipestory notes list`.
fn day_notes(home: &Path, date: &str) -> (u16, Value) {
    if !valid_date(date) {
        return err(400, "bad date");
    }
    let dir = home.join("media").join(date);
    let list: Vec<Value> = read_day_notes(home, date)
        .into_iter()
        .map(|(stem, n, tr, ins)| {
            let voice = n["kind"] == "voice";
            let audio = n
                .get("audio")
                .and_then(Value::as_str)
                .filter(|a| a.starts_with(&stem) && dir.join(a).exists())
                .map(str::to_string);
            let wav = dir.join(format!("{stem}.16k.wav")).exists();
            let state = if ins.is_object() {
                "ready"
            } else if voice && audio.is_none() && tr.is_null() {
                "audio_deleted"
            } else if voice && audio.is_some() && !wav && tr.is_null() {
                "needs_conversion"
            } else {
                "processing"
            };
            let g = |k: &str| ins.get(k).cloned().unwrap_or(Value::Null);
            let arr = |k: &str| match ins.get(k) {
                Some(v) if v.is_array() => v.clone(),
                _ => json!([]),
            };
            json!({
                "note_id": n["note_id"], "stem": stem, "kind": n["kind"],
                "source": n.get("source").cloned().unwrap_or(Value::Null),
                "story_date": date, "recorded_utc": n.get("recorded_utc").cloned().unwrap_or(Value::Null),
                "duration_sec": n.get("duration_sec").cloned().unwrap_or(Value::Null),
                "audio": audio, "text": g("text_scrubbed"), "mood": g("mood"),
                "promises": arr("promises"), "corrections": arr("corrections"),
                "language": g("language"), "state": state,
                "timed": tr.get("words").and_then(Value::as_array).is_some_and(|w| !w.is_empty()),
            })
        })
        .collect();
    (200, json!({ "date": date, "notes": list }))
}

/// 0.21.1: `<stem>/words` -> the timed words of a voice note; `<stem>/audio` -> `{mime, data}`.
/// Words are the raw transcript (this PC's, sent only to a paired phone, like the audio).
fn note_part(home: &Path, date: &str, tail: &str) -> (u16, Value) {
    if !valid_date(date) {
        return err(400, "bad date");
    }
    let Some((stem, what)) = tail.split_once('/') else {
        return err(400, "bad note");
    };
    if !valid_note_stem(stem) || !matches!(what, "words" | "audio") {
        return err(400, "bad note");
    }
    let dir = home.join("media").join(date);
    let Some((_, n, tr, _)) = read_day_notes(home, date).into_iter().find(|x| x.0 == stem) else {
        return err(404, "no such note");
    };
    if what == "words" {
        let words = tr.get("words").cloned().unwrap_or_else(|| json!([]));
        return (
            200,
            json!({ "note_id": n["note_id"], "words": words, "language": tr.get("language").cloned().unwrap_or(Value::Null) }),
        );
    }
    let Some(file) = n.get("audio").and_then(Value::as_str) else {
        return err(404, "no audio");
    };
    let mime = match file.strip_prefix(stem).and_then(|e| e.strip_prefix('.')) {
        Some(ext) => match note_audio_mime(ext) {
            Some(m) => m,
            None => return err(400, "bad note"),
        },
        None => return err(400, "bad note"),
    };
    match fs::read(dir.join(file)) {
        Ok(b) if b.len() <= 16 * 1024 * 1024 => (
            200,
            json!({ "mime": mime, "data": base64::engine::general_purpose::STANDARD.encode(b) }),
        ),
        Ok(_) => err(413, "audio too big"),
        Err(_) => err(404, "no audio"),
    }
}

/// M7: the mode pages the PC has built for a day (read-only on the phone).
fn modes(home: &Path, date: &str) -> (u16, Value) {
    if !valid_date(date) {
        return err(400, "bad date");
    }
    let mut out = serde_json::Map::new();
    for m in ["data", "portfolio", "learner", "balance"] {
        let p = home
            .join("episodes")
            .join("modes")
            .join(format!("{date}.{m}.json"));
        if let Some(v) = store::read_json(&p) {
            out.insert(m.to_string(), v);
        }
    }
    (200, json!({ "date": date, "modes": out }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn thumbnails_are_small_jpegs() {
        let home = std::env::temp_dir().join(format!("pipestory-th-{}", std::process::id()));
        let d = home.join("media").join("2026-11-28").join("mine");
        std::fs::create_dir_all(&d).unwrap();
        let big = image::RgbImage::from_fn(1600, 1200, |x, y| {
            image::Rgb([(x % 251) as u8, (y % 241) as u8, ((x + y) % 239) as u8])
        });
        big.save(d.join("mine-0123456789ab.png")).unwrap();
        std::fs::write(d.join("mine-00000000000a.png"), b"not a picture").unwrap();
        let (c, v) = thumb(&home, "2026-11-28", "mine/mine-0123456789ab.png");
        assert_eq!(
            (c, v["mime"].as_str(), v["thumb"].as_bool()),
            (200, Some("image/jpeg"), Some(true))
        );
        let bytes = base64::engine::general_purpose::STANDARD
            .decode(v["data"].as_str().unwrap())
            .unwrap();
        let img = image::load_from_memory(&bytes).unwrap();
        assert_eq!((img.width(), img.height()), (480, 360));
        assert!(bytes.len() < 200_000);
        // a file that cannot be decoded is served as it is; a bad name is refused like `photo`
        let (c, v) = thumb(&home, "2026-11-28", "mine/mine-00000000000a.png");
        assert_eq!((c, v["thumb"].is_null()), (200, true));
        assert_eq!(thumb(&home, "2026-11-28", "mine/../x").0, 400);
        assert_eq!(
            thumb(&home, "2026-11-28", "mine/mine-ffffffffffff.png").0,
            404
        );
    }

    #[test]
    fn photo_serving_is_strict() {
        let home = std::env::temp_dir().join(format!("pipestory-ph-{}", std::process::id()));
        let d = home.join("media").join("2026-11-28");
        std::fs::create_dir_all(d.join("mine")).unwrap();
        std::fs::create_dir_all(d.join("shots")).unwrap();
        std::fs::write(d.join("mine").join("mine-0123456789ab.png"), b"png").unwrap();
        std::fs::write(
            d.join("shots").join("shot-20261127T020000Z-00000abc.jpg"),
            b"jpg",
        )
        .unwrap();
        std::fs::write(
            d.join("mine").join("mine.json"),
            r#"{"photos":[{"photo_id":"mine-0123456789ab","file":"mine-0123456789ab.png","caption":"x","gps":"1,2"},{"file":"../../etc/passwd"}]}"#,
        )
        .unwrap();
        let (c, v) = photo(&home, "2026-11-28", "mine/mine-0123456789ab.png");
        assert_eq!((c, v["mime"].as_str()), (200, Some("image/png")));
        assert_eq!(
            photo(
                &home,
                "2026-11-28",
                "shot/shot-20261127T020000Z-00000abc.jpg"
            )
            .0,
            200
        );
        assert_eq!(photo(&home, "2026-11-28", "mine/../mine.json").0, 400);
        assert_eq!(
            photo(&home, "2026-11-28", "shot/../mine/mine-0123456789ab.png").0,
            400
        );
        assert_eq!(photo(&home, "../x", "mine/mine-0123456789ab.png").0, 400);
        assert_eq!(
            photo(&home, "2026-11-28", "mine/mine-ffffffffffff.png").0,
            404
        );
        let (c, v) = photos(&home, "2026-11-28");
        assert_eq!(c, 200);
        let l = v["photos"].as_array().unwrap();
        assert_eq!(l.len(), 1);
        assert!(l[0].get("gps").is_none());
    }

    #[test]
    fn notes_for_the_phone() {
        let home = std::env::temp_dir().join(format!("pipestory-nt-{}", std::process::id()));
        let d = home.join("media").join("2026-11-28");
        std::fs::create_dir_all(&d).unwrap();
        let stem = "note-20261128T013045Z-a1b2c3d4";
        std::fs::write(d.join(format!("{stem}.m4a")), b"aud").unwrap();
        std::fs::write(
            d.join(format!("{stem}.json")),
            format!(r#"{{"note_id":"android-1-x","kind":"voice","source":"android","story_date":"2026-11-28","recorded_utc":"2026-11-28T01:30:45Z","duration_sec":4,"audio":"{stem}.m4a"}}"#),
        ).unwrap();
        std::fs::write(
            d.join(format!("{stem}.transcript.json")),
            r#"{"text":"hi there","language":"en","words":[{"w":"hi","start":0.0,"end":0.4}]}"#,
        )
        .unwrap();
        std::fs::write(
            d.join(format!("{stem}.insights.json")),
            r#"{"text_scrubbed":"hi there","mood":"neutral","promises":[],"corrections":[],"language":"en"}"#,
        ).unwrap();
        // a note of another day in this folder, and a path trick, are not served
        std::fs::write(
            d.join("note-20261127T013045Z-a1b2c3d4.json"),
            r#"{"note_id":"x","kind":"text","story_date":"2026-11-27"}"#,
        )
        .unwrap();
        let (c, v) = day_notes(&home, "2026-11-28");
        assert_eq!(c, 200);
        let l = v["notes"].as_array().unwrap();
        assert_eq!(l.len(), 1);
        assert_eq!(
            (
                l[0]["state"].as_str(),
                l[0]["timed"].as_bool(),
                l[0]["text"].as_str()
            ),
            (Some("ready"), Some(true), Some("hi there"))
        );
        assert_eq!(l[0]["audio"], format!("{stem}.m4a"));
        let (c, v) = note_part(&home, "2026-11-28", &format!("{stem}/words"));
        assert_eq!((c, v["words"].as_array().map(Vec::len)), (200, Some(1)));
        let (c, v) = note_part(&home, "2026-11-28", &format!("{stem}/audio"));
        assert_eq!((c, v["mime"].as_str()), (200, Some("audio/mp4")));
        assert_eq!(note_part(&home, "2026-11-28", "../x/audio").0, 400);
        assert_eq!(
            note_part(&home, "2026-11-28", &format!("{stem}/16k.wav")).0,
            400
        );
        assert_eq!(
            note_part(&home, "2026-11-28", "note-20261128T013045Z-ffffffff/audio").0,
            404
        );
        assert_eq!(day_notes(&home, "../x").0, 400);
    }

    #[test]
    fn episodes_carry_stars() {
        let home = std::env::temp_dir().join(format!("pipestory-stars-{}", std::process::id()));
        std::fs::create_dir_all(home.join("episodes")).unwrap();
        std::fs::write(
            home.join("episodes").join("index.json"),
            r#"{"episodes":[{"story_date":"2026-11-28"},{"story_date":"2026-11-27"}]}"#,
        )
        .unwrap();
        std::fs::write(
            home.join("stars.json"),
            r#"{"stars":[{"date":"2026-11-27","beat_id":"b1"}]}"#,
        )
        .unwrap();
        let (code, v) = episodes(&home);
        let e = v["episodes"].as_array().unwrap();
        assert_eq!(code, 200);
        assert_eq!(e[0]["starred"], Value::Bool(false));
        assert_eq!(e[1]["starred"], Value::Bool(true));
        let _ = std::fs::remove_dir_all(&home);
    }

    #[test]
    fn music_phone_flag() {
        let home = std::env::temp_dir().join(format!("pipestory-musicflag-{}", std::process::id()));
        std::fs::create_dir_all(&home).unwrap();
        assert!(!music_phone_on(&home), "no settings file: off");
        let toml = home.join("pipestory.toml");
        std::fs::write(&toml, "[screenshots]\nphone = true\n[music]\npc = true\n").unwrap();
        assert!(
            !music_phone_on(&home),
            "off by default, other sections ignored"
        );
        std::fs::write(
            &toml,
            "\u{feff}[music] # soundtrack\nphone = true # yes\n[llm]\nphone = false\n",
        )
        .unwrap();
        assert!(music_phone_on(&home));
        // U6: the phone's default note day follows the PC's day start
        assert_eq!(day_start(&home), "04:00", "not set: the default");
        std::fs::write(
            &toml,
            "day_start = \"5:30\" # late\n[music]\nday_start = \"09:00\"\n",
        )
        .unwrap();
        assert_eq!(day_start(&home), "05:30");
        std::fs::write(&toml, "day_start = \"25:00\"\n").unwrap();
        assert_eq!(day_start(&home), "04:00", "a bad value: the default");
        let _ = std::fs::remove_dir_all(&home);
    }

    #[test]
    fn validators() {
        assert!(valid_device_id("android-0123456789abcdef"));
        assert!(
            !valid_device_id("android-0123456789ABCDEF")
                && !valid_device_id("android-../../etc/x")
                && !valid_device_id("win-0123456789abcdef")
        );
        assert!(
            valid_package("com.instagram.android") && valid_package("com.ss.android.ugc.trill")
        );
        assert!(
            !valid_package("instagram")
                && !valid_package("../x.y")
                && !valid_package("com..x")
                && !valid_package("1com.x")
        );
        assert!(valid_date("2026-11-27") && !valid_date("2026-11-27/../../x"));
        // real dates only (B5): the shape alone is not enough
        assert!(
            !valid_date("2026-13-45") && !valid_date("2026-02-30") && !valid_date("2026-00-10")
        );
        assert!(
            !valid_date("2026-11-00") && !valid_date("2026-04-31") && !valid_date("2025-02-29")
        );
        assert!(valid_date("2028-02-29") && valid_date("2026-12-31") && valid_date("2026-01-01"));
        assert!(valid_id("0f3a-11", 64) && !valid_id("../x", 64) && !valid_id("", 64));
        assert_eq!(
            compact_utc("2026-11-28T01:30:45Z").as_deref(),
            Some("20261128T013045Z")
        );
        assert!(compact_utc("2026-11-28 01:30:45").is_none() && compact_utc("../../x").is_none());
        assert_eq!(clean_text("Insta\u{0}gram\n\n  x", 100), "Insta gram x");
    }
}
