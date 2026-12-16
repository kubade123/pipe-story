//! The relay (docs/RELAY.md): encrypted sync and backup through a folder the owner owns
//! (Google Drive `appDataFolder`, or any local folder). The main PC stays the brain: it
//! applies what devices drop into their outboxes (through the LAN API's own code), applies
//! their edit events in HLC order, publishes what phones read, and backs up the data folder.
//!
//! No Tauri types and no network code here: the desktop app gives a `Backend` (Drive, in
//! `google.rs`) and runs [`cycle`] on its own thread (`relay_service.rs`); the tests and
//! `pipestory-sync` use the `folder` backend.

pub mod backend;
pub mod backup;
pub mod brain;
pub mod crypto;
pub mod edits;
pub mod gdrive;
pub mod google;
pub mod outbox;
pub mod phrase;
pub mod protect;
pub mod publish;
pub mod restore;
pub mod service;
#[cfg(test)]
mod tests;

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use super::store::{now_ms, read_json, write_json};
use super::Shared;
use backend::{Backend, BackendError, ErrorKind};
use crypto::Keyring;

/// The PC checks the relay this often while the app runs.
pub const POLL_MS: u64 = 2 * 60 * 1000;
/// Waits after failed cycles: 2, 4, 8, 16, then 30 minutes.
pub const BACKOFF_MS: [u64; 5] = [2, 4, 8, 16, 30];
pub const BACKUP_EVERY_MS: u64 = 24 * 3600 * 1000;
/// A retired key's outbox folders are read in this many cycles after its manifest is deleted
/// (counted in cycles, not time: upload times in Drive are set by the uploader), §2.4.
pub const CLOSE_AFTER_CYCLES: u32 = 2;
/// ... and at least this long after its manifest went: cycles can run seconds apart ("Sync
/// now", the end of a build or stats export wake the thread).
pub const CLOSE_MIN_MS: u64 = 5 * 60 * 1000;
/// A blob kept for a retry holds a retired key open at most this long; then it is closed and
/// what still failed is dropped, with a warning in Settings.
pub const CLOSE_HOLD_MAX_MS: u64 = 7 * 24 * 3600 * 1000;

/// A retired key being closed (§2.4).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Closing {
    /// cycles that read its folders with nothing waiting
    pub cycles: u32,
    /// when its manifest was deleted
    pub since_ms: u64,
    /// blobs in its folders kept for a retry, as of the last cycle
    pub waiting: usize,
}

pub fn dir(home: &Path) -> PathBuf {
    home.join("relay")
}

// --------------------------------------------------------------- settings --

/// `relay/settings.json`: `{enabled, backend: "gdrive"|"folder", folder}`. Off by default.
pub fn settings(home: &Path) -> Value {
    let mut v = read_json(&dir(home).join("settings.json")).unwrap_or_else(|| json!({}));
    if !v.is_object() {
        v = json!({});
    }
    if v["backend"].as_str().is_none() {
        v["backend"] = json!("gdrive");
    }
    v["enabled"] = json!(v["enabled"].as_bool().unwrap_or(false));
    v
}

pub fn save_settings(home: &Path, v: &Value) -> std::io::Result<()> {
    write_json(&dir(home).join("settings.json"), v)
}

pub fn enabled(home: &Path) -> bool {
    settings(home)["enabled"] == json!(true)
}

// ------------------------------------------------------------------ state --

