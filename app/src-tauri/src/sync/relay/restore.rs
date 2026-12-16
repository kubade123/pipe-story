//! Restore on a new or reinstalled PC (docs/RELAY.md §7.1): the recovery phrase opens
//! `backup/keywrap`, the owner picks a snapshot, its files are downloaded into a staging
//! folder (`relay/restore/<snapshot>/`, resumable: a file already there with the right
//! SHA-256 is not fetched again), checked, and only then moved into the data folder. A data
//! folder that already has data is changed only when the owner confirmed; what was there
//! is moved aside to `relay/before-restore-<ms>/`, never deleted.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};

use serde_json::{json, Value};

use super::super::sha256_hex;
use super::super::store::{now_ms, write_atomic};
use super::backend::Backend;
use super::crypto::{self, Keyring};
use super::{backup, phrase};

/// How far a restore is, for the progress bar.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Progress {
    pub files_done: usize,
    pub files_total: usize,
    pub bytes_done: u64,
    pub bytes_total: u64,
}

impl Progress {
    pub fn json(&self) -> Value {
        json!({"files_done": self.files_done, "files_total": self.files_total,
               "bytes_done": self.bytes_done, "bytes_total": self.bytes_total})
    }
}

pub const CANCELLED: &str = "i18n:ui.restore.err.cancelled";
pub const NOT_EMPTY: &str = "i18n:ui.restore.err.not_empty";

/// Before the phrase: is there a backup in this relay at all? `{keywrap, snapshots, newest_ms}`
/// (counts and Drive times only: nothing can be read without the phrase).
pub fn peek(backend: &dyn Backend) -> Result<Value, String> {
    let snaps = backend.list("backup/s/").map_err(|e| e.msg)?;
    let keywrap = backend
        .list(phrase::KEYWRAP)
        .map_err(|e| e.msg)?
        .iter()
        .any(|e| e.path == phrase::KEYWRAP);
    Ok(json!({
        "keywrap": keywrap,
        "snapshots": snaps.len(),
        "newest_ms": snaps.iter().map(|e| e.modified_ms).max(),
    }))
}

/// The snapshots the ring opens, newest first: `{path, date, created_ms, files, bytes}`.
pub fn list(backend: &dyn Backend, ring: &Keyring) -> Result<Vec<Value>, String> {
    Ok(overview(backend, ring)?.0)
}

/// [`list`], plus the snapshots the ring does not open: `{count, newer, newest_ms}`, where
/// `newer` says one of them is newer than every snapshot it opens (made with a key that is
/// not in the phrase's copy). The restore says so plainly instead of hiding them.
pub fn overview(backend: &dyn Backend, ring: &Keyring) -> Result<(Vec<Value>, Value), String> {
    let mut out = Vec::new();
    let (mut readable_ms, mut unreadable_ms, mut unreadable) = (0u64, 0u64, 0usize);
    for e in backend.list("backup/s/").map_err(|e| e.msg)? {
        let m = backend.get(&e.path).ok().and_then(|b| {
            ring.open_any(&e.path, &b)
                .ok()
                .and_then(|p| serde_json::from_slice::<Value>(&p).ok())
        });
        let Some(m) = m else {
            unreadable += 1;
            unreadable_ms = unreadable_ms.max(e.modified_ms);
            continue;
        };
        readable_ms = readable_ms.max(e.modified_ms);
        let files = m["files"].as_array().map(Vec::len).unwrap_or(0);
        let bytes: u64 = m["files"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|f| f["size"].as_u64())
            .sum();
        out.push(json!({"path": e.path, "date": m["date"], "created_ms": m["created_ms"], "files": files, "bytes": bytes}));
    }
    out.sort_by(|a, b| b["created_ms"].as_u64().cmp(&a["created_ms"].as_u64()));
    let info = json!({
        "count": unreadable,
        "newer": unreadable > 0 && unreadable_ms > readable_ms,
        "newest_ms": if unreadable > 0 { json!(unreadable_ms) } else { Value::Null },
    });
    Ok((out, info))
}

fn safe_rel(rel: &str) -> bool {
    !rel.is_empty()
        && !rel.contains('\\')
        && !rel.contains(':')
        && rel
            .split('/')
            .all(|s| !s.is_empty() && s != "." && s != "..")
}

fn join(root: &Path, rel: &str) -> PathBuf {
    rel.split('/').fold(root.to_path_buf(), |p, s| p.join(s))
}

fn file_sha(p: &Path) -> Option<String> {
    fs::read(p).ok().map(|b| sha256_hex(&b))
}

