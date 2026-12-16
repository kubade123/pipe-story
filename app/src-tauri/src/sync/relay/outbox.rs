//! Device outboxes (docs/RELAY.md §4): each blob is `{v, device_id, created_ms, calls, edits}`.
//! `calls` go through the LAN API's own code (`api::relay_call`), so the inbox and media
//! files are exactly what LAN sync writes; `edits` are gathered for `edits::apply`.

use serde_json::Value;

use super::super::store::{self, load_devices};
use super::super::{api, Shared};
use super::backend::{Backend, BackendError, Entry, ErrorKind};
use super::crypto::{Key, Keyring};
use super::edits::{self, Event};
use super::State;

/// Upload calls a blob may carry (what a phone POSTs today); anything else is refused.
pub const CALLS: [&str; 5] = [
    "/v1/usage",
    "/v1/media",
    "/v1/notes",
    "/v1/health",
    "/v1/icons",
];
/// The last applied batch ids kept per PC (all devices together).
const MAX_BATCHES: usize = 2000;

#[derive(Debug, Default)]
pub struct Report {
    pub blobs: usize,
    pub calls: usize,
    pub refused_calls: usize,
    pub duplicates: usize,
    pub bad_blobs: usize,
    pub bad_events: usize,
    /// blobs read and applied, to delete once the edits are applied too
    pub done: Vec<String>,
}

/// After a key rotation, outbox blobs a remaining device sealed with the old key are still
/// read for at most this long, and only those uploaded before the device fetched the new key.
pub const OLD_KEY_GRACE_MS: u64 = 30 * 24 * 3600 * 1000;

/// One outbox folder the PC reads: its device, the key its blobs are sealed with, and the
/// newest upload time accepted under that key (`u64::MAX` for the current key).
struct Dir<'a> {
    dir: String,
    device: String,
    key: &'a Key,
    until_ms: u64,
}

/// `outbox/<dev dir>/<name>` of the known devices, under the current key and (for a while
/// after a rotation) under retired keys.
fn device_dirs<'a>(home: &std::path::Path, ring: &'a Keyring) -> Vec<Dir<'a>> {
    let now = store::now_ms();
    let mut out = Vec::new();
    for d in load_devices(home) {
        let Some(id) = d.get("device_id").and_then(Value::as_str) else {
            continue;
        };
        out.push(Dir {
            dir: ring.current.device_dir(id),
            device: id.to_string(),
            key: &ring.current,
            until_ms: u64::MAX,
        });
        // the device has the new key since then: later old-key blobs are not its own
        let got_new = (d["relay_key_id"].as_str() == Some(ring.id_hex().as_str()))
            .then(|| d["relay_key_ms"].as_u64().unwrap_or(0));
        for old in &ring.old {
            if now > old.retired_ms + OLD_KEY_GRACE_MS {
                continue;
            }
            out.push(Dir {
                dir: old.key.device_dir(id),
                device: id.to_string(),
                key: &old.key,
                until_ms: got_new.unwrap_or(old.retired_ms + OLD_KEY_GRACE_MS),
            });
        }
    }
    out
}

fn revoked_path(home: &std::path::Path) -> std::path::PathBuf {
    super::dir(home).join("revoked.json")
}

/// Devices removed for good (their outbox blobs are deleted unread). The last 100.
pub fn revoked(home: &std::path::Path) -> Vec<String> {
    store::read_json(&revoked_path(home))
        .and_then(|v| v.as_array().cloned())
        .unwrap_or_default()
        .iter()
        .filter_map(|v| v.as_str().map(str::to_string))
        .collect()
}

pub fn remember_revoked(home: &std::path::Path, device_id: &str) {
    let mut r = revoked(home);
    r.retain(|d| d != device_id);
    r.push(device_id.to_string());
    let n = r.len();
    if n > 100 {
        r.drain(..n - 100);
    }
    let _ = store::write_json(&revoked_path(home), &serde_json::json!(r));
}

/// Delete, unread, the outbox blobs of removed devices (under any key of the ring). A device
/// paired again since is not touched.
pub fn discard_revoked(
    home: &std::path::Path,
    backend: &dyn Backend,
    ring: &Keyring,
    listing: &[Entry],
) -> Result<usize, BackendError> {
    let paired: Vec<String> = load_devices(home)
        .iter()
        .filter_map(|d| d["device_id"].as_str().map(str::to_string))
        .collect();
    let mut n = 0;
    for dev in revoked(home).iter().filter(|d| !paired.contains(d)) {
        for k in ring.all() {
            let prefix = format!("outbox/{}/", k.device_dir(dev));
            for e in listing.iter().filter(|e| e.path.starts_with(&prefix)) {
                backend.delete(&e.path)?;
                n += 1;
            }
        }
    }
    Ok(n)
}

