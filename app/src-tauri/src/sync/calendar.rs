//! Google Calendar, read-only (docs/CALENDAR.md). Fetches the chosen calendars into
//! `<data folder>/calendar/events.json`; the pipeline reads that file (it alone writes
//! DuckDB). Off unless `[calendar] on = true`. The sign-in is the relay's
//! (`relay/google.rs`) with one more scope. Attendee emails and names are never asked
//! for: Google is told to send only `self`, `responseStatus` and `resource`.

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

use chrono::{DateTime, SecondsFormat, TimeZone, Utc};
use serde_json::{json, Map, Value};

use super::relay::google::{self, url_encode};
use super::store::{now_ms, read_json, write_json};

pub const SCOPE_CALENDAR: &str = "https://www.googleapis.com/auth/calendar.readonly";
pub const API: &str = "https://www.googleapis.com/calendar/v3";

const DAY_MS: u64 = 24 * 3600 * 1000;
/// First sync: this far back (bronze keeps 30 days) and this far ahead.
const BACK_DAYS: u64 = 35;
const AHEAD_DAYS: u64 = 14;

/// One sync at a time (the app syncs from several threads).
static LOCK: Mutex<()> = Mutex::new(());

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Settings {
    pub on: bool,
    /// calendar ids; empty = the primary calendar only
    pub calendars: Vec<String>,
    pub location: bool,
}

/// `[calendar]` of pipestory.toml (read only: the pipeline writes the file).
pub fn settings(home: &Path) -> Settings {
    let text = std::fs::read_to_string(home.join("pipestory.toml")).unwrap_or_default();
    let mut out = Settings::default();
    let mut in_section = false;
    for line in text.lines() {
        let l = line.trim().trim_start_matches('\u{feff}');
        if l.starts_with('[') {
            in_section = l.split('#').next().unwrap_or("").trim() == "[calendar]";
        } else if in_section {
            let Some((k, v)) = l.split_once('=') else {
                continue;
            };
            let flag = v.split('#').next().unwrap_or("").trim() == "true";
            match k.trim() {
                "on" => out.on = flag,
                "location" => out.location = flag,
                // the pipeline writes a one-line list of JSON strings
                "calendars" => out.calendars = serde_json::from_str(v.trim()).unwrap_or_default(),
                _ => {}
            }
        }
    }
    out
}

pub fn path(home: &Path) -> PathBuf {
    home.join("calendar").join("events.json")
}

fn cache(home: &Path) -> Value {
    read_json(&path(home))
        .filter(Value::is_object)
        .unwrap_or_else(|| json!({ "v": 1 }))
}

/// What Settings shows.
pub fn status(home: &Path) -> Value {
    let c = cache(home);
    json!({
        "connected": google::has_scope(home, SCOPE_CALENDAR),
        "email": google::account(home).map(|a| a["email"].clone()),
        "calendar_list": c["calendar_list"].as_array().cloned().unwrap_or_default(),
        "last_sync_ms": c["last_sync_ms"],
        "error": c["error"],
    })
}

/// Forget what was fetched.
pub fn forget(home: &Path) {
    let _g = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let _ = std::fs::remove_file(path(home));
}

/// Calendar's Disconnect: the fetched events go, and the scope is no longer used. When
/// Sync & backup shares the sign-in, Google cannot take back one scope, so the sign-in
/// stays; otherwise it is revoked.
pub fn disconnect(home: &Path, ep: &google::Endpoints) {
    forget(home);
    if google::has_scope(home, google::SCOPE_DRIVE_APPDATA) {
        google::drop_scope(home, SCOPE_CALENDAR);
    } else {
        google::disconnect(home, ep);
    }
}

enum Fail {
    /// the sync token is too old (410): start over
    Gone,
    Other(String),
}

struct Api<'a> {
    base: &'a str,
    tokens: &'a google::Tokens,
    agent: ureq::Agent,
}

