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
    Ok(backup::snapshots(backend, ring)
        .map_err(|e| e.msg)?
        .into_iter()
        .map(|(p, m)| {
            let files = m["files"].as_array().map(Vec::len).unwrap_or(0);
            let bytes: u64 = m["files"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|f| f["size"].as_u64())
                .sum();
            json!({"path": p, "date": m["date"], "created_ms": m["created_ms"], "files": files, "bytes": bytes})
        })
        .collect())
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
}

/// Restore a snapshot into the data folder `home` and make this PC the brain with the
/// restored keys: fetch into staging, move the data that is there aside (only with
/// `overwrite`), move the staged files in, install the keyring (wrapped again with this
/// PC's protection, the phrase's KEK kept for later rotations), start the relay's state
/// afresh. Returns the number of files.
pub fn run(
    home: &Path,
    backend: &dyn Backend,
    rk: &phrase::RingAndKek,
    req: &Request,
    progress: &dyn Fn(&Progress),
    cancel: &AtomicBool,
) -> Result<usize, String> {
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
    // the data that is there goes aside (kept, never deleted)
    if !existing.is_empty() {
        let aside = super::dir(home).join(format!("before-restore-{}", now_ms()));
        for rel in &existing {
            let (from, to) = (join(home, rel), join(&aside, rel));
            if let Some(d) = to.parent() {
                fs::create_dir_all(d).map_err(|e| e.to_string())?;
            }
            fs::rename(&from, &to).map_err(|e| format!("{rel}: {e}"))?;
        }
    }
    let mut moved = Vec::new();
    for rel in data_files(&stage) {
        let (from, to) = (join(&stage, &rel), join(home, &rel));
        if let Some(d) = to.parent() {
            fs::create_dir_all(d).map_err(|e| e.to_string())?;
        }
        fs::rename(&from, &to).map_err(|e| format!("{rel}: {e}"))?;
        moved.push(rel);
    }
    let _ = fs::remove_dir_all(super::dir(home).join("restore"));
    // this PC is the brain now: the restored keys, a fresh relay state
    crypto::install(home, &rk.ring, &rk.kek)?;
    for f in ["state.json", "backup_index.json", "lww.json"] {
        let _ = fs::remove_file(super::dir(home).join(f));
    }
    super::super::store::log(
        home,
        &format!(
            "relay: restored {n} files from the backup of {}",
            m["date"].as_str().unwrap_or("?")
        ),
    );
    Ok(n)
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
