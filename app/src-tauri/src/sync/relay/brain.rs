//! Which PC is the main one (docs/RELAY.md §1.1). Only one PC may apply outboxes, publish,
//! back up, collect old chunks or change the key, or two PCs on the same Drive delete each
//! other's work (after a restore, the old PC may still run). The relay holds one small claim
//! blob, `brain`: `{v, brain_id, epoch, at_ms}`, sealed with the **brain key**, derived from
//! the recovery phrase's key ([`super::phrase::brain_key`]). Phones have the same Drive access
//! and the library key, but never the phrase key, so they cannot make a claim that counts.
//! `brain_id` is a random id of this data folder's relay (`relay/brain.json`, never backed up,
//! so a restored PC gets a new one).
//!
//! * No claim: this PC claims.
//! * A claim that opens with the brain key: this PC's own (go on), or another PC's (stand down:
//!   do nothing but read the claim; Settings says "Another PC is now the main PC" with a
//!   "Make this PC the main again" button, `relay/take_over`, which a restore also writes).
//! * Anything else is **junk** (garbage, a blob sealed with the library key, an old-format
//!   claim): ignored. This PC goes on as the main one, writes its own claim over it, logs it
//!   and Settings shows a quiet note. Junk never makes a PC stand down.
//! * Taking over needs the phrase key. When `backup/keywrap` (opened with it) holds a newer
//!   ring (the other PC changed the library key), this PC adopts it first.
//! * A PC without the phrase key cannot claim or read claims: it goes on as the main one, and
//!   cannot take over. (Two PCs share a relay only after a restore, and a restore needs the
//!   phrase, so both have it.)

use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use super::super::store::{now_ms, read_json, write_json};
use super::backend::{Backend, BackendError, ErrorKind};
use super::crypto::{self, hex, random_bytes, Key, Keyring};
use super::State;

pub const PATH: &str = "brain";
/// A junk claim stays in Settings this long.
pub const JUNK_NOTE_MS: u64 = 7 * 24 * 3600 * 1000;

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

/// The brain key of this PC (None: no recovery phrase on this PC).
pub fn key(home: &Path) -> Option<Key> {
    crypto::phrase_kek(home).map(|(kek, _)| super::phrase::brain_key(&kek))
}

/// The owner asked to make this PC the main one (or a restore did). Needs the phrase key.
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
    Mine {
        epoch: u64,
    },
    Other {
        epoch: u64,
        at_ms: u64,
    },
    /// does not open with the brain key; `quiet`: this PC's own older claim (an old format,
    /// or sealed with the brain key of a phrase this PC replaced), not worth a note
    Junk {
        quiet: bool,
    },
}

fn read(
    home: &Path,
    backend: &dyn Backend,
    bk: &Key,
    ring: &Keyring,
    state: &State,
) -> Result<Seen, BackendError> {
    let blob = match backend.get(PATH) {
        Ok(b) => b,
        Err(e) if e.kind == ErrorKind::NotFound => return Ok(Seen::None),
        Err(e) => return Err(e),
    };
    let me = id(home);
    let parse = |p: Vec<u8>| serde_json::from_slice::<Value>(&p).ok();
    if let Some(c) = bk.open(PATH, &blob).ok().and_then(parse) {
        let epoch = c["epoch"].as_u64().unwrap_or(0);
        return Ok(if c["brain_id"].as_str() == Some(me.as_str()) {
            Seen::Mine { epoch }
        } else {
            Seen::Other {
                epoch,
                at_ms: c["at_ms"].as_u64().unwrap_or(0),
            }
        });
    }
    let header = (blob.len() >= 12).then(|| hex(&blob[4..12]));
    let own_old_key = header.is_some_and(|h| !state.brain_kid.is_empty() && h == state.brain_kid);
    // before brain keys, the claim was sealed with the library key
    let own_old_format = ring
        .open_any(PATH, &blob)
        .ok()
        .and_then(parse)
        .is_some_and(|c| c["brain_id"].as_str() == Some(me.as_str()));
    Ok(Seen::Junk {
        quiet: own_old_key || own_old_format,
    })
}

/// Write this PC's claim, sealed with the brain key.
fn claim(
    home: &Path,
    backend: &dyn Backend,
    bk: &Key,
    state: &mut State,
    seen_epoch: u64,
) -> Result<(), BackendError> {
    let epoch = seen_epoch.max(state.brain_epoch) + 1;
    let doc = json!({"v": 2, "brain_id": id(home), "epoch": epoch, "at_ms": now_ms()});
    backend.put(PATH, &bk.seal(PATH, doc.to_string().as_bytes()))?;
    state.brain_epoch = epoch;
    state.brain_kid = bk.id_hex();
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

/// Is this PC the main one? Claims the relay when nobody (valid) holds it, or when the owner
/// asked to take over.
pub fn check(
    home: &Path,
    backend: &dyn Backend,
    ring: &Keyring,
    state: &mut State,
) -> Result<Claim, BackendError> {
    let Some(bk) = key(home) else {
        if take_over_path(home).exists() {
            let _ = std::fs::remove_file(take_over_path(home));
            super::super::store::log(home, "relay: taking over needs the recovery phrase");
        }
        state.not_main_ms = 0;
        return Ok(Claim::Main(None));
    };
    let seen = read(home, backend, &bk, ring, state)?;
    if take_over_path(home).exists() {
        let epoch = match seen {
            Seen::Mine { epoch } | Seen::Other { epoch, .. } => epoch,
            _ => 0,
        };
        let adopted = newer_ring(home, backend, ring)?;
        claim(home, backend, &bk, state, epoch)?;
        let _ = std::fs::remove_file(take_over_path(home));
        return Ok(Claim::Main(adopted));
    }
    match seen {
        Seen::Mine { epoch } => {
            state.brain_epoch = state.brain_epoch.max(epoch);
            state.not_main_ms = 0;
            Ok(Claim::Main(None))
        }
        Seen::None => {
            claim(home, backend, &bk, state, 0)?;
            Ok(Claim::Main(None))
        }
        Seen::Junk { quiet } => {
            if !quiet {
                state.junk_claim_ms = now_ms();
                super::super::store::log(
                    home,
                    "relay: the main-PC claim in the relay does not open with the phrase key; ignored and replaced",
                );
            }
            claim(home, backend, &bk, state, 0)?;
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