/// Download every file of the manifest `m` into `target`, checking each against its SHA-256.
/// A file already in `target` with the right size and SHA-256 is kept (resume). Stops at
/// `cancel` (between chunks) with [`CANCELLED`]. Returns the number of files.
pub fn fetch_files(
    backend: &dyn Backend,
    ring: &Keyring,
    m: &Value,
    target: &Path,
    progress: &dyn Fn(&Progress),
    cancel: &AtomicBool,
) -> Result<usize, String> {
    let files: Vec<&Value> = m["files"].as_array().into_iter().flatten().collect();
    let mut pr = Progress {
        files_total: files.len(),
        bytes_total: files.iter().filter_map(|f| f["size"].as_u64()).sum(),
        ..Default::default()
    };
    progress(&pr);
    for f in files {
        let rel = f["path"].as_str().unwrap_or("");
        if !safe_rel(rel) || backup::skipped(rel) {
            return Err(format!("bad path in the backup: {rel:?}"));
        }
        let want = f["sha256"].as_str().unwrap_or("");
        let p = join(target, rel);
        let size = f["size"].as_u64().unwrap_or(0);
        let have = fs::metadata(&p).map(|m| m.len() == size).unwrap_or(false)
            && file_sha(&p).as_deref() == Some(want);
        if !have {
            let mut data = Vec::with_capacity(size as usize);
            for c in f["chunks"].as_array().into_iter().flatten() {
                if cancel.load(Ordering::SeqCst) {
                    return Err(CANCELLED.into());
                }
                let c = c.as_str().unwrap_or("");
                let blob = backend.get(c).map_err(|e| e.msg)?;
                data.extend(ring.open_any(c, &blob).map_err(|e| format!("{rel}: {e}"))?);
            }
            if sha256_hex(&data) != want {
                return Err(format!(
                    "{rel}: the restored file does not match its checksum"
                ));
            }
            write_atomic(&p, &data).map_err(|e| e.to_string())?;
        }
        pr.files_done += 1;
        pr.bytes_done += size;
        progress(&pr);
    }
    Ok(pr.files_done)
}

/// Files of the data folder a backup would take (what a restore would replace).
pub fn data_files(home: &Path) -> Vec<String> {
    let mut out = Vec::new();
    fn walk(root: &Path, dir: &Path, out: &mut Vec<String>) {
        let Ok(rd) = fs::read_dir(dir) else { return };
        for e in rd.flatten() {
            let p = e.path();
            let Ok(rel) = p.strip_prefix(root) else {
                continue;
            };
            let rel = rel
                .components()
                .map(|c| c.as_os_str().to_string_lossy())
                .collect::<Vec<_>>()
                .join("/");
            if backup::skipped(&rel) {
                continue;
            }
            match e.file_type() {
                Ok(t) if t.is_dir() => walk(root, &p, out),
                Ok(t) if t.is_file() => out.push(rel),
                _ => {}
            }
        }
    }
    walk(home, home, &mut out);
    out.sort();
    out
}

/// The staging folder of a snapshot.
pub fn stage_dir(home: &Path, snapshot_path: &str) -> PathBuf {
    let name = snapshot_path.rsplit('/').next().unwrap_or("snapshot");
    super::dir(home).join("restore").join(name)
}

/// What the owner asked for.
pub struct Request<'a> {
    pub snapshot_path: &'a str,
    /// the owner confirmed replacing the data that is there
    pub overwrite: bool,
    /// tests: fail as if a file were held (Windows, antivirus) after this many moves
    pub fail_after_moves: Option<usize>,
}

// ----------------------------------------------------------------- journal --
//
// Moving the files in is not one step: files go aside one by one, then in one by one, and on
// Windows a held file can stop it half way (or the PC can crash). `relay/restore.journal`
// says what was done, one JSON line per step, written before the step's effect is relied on:
//   {"start": {stage, aside, keyring_copy, had_keyring, relay_was_on, snapshot}}
//   {"aside": rel}   a file of the old library is moved to `aside`
//   {"in": rel}      a restored file is moved from `stage` into the data folder
// A step's line is written before its move, so a crash between the two leaves a line whose
// move did not happen: resume and rollback look at where the file really is.
// While it exists the relay does nothing (`unfinished`), Settings offers "Finish the restore"
// ([`resume`]) or "Undo the restore" ([`rollback`]), and the journal goes only when one of
// them completed.

pub fn journal_path(home: &Path) -> PathBuf {
    super::dir(home).join("restore.journal")
}

