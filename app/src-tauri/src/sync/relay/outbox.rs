//! Device outboxes (docs/RELAY.md §4): each blob is `{v, device_id, created_ms, calls, edits}`.
//! `calls` go through the LAN API's own code (`api::relay_call`), so the inbox and media
//! files are exactly what LAN sync writes; `edits` are gathered for `edits::apply`.

use serde_json::Value;

use super::super::store::{self, load_devices};
use super::super::{api, Shared};
use super::backend::{Backend, BackendError, Entry, ErrorKind};
use super::crypto::Key;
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

/// `outbox/<dev dir>/<name>` of the known devices -> their device id.
fn device_dirs(home: &std::path::Path, key: &Key) -> Vec<(String, String)> {
    load_devices(home)
        .iter()
        .filter_map(|d| d.get("device_id").and_then(Value::as_str))
        .map(|id| (key.device_dir(id), id.to_string()))
        .collect()
}

/// Read and apply every new outbox blob. Edits are returned (applied by the caller in `hlc`
/// order across devices). A blob whose call failed for a passing reason stays for next time.
pub fn pull(
    sh: &Shared,
    backend: &dyn Backend,
    key: &Key,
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
        let Some((_, device)) = dirs.iter().find(|(d, _)| d == dir) else {
            continue;
        };
        let bytes = match backend.get(&e.path) {
            Ok(b) => b,
            Err(err) if err.kind == ErrorKind::NotFound => continue,
            Err(err) => return Err(err),
        };
        let doc = match key.open(&e.path, &bytes) {
            Ok(plain) => serde_json::from_slice::<Value>(&plain).ok(),
            Err(why) => {
                store::log(&sh.home, &format!("relay: blob {} dropped: {why}", e.path));
                None
            }
        };
        let Some(doc) = doc.filter(|d| d["device_id"].as_str() == Some(device.as_str())) else {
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