/// `relay/state.json`: what the PC remembers between cycles.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct State {
    /// `<device>|<path>|<batch id>` of applied upload batches (the last 2000)
    pub batches: Vec<String>,
    /// outbox blobs that did not open (never retried)
    pub bad: Vec<String>,
    /// label -> `{name, sha256, size}` of what is published
    pub published: BTreeMap<String, Value>,
    pub manifest_ms: u64,
    pub ready_sha: String,
    pub clock: edits::Clock,
    pub last_sync_ms: u64,
    pub last_backup_ms: u64,
    pub last_backup: Value,
    /// `{kind, message, at_ms}` of the last failed cycle; null after a good one
    pub last_error: Value,
    pub failures: u32,
    pub counts: Value,
    /// the key the published set was sealed with (a change = a key rotation to finish)
    pub key_id: String,
    /// what the uploaded `backup/keywrap` reflects (`phrase::keywrap_tag`)
    pub keywrap: String,
    /// retired keys whose outbox folders were read one last time (§2.4): never read again
    pub closed_keys: Vec<String>,
    /// retired keys being closed: id -> cycles their folders were read since the manifest went
    pub closing: BTreeMap<String, Closing>,
    /// `{key_id, dropped, devices, at_ms}`: a retired key closed with blobs still failing
    pub close_warning: Value,
    /// the id of the brain key this PC last sealed its claim with
    pub brain_kid: String,
    /// when a claim that does not open with the phrase key was last seen (0: never)
    pub junk_claim_ms: u64,
    /// the main-PC claim this PC last wrote or saw for itself (`brain.rs`)
    pub brain_epoch: u64,
    /// since when another PC is the main one (0: this PC is)
    pub not_main_ms: u64,
}

impl State {
    pub fn load(home: &Path) -> State {
        let v = read_json(&dir(home).join("state.json")).unwrap_or(Value::Null);
        let strs = |k: &str| -> Vec<String> {
            v[k].as_array()
                .into_iter()
                .flatten()
                .filter_map(|x| x.as_str().map(str::to_string))
                .collect()
        };
        State {
            batches: strs("batches"),
            bad: strs("bad"),
            published: v["published"]
                .as_object()
                .map(|m| m.clone().into_iter().collect())
                .unwrap_or_default(),
            manifest_ms: v["manifest_ms"].as_u64().unwrap_or(0),
            ready_sha: v["ready_sha"].as_str().unwrap_or("").to_string(),
            clock: edits::Clock {
                wall: v["clock"]["wall"].as_u64().unwrap_or(0),
                counter: v["clock"]["counter"].as_u64().unwrap_or(0) as u16,
            },
            last_sync_ms: v["last_sync_ms"].as_u64().unwrap_or(0),
            last_backup_ms: v["last_backup_ms"].as_u64().unwrap_or(0),
            last_backup: v["last_backup"].clone(),
            last_error: v["last_error"].clone(),
            failures: v["failures"].as_u64().unwrap_or(0) as u32,
            counts: v["counts"].clone(),
            key_id: v["key_id"].as_str().unwrap_or("").to_string(),
            keywrap: v["keywrap"].as_str().unwrap_or("").to_string(),
            closed_keys: strs("closed_keys"),
            closing: v["closing"]
                .as_object()
                .map(|m| {
                    m.iter()
                        .map(|(k, c)| {
                            (
                                k.clone(),
                                Closing {
                                    cycles: c["cycles"].as_u64().unwrap_or(0) as u32,
                                    since_ms: c["since_ms"].as_u64().unwrap_or(0),
                                    waiting: c["waiting"].as_u64().unwrap_or(0) as usize,
                                },
                            )
                        })
                        .collect()
                })
                .unwrap_or_default(),
            close_warning: v["close_warning"].clone(),
            brain_kid: v["brain_kid"].as_str().unwrap_or("").to_string(),
            junk_claim_ms: v["junk_claim_ms"].as_u64().unwrap_or(0),
            brain_epoch: v["brain_epoch"].as_u64().unwrap_or(0),
            not_main_ms: v["not_main_ms"].as_u64().unwrap_or(0),
        }
    }