/// A restore stopped while moving files (crash, a held file): the relay must stay off.
pub fn unfinished(home: &Path) -> bool {
    journal_path(home).exists()
}

fn journal_add(home: &Path, line: &Value) -> Result<(), String> {
    use std::io::Write;
    let mut f = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(journal_path(home))
        .map_err(|e| e.to_string())?;
    writeln!(f, "{line}")
        .and_then(|_| f.sync_all())
        .map_err(|e| e.to_string())
}

struct Journal {
    start: Value,
    aside: Vec<String>,
    moved_in: Vec<String>,
}

fn journal_read(home: &Path) -> Option<Journal> {
    let text = fs::read_to_string(journal_path(home)).ok()?;
    let mut j = Journal {
        start: Value::Null,
        aside: Vec::new(),
        moved_in: Vec::new(),
    };
    for line in text.lines() {
        // a torn last line (crash mid-write) is ignored: its step did not happen yet
        let Ok(v) = serde_json::from_str::<Value>(line) else {
            continue;
        };
        if v["start"].is_object() {
            j.start = v["start"].clone();
        } else if let Some(r) = v["aside"].as_str() {
            j.aside.push(r.to_string());
        } else if let Some(r) = v["in"].as_str() {
            j.moved_in.push(r.to_string());
        }
    }
    j.start.is_object().then_some(j)
}

fn mv(from: &Path, to: &Path) -> Result<(), String> {
    if let Some(d) = to.parent() {
        fs::create_dir_all(d).map_err(|e| e.to_string())?;
    }
    fs::rename(from, to).map_err(|e| format!("{}: {e}", from.display()))
}

/// Move the old library aside and the staged files in, logging each step. Picks up where a
/// journal left off (files already moved are not there any more).
fn move_all(home: &Path, j: &Journal, fail_after: Option<usize>) -> Result<usize, String> {
    let stage = PathBuf::from(j.start["stage"].as_str().unwrap_or(""));
    let aside = PathBuf::from(j.start["aside"].as_str().unwrap_or(""));
    let staged = data_files(&stage);
    let mut moves = 0;
    let step = |moves: &mut usize| -> Result<(), String> {
        *moves += 1;
        if fail_after.is_some_and(|n| *moves > n) {
            return Err("i18n:ui.restore.err.held".into());
        }
        Ok(())
    };
    // the old library: every file a backup would take that is not a restored one
    for rel in data_files(home) {
        if j.moved_in.contains(&rel) {
            continue;
        }
        step(&mut moves)?;
        journal_add(home, &json!({ "aside": rel }))?;
        mv(&join(home, &rel), &join(&aside, &rel))?;
    }
    for rel in &staged {
        step(&mut moves)?;
        journal_add(home, &json!({ "in": rel }))?;
        mv(&join(&stage, rel), &join(home, rel))?;
    }
    Ok(staged.len() + j.moved_in.len())
}

/// The end of a restore (fresh or resumed): the relay's local state starts afresh, with the
/// retired keys already closed (§2.4) and this PC asking to be the main one (§1.1).
fn finish(home: &Path, j: &Journal) -> Result<(), String> {
    for f in ["state.json", "backup_index.json", "lww.json"] {
        let _ = fs::remove_file(super::dir(home).join(f));
    }
    if let Ok(Some(ring)) = crypto::load(home) {
        let st = super::State {
            closed_keys: ring.old.iter().map(|o| o.key.id_hex()).collect(),
            ..Default::default()
        };
        st.save(home).map_err(|e| e.to_string())?;
    }
    super::brain::ask_take_over(home);
    if let Some(stage) = j.start["stage"].as_str() {
        let _ = fs::remove_dir_all(stage);
    }
    let _ = fs::remove_dir_all(super::dir(home).join("restore"));
    fs::remove_file(journal_path(home)).map_err(|e| e.to_string())
}