/// Read and apply every new outbox blob. Edits are returned (applied by the caller in `hlc`
/// order across devices). A blob whose call failed for a passing reason stays for next time.
pub fn pull(
    sh: &Shared,
    backend: &dyn Backend,
    key: &Keyring,
    state: &mut State,
    listing: &[Entry],
) -> Result<(Report, Vec<Event>), BackendError> {
    let mut rep = Report::default();
    let mut events = Vec::new();
    let dirs = device_dirs(&sh.home, key);
    let mut blobs: Vec<&Entry> = listing
        .iter()
        .filter(|e| e.path.starts_with("outbox/") && !state.bad.contains(&e.path))
        .collect();
    blobs.sort_by(|a, b| (a.modified_ms, &a.path).cmp(&(b.modified_ms, &b.path)));
    for e in blobs {
        let mut parts = e.path.split('/');
        let (Some(_), Some(dir), Some(_), None) =
            (parts.next(), parts.next(), parts.next(), parts.next())
        else {
            continue;
        };
        // a device the PC does not know (yet): left alone, it may be paired later
        let Some(d) = dirs.iter().find(|d| d.dir == dir) else {
            continue;
        };
        let device = &d.device;
        if e.modified_ms > d.until_ms {
            // sealed with a retired key after the device had the new one: not its own
            store::log(
                &sh.home,
                &format!("relay: blob {} dropped: old key, sent too late", e.path),
            );
            rep.bad_blobs += 1;
            state.bad.push(e.path.clone());
            continue;
        }
        let bytes = match backend.get(&e.path) {
            Ok(b) => b,
            Err(err) if err.kind == ErrorKind::NotFound => continue,
            Err(err) => return Err(err),
        };
        let doc = match d.key.open(&e.path, &bytes) {
            Ok(plain) => serde_json::from_slice::<Value>(&plain).ok(),
            Err(why) => {
                store::log(&sh.home, &format!("relay: blob {} dropped: {why}", e.path));
                None
            }
        };
        let Some(doc) = doc.filter(|x| x["device_id"].as_str() == Some(device.as_str())) else {
            rep.bad_blobs += 1;
            state.bad.push(e.path.clone());
            continue;
        };
        let mut keep = false;
        for c in doc["calls"].as_array().into_iter().flatten() {
            let path = c["path"].as_str().unwrap_or("");
            let body = &c["body"];
            if !CALLS.contains(&path) {
                rep.refused_calls += 1;
                continue;
            }
            // the relay's own batch memory (a phone known only through the relay has no
            // LAN batch list yet); the pipeline dedupes event ids again at ingest
            let batch = body["batch_id"]
                .as_str()
                .map(|b| format!("{device}|{path}|{b}"));
            if batch.as_ref().is_some_and(|b| state.batches.contains(b)) {
                rep.duplicates += 1;
                continue;
            }
            let (code, answer) = api::relay_call(sh, device, path, body);
            if code >= 500 {
                store::log(
                    &sh.home,
                    &format!("relay: {path} from {device} failed ({code}), kept for later"),
                );
                keep = true;
                continue;
            }
            if code >= 400 {
                rep.refused_calls += 1;
                store::log(
                    &sh.home,
                    &format!(
                        "relay: {path} from {device} refused ({code}): {}",
                        answer["error"]
                    ),
                );
                continue;
            }
            rep.calls += 1;
            if answer["duplicate"] == Value::Bool(true) {
                rep.duplicates += 1;
            }
            if let Some(b) = batch {
                state.batches.push(b);
            }
        }
        for ev in doc["edits"].as_array().into_iter().flatten() {
            match edits::check(ev, device) {
                Ok(ev) => events.push(ev),
                Err(_) => rep.bad_events += 1,
            }
        }
        rep.blobs += 1;
        if !keep {
            rep.done.push(e.path.clone());
        }
    }
    let n = state.batches.len();
    if n > MAX_BATCHES {
        state.batches.drain(..n - MAX_BATCHES);
    }
    let n = state.bad.len();
    if n > MAX_BATCHES {
        state.bad.drain(..n - MAX_BATCHES);
    }
    Ok((rep, events))
}
