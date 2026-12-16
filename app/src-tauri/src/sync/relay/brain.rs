//! Which PC is the main one (docs/RELAY.md §1.1). Only one PC may apply outboxes, publish,
//! back up, collect old chunks or change the key, or two PCs on the same Drive delete each
//! other's work (after a restore, the old PC may still run). The relay holds one small claim
//! blob, `brain`, sealed with the current library key: `{v, brain_id, epoch, at_ms}`.
//! `brain_id` is a random id of this data folder's relay (`relay/brain.json`, never backed
//! up, so a restored PC gets a new one).
//!
//! * No claim at all: this PC claims.
//! * A claim with this PC's id (sealed with any key of its ring): this PC is the main one; a
//!   claim under a retired key is sealed again with the current one.
//! * Anything else, including a claim this PC cannot open (sealed with a newer key it does not
//!   have, or with a key it does not know, or damaged): another PC is the main one. This PC
//!   stands down: it does nothing but read the claim, and Settings says "Another PC is now
//!   the main PC" with a "Make this PC the main again" button (`relay/take_over`, which a
//!   restore also writes).
//! * Taking over never needs to read the other claim. The recovery phrase is the authority:
//!   the phrase key this PC keeps opens `backup/keywrap`, and when that ring is newer (the
//!   other PC rotated the key), this PC adopts it first, so its claim is sealed with the key
//!   the other PC has. Without a phrase on this PC the claim is sealed with its own key.

use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use super::super::store::{now_ms, read_json, write_json};
use super::backend::{Backend, BackendError, ErrorKind};
use super::crypto::{self, hex, random_bytes, Keyring};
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

/// The claim as this PC sees it.
enum Seen {
    None,
    /// this PC's own claim; `current`: sealed with the current key
    Mine {
        epoch: u64,
        current: bool,
    },
    /// another PC's, or one this PC cannot read
    Other {
        epoch: u64,
        at_ms: u64,
    },
}

fn read(home: &Path, backend: &dyn Backend, ring: &Keyring) -> Result<Seen, BackendError> {
    let blob = match backend.get(PATH) {
        Ok(b) => b,
        Err(e) if e.kind == ErrorKind::NotFound => return Ok(Seen::None),
        Err(e) => return Err(e),
    };
    let doc = ring
        .open_any(PATH, &blob)
        .ok()
        .and_then(|p| serde_json::from_slice::<Value>(&p).ok());
    let Some(c) = doc else {
        return Ok(Seen::Other { epoch: 0, at_ms: 0 });
    };
    let epoch = c["epoch"].as_u64().unwrap_or(0);
    if c["brain_id"].as_str() == Some(id(home).as_str()) {
        let current = ring.current.open(PATH, &blob).is_ok();
        return Ok(Seen::Mine { epoch, current });
    }
    Ok(Seen::Other {
        epoch,
        at_ms: c["at_ms"].as_u64().unwrap_or(0),
    })
}

/// Write this PC's claim, sealed with the ring's current key.
pub fn claim(
    home: &Path,
    backend: &dyn Backend,
    ring: &Keyring,
    state: &mut State,
    seen_epoch: u64,
) -> Result<(), BackendError> {
    let epoch = seen_epoch.max(state.brain_epoch) + 1;
    let doc = json!({"v": 1, "brain_id": id(home), "epoch": epoch, "at_ms": now_ms()});
    backend.put(PATH, &ring.current.seal(PATH, doc.to_string().as_bytes()))?;
    state.brain_epoch = epoch;
    state.not_main_ms = 0;
    super::super::store::log(
        home,
        &format!("relay: this PC is the main PC (claim {epoch})"),
    );
    Ok(())
}

/// The outcome of [`check`].
pub enum Claim {
    /// this PC is the main one; `Some`: it adopted a newer ring from the keywrap (take over)
    Main(Option<Keyring>),
    /// another PC is; touch nothing
    Other,
}

/// Is this PC the main one? Claims the relay when nobody holds it, or when the owner asked
/// to take over.
pub fn check(
    home: &Path,
    backend: &dyn Backend,
    ring: &Keyring,
    state: &mut State,
) -> Result<Claim, BackendError> {
    let seen = read(home, backend, ring)?;
    if take_over_path(home).exists() {
        let epoch = match seen {
            Seen::Mine { epoch, .. } | Seen::Other { epoch, .. } => epoch,
            Seen::None => 0,
        };
        let adopted = newer_ring(home, backend, ring)?;
        claim(
            home,
            backend,
            adopted.as_ref().unwrap_or(ring),
            state,
            epoch,
        )?;
        let _ = std::fs::remove_file(take_over_path(home));
        return Ok(Claim::Main(adopted));
    }
    match seen {
        Seen::Mine { epoch, current } => {
            if !current {
                // sealed with a retired key: this PC changed the key since; seal it again
                claim(home, backend, ring, state, epoch)?;
            }
            state.brain_epoch = state.brain_epoch.max(epoch);
            state.not_main_ms = 0;
            Ok(Claim::Main(None))
        }
        Seen::None => {
            claim(home, backend, ring, state, 0)?;
            Ok(Claim::Main(None))
        }
        Seen::Other { at_ms, .. } => {
            if state.not_main_ms == 0 {
                state.not_main_ms = if at_ms > 0 { at_ms } else { now_ms() };
            }
            Ok(Claim::Other)
        }
    }
}

/// Taking over: the ring in `backup/keywrap` (opened with the phrase key this PC keeps), when
/// its current key is one this PC does not have yet. It is adopted (§1.1).
fn newer_ring(
    home: &Path,
    backend: &dyn Backend,
    ring: &Keyring,
) -> Result<Option<Keyring>, BackendError> {
    let Some((kek, _)) = crypto::phrase_kek(home) else {
        return Ok(None);
    };
    let Some(theirs) = super::phrase::open_keywrap_with(backend, &kek)? else {
        return Ok(None);
    };
    if ring.by_id(&theirs.current.id_hex()).is_some() {
        return Ok(None);
    }
    match crypto::adopt(home, &theirs) {
        Ok(r) => {
            super::super::store::log(
                home,
                &format!("relay: took the newer key {} from the keywrap", r.id_hex()),
            );
            Ok(Some(r))
        }
        Err(e) => Err(BackendError::new(ErrorKind::Other, e)),
    }
}