/// Restore a snapshot into the data folder `home` and make this PC the brain with the
/// restored keys: fetch into staging (nothing in the data folder changes yet), then, under
/// the journal: install the keyring (the old one kept), move the data that is there aside
/// (only with `overwrite`), move the staged files in, start the relay's state afresh.
/// Returns the number of files. After an error once moving started, [`unfinished`] is true.
pub fn run(
    home: &Path,
    backend: &dyn Backend,
    rk: &phrase::RingAndKek,
    req: &Request,
    progress: &dyn Fn(&Progress),
    cancel: &AtomicBool,
) -> Result<usize, String> {
    if unfinished(home) {
        return Err("i18n:ui.restore.err.unfinished".into());
    }
    let existing = data_files(home);
    if !existing.is_empty() && !req.overwrite {
        return Err(NOT_EMPTY.into());
    }
    let snaps = backup::snapshots(backend, &rk.ring).map_err(|e| e.msg)?;
    let (_, m) = snaps
        .iter()
        .find(|(p, _)| p == req.snapshot_path)
        .ok_or("i18n:ui.restore.err.gone")?;
    let stage = stage_dir(home, req.snapshot_path);
    // another snapshot's half-done staging is not needed any more
    if let Ok(rd) = fs::read_dir(super::dir(home).join("restore")) {
        for e in rd.flatten() {
            if e.path() != stage {
                let _ = fs::remove_dir_all(e.path());
            }
        }
    }
    let n = fetch_files(backend, &rk.ring, m, &stage, progress, cancel)?;
    if cancel.load(Ordering::SeqCst) {
        return Err(CANCELLED.into());
    }
    // from here the data folder changes: every step is in the journal
    let aside = super::dir(home).join(format!("before-restore-{}", now_ms()));
    let had_keyring = crypto::keyring_path(home).exists();
    let relay_was_on = super::enabled(home);
    // where the keyring that is there will be kept: in the journal before it is replaced, so
    // an Undo after a crash at any point finds it
    let keep = crypto::keep_path(home);
    journal_add(
        home,
        &json!({"start": {"stage": stage.to_string_lossy(), "aside": aside.to_string_lossy(),
            "had_keyring": had_keyring,
            "keyring_copy": keep.as_ref().map(|c| c.to_string_lossy().to_string()),
            "relay_was_on": relay_was_on, "snapshot": m["date"]}}),
    )?;
    crypto::install(home, &rk.ring, &rk.kek, keep.as_deref())?;
    let j = journal_read(home).ok_or("the restore journal cannot be read")?;
    move_all(home, &j, req.fail_after_moves)?;
    finish(home, &j)?;
    super::super::store::log(
        home,
        &format!(
            "relay: restored {n} files from the backup of {}",
            m["date"].as_str().unwrap_or("?")
        ),
    );
    Ok(n)
}

/// Finish a restore the journal says was stopped while moving files.
pub fn resume(home: &Path) -> Result<usize, String> {
    let j = journal_read(home).ok_or("i18n:ui.restore.err.no_journal")?;
    let n = move_all(home, &j, None)?;
    finish(home, &j)?;
    super::super::store::log(home, "relay: an unfinished restore was finished");
    Ok(n)
}

/// Undo a restore the journal says was stopped while moving files: restored files go back to
/// staging, the old library comes back, the old keyring too. Returns whether the relay was on
/// before the restore (the caller turns it back on).
pub fn rollback(home: &Path) -> Result<bool, String> {
    let j = journal_read(home).ok_or("i18n:ui.restore.err.no_journal")?;
    let stage = PathBuf::from(j.start["stage"].as_str().unwrap_or(""));
    let aside = PathBuf::from(j.start["aside"].as_str().unwrap_or(""));
    for rel in j.moved_in.iter().rev() {
        let from = join(home, rel);
        if from.exists() {
            mv(&from, &join(&stage, rel))?;
        }
    }
    for rel in j.aside.iter().rev() {
        let from = join(&aside, rel);
        if from.exists() {
            mv(&from, &join(home, rel))?;
        }
    }
    let kr = crypto::keyring_path(home);
    match j.start["keyring_copy"].as_str() {
        // (already put back when an earlier undo stopped half way)
        Some(copy) if Path::new(copy).exists() => {
            fs::copy(copy, &kr).map_err(|e| e.to_string())?;
            let _ = fs::remove_file(copy);
        }
        Some(_) => {}
        None if j.start["had_keyring"] != json!(true) => {
            let _ = fs::remove_file(&kr);
        }
        None => {}
    }
    let _ = fs::remove_dir_all(&aside);
    fs::remove_file(journal_path(home)).map_err(|e| e.to_string())?;
    super::super::store::log(home, "relay: an unfinished restore was undone");
    Ok(j.start["relay_was_on"] == json!(true))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paths_from_a_backup_are_checked() {
        for bad in ["", "../x", "a/../b", "/a", "a//b", "C:/x", "a\\b"] {
            assert!(!safe_rel(bad), "{bad}");
        }
        assert!(safe_rel("media/2026-12-01/note-x.json"));
    }
}