    pub fn save(&self, home: &Path) -> std::io::Result<()> {
        write_json(
            &dir(home).join("state.json"),
            &json!({
                "v": 1,
                "batches": self.batches,
                "bad": self.bad,
                "published": Value::Object(self.published.clone().into_iter().collect()),
                "manifest_ms": self.manifest_ms,
                "ready_sha": self.ready_sha,
                "clock": {"wall": self.clock.wall, "counter": self.clock.counter},
                "last_sync_ms": self.last_sync_ms,
                "last_backup_ms": self.last_backup_ms,
                "last_backup": self.last_backup,
                "last_error": self.last_error,
                "failures": self.failures,
                "counts": self.counts,
                "key_id": self.key_id,
                "keywrap": self.keywrap,
                "closed_keys": self.closed_keys,
                "closing": self.closing.iter().map(|(k, c)| (k.clone(), json!({"cycles": c.cycles, "since_ms": c.since_ms, "waiting": c.waiting}))).collect::<serde_json::Map<String, Value>>(),
                "close_warning": self.close_warning,
                "brain_kid": self.brain_kid,
                "junk_claim_ms": self.junk_claim_ms,
                "brain_epoch": self.brain_epoch,
                "not_main_ms": self.not_main_ms,
            }),
        )
    }

    /// How long to wait before the next cycle.
    pub fn wait_ms(&self) -> u64 {
        if self.failures == 0 {
            return POLL_MS;
        }
        let i = (self.failures as usize - 1).min(BACKOFF_MS.len() - 1);
        BACKOFF_MS[i] * 60_000
    }
}

// ------------------------------------------------------------------ cycle --

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BackupWhen {
    Never,
    IfDue,
    Now,
}

pub struct CycleOpts<'a> {
    /// The PC is paused: apply edits and publish the pause state only, no backup.
    pub paused: bool,
    pub backup: BackupWhen,
    /// Copies the database files while no build writes to them (the app's build lock).
    pub db_copy: Option<&'a backup::DbCopy>,
}

#[derive(Debug, Default)]
pub struct Report {
    pub outbox: outbox::Report,
    pub edits: edits::Report,
    pub publish: publish::Report,
    pub backup: Option<backup::Report>,
    /// outbox blobs of removed devices (or sealed with a closed old key), deleted unread
    pub discarded: usize,
    /// another PC is the main one: this cycle did nothing (§1.1)
    pub stood_down: bool,
}

/// The message key Settings shows for an error kind (app/src/locales: `relay.err.*`).
pub fn error_key(kind: &ErrorKind) -> &'static str {
    match kind {
        ErrorKind::Offline => "offline",
        ErrorKind::Auth => "auth",
        ErrorKind::Full => "full",
        ErrorKind::NotFound | ErrorKind::Other => "other",
    }
}

/// One relay cycle (RELAY.md §9): outbox -> edits -> publish -> backup if due.
/// The state is saved whatever happens; an error is remembered for Settings and the backoff.
pub fn cycle(
    sh: &Shared,
    backend: &dyn Backend,
    key: &Keyring,
    opts: &CycleOpts,
) -> Result<Report, BackendError> {
    let home = sh.home.clone();
    if restore::unfinished(&home) {
        // the data folder is half restored (§7.1): nothing may read or publish it
        return Err(BackendError::new(
            ErrorKind::Other,
            "i18n:ui.restore.err.unfinished".to_string(),
        ));
    }
    let mut state = State::load(&home);
    let r = run(sh, backend, key, opts, &mut state);
    let now = now_ms();
    match &r {
        Ok(rep) => {
            state.last_sync_ms = now;
            state.last_error = Value::Null;
            state.failures = 0;
            state.counts = json!({
                "blobs": rep.outbox.blobs, "calls": rep.outbox.calls, "duplicates": rep.outbox.duplicates,
                "bad_blobs": rep.outbox.bad_blobs + state.counts["bad_blobs"].as_u64().unwrap_or(0) as usize,
                "edits": rep.edits.applied, "conflicts": rep.edits.conflicts.len(),
                "published": rep.publish.uploaded,
            });
            super::store::log(
                &home,
                &format!(
                    "relay: {} blobs, {} calls, {} edits, {} conflicts, {} published{}",
                    rep.outbox.blobs,
                    rep.outbox.calls,
                    rep.edits.applied,
                    rep.edits.conflicts.len(),
                    rep.publish.uploaded,
                    rep.backup
                        .as_ref()
                        .map(|b| format!(", backup {} files", b.files))
                        .unwrap_or_default()
                ),
            );
        }
        Err(e) => {
            state.failures = state.failures.saturating_add(1);
            state.last_error = json!({"kind": error_key(&e.kind), "message": e.msg, "at_ms": now});
            super::store::log(&home, &format!("relay: cycle failed: {}", e.msg));
        }
    }
    let _ = state.save(&home);
    r
}

