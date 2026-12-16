//! Which PC is the main one (docs/RELAY.md §1.1). Only one PC may apply outboxes, publish,
//! back up and collect old chunks, or two PCs on the same Drive delete each other's work
//! (after a restore, the old PC may still run). The relay holds one small claim blob, `brain`,
//! sealed with the current library key: `{v, brain_id, epoch, at_ms}`. `brain_id` is a random
//! id of this data folder's relay (`relay/brain.json`, never backed up, so a restored PC gets
//! a new one). A PC whose id is not in the claim stands down: it does nothing but read the
//! claim, and Settings says "Another PC is now the main PC" with a "Make this PC the main
//! again" button (`relay/take_over`, which a restore also writes).

use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use super::super::store::{now_ms, read_json, write_json};
use super::backend::{Backend, BackendError, ErrorKind};
use super::crypto::{hex, random_bytes, Keyring};
use super::State;

pub const PATH: &str = "brain";

fn id_path(home: &Path) -> PathBuf {
    super::dir(home).join("brain.json")
}

pub fn take_over_path(home: &Path) -> PathBuf {
    super::dir(home).join("take_over")
}

/// This data folder's relay id, made once.
pub fn id(home: &Path) -> String {
    if let Some(id) = read_json(&id_path(home)).and_then(|v| v["id"].as_str().map(str::to_string)) {
        return id;
    }
    let id = hex(&random_bytes::<8>());
    let _ = write_json(&id_path(home), &json!({ "id": id }));
    id
}

/// The owner asked to make this PC the main one (or a restore did).
pub fn ask_take_over(home: &Path) {
    let p = take_over_path(home);
    if let Some(d) = p.parent() {
        let _ = std::fs::create_dir_all(d);
    }
    let _ = std::fs::write(p, b"1");
}

/// The claim as this PC can read it: `None` when there is none; `Err(())` when it is sealed
/// with a key this PC does not have (a newer main PC changed the key).
fn read(backend: &dyn Backend, ring: &Keyring) -> Result<Result<Option<Value>, ()>, BackendError> {
    let blob = match backend.get(PATH) {
        Ok(b) => b,
        Err(e) if e.kind == ErrorKind::NotFound => return Ok(Ok(None)),
        Err(e) => return Err(e),
    };
    match ring.current.open(PATH, &blob) {
        Ok(p) => Ok(Ok(serde_json::from_slice(&p).ok())),
        Err(super::crypto::OpenError::OtherKey(id)) if ring.by_id(&id).is_none() => Ok(Err(())),
        // sealed with a retired key (stale, or written by a removed device) or damaged: not a
        // claim this PC has to respect; it is replaced
        Err(_) => Ok(Ok(None)),
    }
}

/// Is this PC the main one? Claims the relay when nobody (valid) holds it, or when asked to
/// take over. Returns false when another PC holds it.
pub fn check(
    home: &Path,
    backend: &dyn Backend,
    ring: &Keyring,
    state: &mut State,
) -> Result<bool, BackendError> {
    let me = id(home);
    let take = take_over_path(home).exists();
    let claim = read(backend, ring)?;
    let epoch = match &claim {
        Ok(Some(c)) if c["brain_id"].as_str() == Some(me.as_str()) => {
            state.brain_epoch = state.brain_epoch.max(c["epoch"].as_u64().unwrap_or(0));
            state.not_main_ms = 0;
            return Ok(true);
        }
        Ok(Some(c)) if !take => {
            if state.not_main_ms == 0 {
                state.not_main_ms = c["at_ms"].as_u64().unwrap_or_else(now_ms);
            }
            return Ok(false);
        }
        // a PC without the newer key cannot be the main one, even when asked
        Err(()) => {
            if state.not_main_ms == 0 {
                state.not_main_ms = now_ms();
            }
            return Ok(false);
        }
        Ok(Some(c)) => c["epoch"].as_u64().unwrap_or(0),
        _ => 0,
    };
    let epoch = epoch.max(state.brain_epoch) + 1;
    let doc = json!({"v": 1, "brain_id": me, "epoch": epoch, "at_ms": now_ms()});
    backend.put(PATH, &ring.current.seal(PATH, doc.to_string().as_bytes()))?;
    state.brain_epoch = epoch;
    state.not_main_ms = 0;
    let _ = std::fs::remove_file(take_over_path(home));
    super::super::store::log(
        home,
        &format!("relay: this PC is the main PC (claim {epoch})"),
    );
    Ok(true)
}