impl Api<'_> {
    fn get(&self, path: &str, query: &[(&str, &str)]) -> Result<Value, Fail> {
        let q: Vec<String> = query
            .iter()
            .map(|(k, v)| format!("{k}={}", url_encode(v)))
            .collect();
        let token = self.tokens.access_token().map_err(|e| Fail::Other(e.msg))?;
        let resp = self
            .agent
            .get(&format!("{}{path}?{}", self.base, q.join("&")))
            .set("Authorization", &format!("Bearer {token}"))
            .call()
            .map_err(|e| match e {
                ureq::Error::Status(410, _) => Fail::Gone,
                ureq::Error::Status(403, _) => Fail::Other(
                    "Google refused: is the Calendar API enabled for your Google project?".into(),
                ),
                e => Fail::Other(google::http_error(e).msg),
            })?;
        resp.into_string()
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .ok_or_else(|| Fail::Other("Google gave an unreadable answer".into()))
    }

    /// Every page -> (items, the next sync token).
    fn pages(&self, path: &str, query: &[(&str, &str)]) -> Result<(Vec<Value>, Value), Fail> {
        let mut items = Vec::new();
        let mut page = String::new();
        for _ in 0..40 {
            let mut q = query.to_vec();
            if !page.is_empty() {
                q.push(("pageToken", &page));
            }
            let v = self.get(path, &q)?;
            items.extend(v["items"].as_array().cloned().unwrap_or_default());
            match v["nextPageToken"].as_str() {
                Some(p) => page = p.to_string(),
                None => return Ok((items, v["nextSyncToken"].clone())),
            }
        }
        Err(Fail::Other("The calendar has too many events".into()))
    }
}

fn rfc3339(ms: u64) -> String {
    Utc.timestamp_millis_opt(ms as i64)
        .single()
        .unwrap_or_default()
        .to_rfc3339_opts(SecondsFormat::Secs, true)
}

/// One Google event -> what is kept, or None: cancelled, declined, birthdays and
/// working places are dropped. A private event keeps its time only.
fn keep(e: &Value, location: bool) -> Option<Value> {
    if e["status"] == json!("cancelled")
        || matches!(
            e["eventType"].as_str(),
            Some("birthday" | "workingLocation")
        )
    {
        return None;
    }
    let attendees = e["attendees"].as_array().cloned().unwrap_or_default();
    if attendees
        .iter()
        .any(|a| a["self"] == json!(true) && a["responseStatus"] == json!("declined"))
    {
        return None;
    }
    let ms = |v: &Value| {
        DateTime::parse_from_rfc3339(v["dateTime"].as_str()?)
            .ok()
            .map(|t| t.timestamp_millis())
    };
    let private = matches!(e["visibility"].as_str(), Some("private" | "confidential"));
    let text = |k: &str| {
        if private {
            ""
        } else {
            e[k].as_str().unwrap_or("")
        }
    };
    let mut out = json!({
        "title": text("summary"),
        "attendees": attendees.iter().filter(|a| a["resource"] != json!(true)).count(),
        "type": e["eventType"].as_str().unwrap_or("default"),
    });
    if location && !text("location").is_empty() {
        out["location"] = json!(text("location"));
    }
    if let (Some(s), Some(end)) = (ms(&e["start"]), ms(&e["end"])) {
        out["start_ms"] = json!(s);
        out["end_ms"] = json!(end);
    } else {
        // all day: dates, the end one is the day after
        out["all_day"] = json!(true);
        out["start_date"] = json!(e["start"]["date"].as_str()?);
        out["end_date"] = json!(e["end"]["date"].as_str()?);
    }
    Some(out)
}

fn ended_before(e: &Value, ms: u64) -> bool {
    match e["end_ms"].as_u64() {
        Some(end) => end < ms,
        None => e["end_date"].as_str().unwrap_or("") < &rfc3339(ms)[..10],
    }
}

/// One calendar: the changes since last time, or everything again (first time, an old
/// window, location switched, or Google forgot the token).
fn sync_one(api: &Api, id: &str, old: &Value, location: bool, now: u64) -> Result<Value, String> {
    let fields = format!(
        "nextPageToken,nextSyncToken,items(id,status,summary,{}start,end,visibility,eventType,attendees(self,responseStatus,resource))",
        if location { "location," } else { "" }
    );
    let path = format!("/calendars/{}/events", url_encode(id));
    let base = [
        ("singleEvents", "true"),
        ("maxResults", "2500"),
        ("fields", fields.as_str()),
    ];
    let fresh_enough = old["window_end_ms"].as_u64().unwrap_or(0) > now + 2 * DAY_MS
        && old["location"] == json!(location);
    let mut incremental = None;
    if let Some(t) = old["sync_token"].as_str().filter(|_| fresh_enough) {
        let mut q = base.to_vec();
        q.push(("syncToken", t));
        match api.pages(&path, &q) {
            Ok(x) => incremental = Some(x),
            Err(Fail::Gone) => {}
            Err(Fail::Other(m)) => return Err(m),
        }
    }
    let (mut events, window_end) = match incremental {
        Some(_) => (
            old["events"].as_object().cloned().unwrap_or_default(),
            old["window_end_ms"].clone(),
        ),
        None => (Map::new(), json!(now + AHEAD_DAYS * DAY_MS)),
    };
    let (items, token) = match incremental {
        Some(x) => x,
        None => {
            let (from, to) = (
                rfc3339(now - BACK_DAYS * DAY_MS),
                rfc3339(now + AHEAD_DAYS * DAY_MS),
            );
            let mut q = base.to_vec();
            q.push(("timeMin", &from));
            q.push(("timeMax", &to));
            api.pages(&path, &q).map_err(|e| match e {
                Fail::Gone => "Google Calendar asked to start over twice".to_string(),
                Fail::Other(m) => m,
            })?
        }
    };
    for e in &items {
        let Some(eid) = e["id"].as_str() else {
            continue;
        };
        match keep(e, location) {
            Some(k) => events.insert(eid.to_string(), k),
            None => events.remove(eid),
        };
    }
    events.retain(|_, e| !ended_before(e, now - (BACK_DAYS + 1) * DAY_MS));
    Ok(
        json!({"sync_token": token, "window_end_ms": window_end, "location": location, "events": events}),
    )
}