fn run(
    sh: &Shared,
    backend: &dyn Backend,
    key: &Keyring,
    opts: &CycleOpts,
    state: &mut State,
) -> Result<Report, BackendError> {
    let mut rep = Report::default();
    // read-only, and the first call: a relay folder that is not there fails here
    let mut listing = backend.list("outbox/")?;
    // one main PC per relay (§1.1): another one holds it, so this PC touches nothing
    let mut ring = match brain::check(&sh.home, backend, key, state)? {
        brain::Claim::Other => {
            rep.stood_down = true;
            return Ok(rep);
        }
        brain::Claim::Main(adopted) => adopted.unwrap_or_else(|| key.clone()),
    };
    // a device was removed (§2.4): the key changes here, only while this PC holds the claim
    if rotate_asked(&sh.home) {
        ring = crypto::rotate(&sh.home).map_err(|e| BackendError::new(ErrorKind::Other, e))?;
        let _ = std::fs::remove_file(rotate_path(&sh.home));
        super::store::log(
            &sh.home,
            &format!(
                "relay: new key {} (old keys kept: {})",
                ring.id_hex(),
                ring.old.len()
            ),
        );
    }
    let key = &ring;
    // a key rotation (here, or one this PC adopted when taking over)
    let rotated = !state.key_id.is_empty() && state.key_id != key.id_hex();
    // the recovery phrase's copy of the keys (§2.3), when the phrase or the keys changed
    phrase::sync_keywrap(&sh.home, backend, key, &sh.pc_id, &mut state.keywrap)?;
    // close retired keys (§2.4): first the old manifest goes, so phones that still have the
    // old key stop sending (they send only while the manifest under their key is there).
    // Their folders are then read (listed again after the deletion) for at least
    // CLOSE_AFTER_CYCLES cycles and CLOSE_MIN_MS, so a phone that listed just before the
    // deletion and uploads just after is still read. A blob kept for a retry holds the key
    // open, at most CLOSE_HOLD_MAX_MS. After that, old-key blobs are deleted unread.
    let open_old: Vec<String> = key
        .old
        .iter()
        .map(|o| o.key.id_hex())
        .filter(|id| !state.closed_keys.contains(id))
        .collect();
    let mut started = false;
    for old in key.old.iter() {
        let id = old.key.id_hex();
        if open_old.contains(&id) && !state.closing.contains_key(&id) {
            for l in ["manifest", "ready"] {
                backend.delete(&publish::path(&old.key, l))?;
            }
            state.closing.insert(
                id,
                Closing {
                    since_ms: now_ms(),
                    ..Default::default()
                },
            );
            started = true;
        }
    }
    if started {
        listing = backend.list("outbox/")?;
    }
    rep.discarded = outbox::discard_revoked(&sh.home, backend, key, &listing)?;
    rep.discarded += outbox::discard_closed(backend, key, &state.closed_keys, &sh.home, &listing)?;
    let (ob, events) = outbox::pull(sh, backend, key, state, &listing, &open_old)?;
    rep.edits = edits::apply(&sh.home, events, &mut state.clock);
    // applied (inbox files and edits written): now the blobs may go
    for p in &ob.done {
        backend.delete(p)?;
    }
    let now = now_ms();
    for id in &open_old {
        let c = state.closing.entry(id.clone()).or_insert(Closing {
            since_ms: now,
            ..Default::default()
        });
        let waiting = ob.kept_keys.get(id).cloned().unwrap_or_default();
        c.waiting = waiting.len();
        if waiting.is_empty() {
            c.cycles += 1;
        }
        let age = now.saturating_sub(c.since_ms);
        let ready = c.waiting == 0 && c.cycles >= CLOSE_AFTER_CYCLES && age >= CLOSE_MIN_MS;
        // a blob that keeps failing must not hold the old key open for ever
        let forced = c.waiting > 0 && age >= CLOSE_HOLD_MAX_MS;
        if ready || forced {
            state.closing.remove(id);
            state.closed_keys.push(id.clone());
            if forced {
                let devices: Vec<String> = {
                    let devs = super::store::load_devices(&sh.home);
                    let mut v: Vec<String> = waiting
                        .iter()
                        .map(|d| {
                            devs.iter()
                                .find(|x| x["device_id"].as_str() == Some(d.as_str()))
                                .and_then(|x| x["name"].as_str())
                                .unwrap_or(d)
                                .to_string()
                        })
                        .collect();
                    v.sort();
                    v.dedup();
                    v
                };
                super::store::log(
                    &sh.home,
                    &format!(
                        "relay: old key {id} closed after {} days; {} item(s) that could not be saved are dropped (from {})",
                        CLOSE_HOLD_MAX_MS / 86_400_000,
                        waiting.len(),
                        devices.join(", ")
                    ),
                );
                state.close_warning = json!({"key_id": id, "dropped": waiting.len(), "devices": devices, "at_ms": now});
            }
        }
    }
    rep.outbox = ob;
    if rotated && opts.paused {
        // never publish a partial set under the new key, never delete while paused (§9):
        // phones keep what they have; the full set goes out on resume
    } else {
        if rotated {
            state.published.clear();
            state.manifest_ms = 0;
            state.ready_sha.clear();
            let _ = std::fs::remove_file(dir(&sh.home).join("backup_index.json"));
        }
        rep.publish = publish::publish(sh, backend, key, state, !opts.paused)?;
        if !opts.paused {
            // the claim again right before deleting what the old key published (§1.1)
            if (rotated || state.key_id.is_empty())
                && matches!(
                    brain::check(&sh.home, backend, key, state)?,
                    brain::Claim::Main(_)
                )
            {
                // what the old key published: everything the new manifest does not name
                let keep: std::collections::BTreeSet<String> = state
                    .published
                    .values()
                    .filter_map(|e| e["name"].as_str().map(str::to_string))
                    .chain(["manifest", "ready"].map(|l| publish::path(key, l)))
                    .collect();
                for e in backend.list("published/")? {
                    if !keep.contains(&e.path) {
                        backend.delete(&e.path)?;
                        rep.publish.deleted += 1;
                    }
                }
            }
            state.key_id = key.id_hex();
        }
    }
    let due = match opts.backup {
        BackupWhen::Never => false,
        BackupWhen::Now => true,
        BackupWhen::IfDue => now_ms() >= state.last_backup_ms + BACKUP_EVERY_MS,
    };
    // the claim again right before the backup and its chunk clean-up (§1.1)
    if due
        && !opts.paused
        && matches!(
            brain::check(&sh.home, backend, key, state)?,
            brain::Claim::Main(_)
        )
    {
        let b = backup::run(&sh.home, backend, key, &sh.pc_id, opts.db_copy)?;
        if b.unreadable_snapshots > 0 {
            super::store::log(
                &sh.home,
                &format!(
                    "relay: backup: {} snapshot(s) unreadable, old chunks kept until the next run",
                    b.unreadable_snapshots
                ),
            );
        }
        state.last_backup_ms = now_ms();
        state.last_backup = json!({"date": b.date, "files": b.files, "bytes": b.bytes, "uploaded_chunks": b.uploaded_chunks, "snapshots": b.kept_snapshots});
        rep.backup = Some(b);
    }
    Ok(rep)
}

/// What Settings shows (no secrets).
pub fn status(home: &Path) -> Value {
    let st = State::load(home);
    let s = settings(home);
    let ring = crypto::load(home).ok().flatten();
    let key_id = ring.as_ref().map(|k| k.id_hex());
    json!({
        "enabled": s["enabled"],
        "backend": s["backend"],
        "folder": s["folder"],
        "key_id": key_id,
        "last_sync_ms": if st.last_sync_ms > 0 { json!(st.last_sync_ms) } else { Value::Null },
        "last_backup_ms": if st.last_backup_ms > 0 { json!(st.last_backup_ms) } else { Value::Null },
        "last_backup": st.last_backup,
        "last_error": st.last_error,
        "counts": st.counts,
        "next_in_ms": st.wait_ms(),
        "old_keys": ring.as_ref().map(|r| r.old.len()).unwrap_or(0),
        "phrase_made_ms": crypto::phrase_made_ms(home),
        "phrase_prompted": s["phrase_prompted"].as_bool().unwrap_or(false),
        "not_main_ms": if st.not_main_ms > 0 { json!(st.not_main_ms) } else { Value::Null },
        "restore_unfinished": restore::unfinished(home),
        "rotate_pending": rotate_asked(home),
        "closing": st.closing.iter().map(|(k, c)| json!({"key_id": k, "waiting": c.waiting, "since_ms": c.since_ms})).collect::<Vec<_>>(),
        "close_warning": st.close_warning,
        "junk_claim_ms": if st.junk_claim_ms > 0 && now_ms() < st.junk_claim_ms + brain::JUNK_NOTE_MS { json!(st.junk_claim_ms) } else { Value::Null },
        "has_phrase": crypto::phrase_kek(home).is_some(),
        "keyring_problem": ring.as_ref().map(|r| !r.unknown.is_empty()).unwrap_or(false)
            || crypto::load(home).is_err(),
    })
}