fn fetch(api: &Api, s: &Settings, old: &Value, now: u64) -> Result<Value, String> {
    let (list, _) = api
        .pages(
            "/users/me/calendarList",
            &[(
                "fields",
                "nextPageToken,items(id,summary,summaryOverride,primary)",
            )],
        )
        .map_err(|e| match e {
            Fail::Gone => "Google Calendar answered 410".to_string(),
            Fail::Other(m) => m,
        })?;
    let list: Vec<Value> = list
        .iter()
        .filter_map(|c| {
            Some(json!({
                "id": c["id"].as_str()?,
                "name": c["summaryOverride"].as_str().or(c["summary"].as_str()).unwrap_or(""),
                "primary": c["primary"] == json!(true),
            }))
        })
        .collect();
    let mut calendars = Map::new();
    for c in &list {
        let id = c["id"].as_str().unwrap_or("");
        let chosen = if s.calendars.is_empty() {
            c["primary"] == json!(true)
        } else {
            s.calendars.iter().any(|x| x == id)
        };
        if chosen {
            let v = sync_one(api, id, &old["calendars"][id], s.location, now)?;
            calendars.insert(id.to_string(), v);
        }
    }
    Ok(json!({
        "v": 1,
        "calendar_list": list,
        "calendars": calendars,
        "from_ms": now - BACK_DAYS * DAY_MS,
        "last_sync_ms": now,
        "error": null,
    }))
}