/// Remove a device for good (docs/RELAY.md §2.4): forget its pairing and remember it (its
/// outbox blobs are deleted unread). When the relay has a key, ask for a new one: the relay
/// thread changes it on its next cycle, and only while this PC holds the main-PC claim (§1.1),
/// then publishes again with the new key, drops the old published set and uploads the
/// keyring again for the recovery phrase.
pub fn revoke(home: &Path, device_id: &str) -> Result<bool, String> {
    let removed = super::unpair(home, device_id);
    if crypto::load(home)?.is_none() {
        return Ok(false);
    }
    outbox::remember_revoked(home, device_id);
    std::fs::create_dir_all(dir(home)).map_err(|e| e.to_string())?;
    std::fs::write(rotate_path(home), device_id).map_err(|e| e.to_string())?;
    super::store::log(
        home,
        &format!("relay: {device_id} removed; the key changes on the next cycle"),
    );
    Ok(removed)
}

fn rotate_path(home: &Path) -> PathBuf {
    dir(home).join("rotate")
}

/// A device was removed and the key has not changed yet.
pub fn rotate_asked(home: &Path) -> bool {
    rotate_path(home).exists()
}

/// `GET /v1/relay` for a paired phone (RELAY.md §2.2): the key, only while the relay is on.
pub fn for_phone(home: &Path, pc_id: &str) -> Value {
    let s = settings(home);
    if s["enabled"] != json!(true) {
        return json!({"v": 1, "enabled": false, "backend": Value::Null, "pc_id": pc_id});
    }
    match crypto::load(home) {
        Ok(Some(k)) => json!({
            "v": 1, "enabled": true, "backend": s["backend"], "pc_id": pc_id,
            "key_id": k.id_hex(), "key_b64": crypto::key_b64(&k),
            "account_email": s["account_email"],
        }),
        _ => json!({"v": 1, "enabled": false, "backend": Value::Null, "pc_id": pc_id}),
    }
}