/// Fetch now when Calendar is on and the sign-in has its scope. A failure keeps the
/// events fetched before and is remembered for Settings.
pub fn sync(
    home: &Path,
    client: Option<google::Client>,
    ep: google::Endpoints,
    base: &str,
) -> Result<(), String> {
    let s = settings(home);
    if !s.on || !google::has_scope(home, SCOPE_CALENDAR) {
        return Ok(());
    }
    let _g = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let mut old = cache(home);
    let r = client
        .ok_or_else(|| "Google sign-in isn't set up in this build".to_string())
        .and_then(|client| {
            let api = Api {
                base,
                tokens: &google::Tokens::new(home, client, ep),
                agent: ureq::AgentBuilder::new()
                    .timeout_connect(Duration::from_secs(10))
                    .timeout(Duration::from_secs(30))
                    .build(),
            };
            fetch(&api, &s, &old, now_ms())
        });
    let (doc, out) = match r {
        Ok(doc) => (doc, Ok(())),
        Err(m) => {
            old["error"] = json!(m);
            (old, Err(m))
        }
    };
    write_json(&path(home), &doc).map_err(|e| format!("cannot save the calendar: {e}"))?;
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::Arc;

    /// A fake Google on 127.0.0.1: a token endpoint and two calendars.
    fn fake(seen: Arc<Mutex<Vec<String>>>) -> String {
        let srv = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", srv.local_addr().unwrap());
        std::thread::spawn(move || {
            for mut s in srv.incoming().flatten() {
                let mut buf = vec![0u8; 16384];
                let n = s.read(&mut buf).unwrap_or(0);
                let req = String::from_utf8_lossy(&buf[..n]).to_string();
                let target = req.split(' ').nth(1).unwrap_or("").to_string();
                seen.lock().unwrap().push(target.clone());
                let at = |h: u32| json!({"dateTime": rfc3339(now_ms() / DAY_MS * DAY_MS + u64::from(h) * 3_600_000)});
                let body = if target.starts_with("/token") {
                    json!({"access_token": "at", "expires_in": 3600})
                } else if target.starts_with("/users/me/calendarList") {
                    json!({"items": [{"id": "me@x.test", "summary": "Me", "primary": true}, {"id": "team", "summary": "Team"}]})
                } else if target.contains("syncToken=stale") {
                    let _ = write!(
                        s,
                        "HTTP/1.1 410 Gone\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    );
                    continue;
                } else if target.contains("syncToken=t1") {
                    json!({"items": [{"id": "a", "status": "cancelled"}], "nextSyncToken": "t2"})
                } else if !target.contains("pageToken") {
                    json!({"nextPageToken": "p2", "items": [
                        {"id": "a", "summary": "Sync", "location": "Room 1", "start": at(14), "end": at(15),
                         "attendees": [{"self": true, "responseStatus": "accepted"}, {}, {"resource": true}]},
                        {"id": "no", "summary": "Declined", "start": at(1), "end": at(2),
                         "attendees": [{"self": true, "responseStatus": "declined"}]},
                        {"id": "secret", "summary": "Doctor", "visibility": "private", "start": at(3), "end": at(4)},
                    ]})
                } else {
                    json!({"nextSyncToken": "t1", "items": [
                        {"id": "day", "summary": "Offsite", "start": {"date": "2999-01-01"}, "end": {"date": "2999-01-02"}},
                        {"id": "bd", "eventType": "birthday", "start": {"date": "2999-01-01"}, "end": {"date": "2999-01-02"}},
                    ]})
                };
                let body = body.to_string();
                let _ = write!(s, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
            }
        });
        base
    }

    #[test]
    fn full_then_incremental_then_410() {
        let h = std::env::temp_dir().join(format!("ps-calendar-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&h);
        std::fs::create_dir_all(&h).unwrap();
        let seen = Arc::new(Mutex::new(Vec::new()));
        let base = fake(seen.clone());
        let ep = google::Endpoints {
            auth: format!("{base}/auth"),
            token: format!("{base}/token"),
            revoke: format!("{base}/revoke"),
        };
        let client = google::Client {
            id: "c".into(),
            secret: String::new(),
            source: "own",
        };
        let run = || sync(&h, Some(client.clone()), ep.clone(), &base);
        google::tests_store_account(&h, "rt", &[SCOPE_CALENDAR]);
        run().unwrap();
        assert!(seen.lock().unwrap().is_empty(), "off: nothing is asked");
        std::fs::write(h.join("pipestory.toml"), "[calendar]\non = true\n").unwrap();

        run().unwrap();
        let c = cache(&h);
        let ev = &c["calendars"]["me@x.test"]["events"];
        assert_eq!(ev["a"]["attendees"], 2);
        assert!(
            ev["a"].get("location").is_none(),
            "location is off by default"
        );
        assert!(ev.get("no").is_none() && ev.get("bd").is_none());
        assert_eq!(ev["secret"]["title"], "");
        assert_eq!(ev["day"]["all_day"], true);
        assert!(c["calendars"].get("team").is_none(), "primary only");
        assert_eq!(c["calendar_list"].as_array().unwrap().len(), 2);
        assert!(!seen
            .lock()
            .unwrap()
            .iter()
            .any(|r| r.contains("email") || r.contains("location")));

        run().unwrap();
        let ev = cache(&h)["calendars"]["me@x.test"]["events"].clone();
        assert!(ev.get("a").is_none() && ev.get("day").is_some());

        let mut c = cache(&h);
        c["calendars"]["me@x.test"]["sync_token"] = json!("stale");
        write_json(&path(&h), &c).unwrap();
        run().unwrap();
        assert!(cache(&h)["calendars"]["me@x.test"]["events"]["a"].is_object());

        disconnect(&h, &ep);
        assert!(!path(&h).exists() && google::account(&h).is_none());
        let _ = std::fs::remove_dir_all(&h);
    }

    #[test]
    fn reads_the_settings_the_pipeline_writes() {
        let h = std::env::temp_dir().join(format!("ps-calendar-toml-{}", std::process::id()));
        std::fs::create_dir_all(&h).unwrap();
        std::fs::write(
            h.join("pipestory.toml"),
            "[health]\non = true\n\n[calendar]\non = true\ncalendars = [\"a@x\", \"b\"]\nlocation = false\n",
        )
        .unwrap();
        let s = settings(&h);
        assert!(s.on && !s.location);
        assert_eq!(s.calendars, ["a@x", "b"]);
        let _ = std::fs::remove_dir_all(&h);
    }
}
