//! Daily backup of the data folder into the relay (docs/RELAY.md §7): content-addressed,
//! sealed chunks of ≤ 4 MiB, one manifest per day, 7 daily + 4 weekly snapshots kept.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use super::super::sha256_hex;
use super::super::store::{now_ms, read_json, utc_date, write_json};
use super::backend::{Backend, BackendError, ErrorKind};
use super::crypto::Key;

pub const CHUNK: usize = 4 * 1024 * 1024;
pub const KEEP_DAYS: usize = 7;
pub const KEEP_WEEKS: usize = 4;
/// Files read while the app holds the build lock (copied first, then backed up from the copy).
pub const DB_FILES: [&str; 2] = ["pipestory.duckdb", "pipestory.duckdb.wal"];

/// Copies the database files into a folder and lists `(relative path, copy)`.
pub type DbCopy = dyn Fn(&Path) -> Vec<(String, PathBuf)>;

/// Top-level folders never backed up: logs, the relay key, the Google sign-in, LAN pairing.
const SKIP_DIRS: [&str; 4] = ["logs", "relay", "google", "sync"];

pub fn skipped(rel: &str) -> bool {
    let top = rel.split('/').next().unwrap_or("");
    SKIP_DIRS.contains(&top)
        || rel.starts_with("stats/phone/")
        || [".tmp", ".lock", ".part"].iter().any(|s| rel.ends_with(s))
}

fn chunk_path(key: &Key, plain: &[u8]) -> String {
    format!(
        "backup/c/{}",
        key.name(&format!("chunk:{}", sha256_hex(plain)))
    )
}

pub fn snapshot_path(key: &Key, date: &str) -> String {
    format!("backup/s/{}", key.name(&format!("snap:{date}")))
}

fn index_path(home: &Path) -> PathBuf {
    home.join("relay").join("backup_index.json")
}

fn walk(root: &Path, dir: &Path, out: &mut Vec<(String, PathBuf)>) {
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
        if skipped(&rel) {
            continue;
        }
        match e.file_type() {
            Ok(t) if t.is_dir() => walk(root, &p, out),
            Ok(t) if t.is_file() => out.push((rel, p)),
            _ => {} // symlinks are not followed
        }
    }
}

fn mtime_ms(md: &fs::Metadata) -> u64 {
    md.modified()
        .ok()
        .and_then(|m| m.duration_since(std::time::UNIX_EPOCH).ok())
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

#[derive(Debug, Default)]
pub struct Report {
    pub date: String,
    pub files: usize,
    pub bytes: u64,
    pub uploaded_chunks: usize,
    pub kept_snapshots: usize,
    pub deleted_snapshots: usize,
    pub deleted_chunks: usize,
    /// Snapshot manifests that could not be read this run. When any is unreadable, no
    /// chunk is deleted (it may belong to that snapshot); the next run tries again.
    pub unreadable_snapshots: usize,
}

/// Back up `home`. `db_copy` copies the database files somewhere stable while no build
/// writes to them (the app holds its build lock); `None` reads them in place (tests).
pub fn run(
    home: &Path,
    backend: &dyn Backend,
    key: &Key,
    pc_id: &str,
    db_copy: Option<&DbCopy>,
) -> Result<Report, BackendError> {
    let now = now_ms();
    let date = utc_date(now);
    let mut files = Vec::new();
    walk(home, home, &mut files);
    // the database from its stable copy
    let tmp = home.join("relay").join("backup-db");
    if let Some(copy) = db_copy {
        files.retain(|(rel, _)| !DB_FILES.contains(&rel.as_str()));
        files.extend(copy(&tmp));
    }
    files.sort();
    let existing: BTreeSet<String> = backend
        .list("backup/c/")?
        .into_iter()
        .map(|e| e.path)
        .collect();
    let mut index: BTreeMap<String, Value> = read_json(&index_path(home))
        .and_then(|v| v.as_object().cloned())
        .map(|m| m.into_iter().collect())
        .unwrap_or_default();
    let mut rep = Report {
        date: date.clone(),
        ..Default::default()
    };
    let mut listed = Vec::new();
    for (rel, p) in &files {
        let Ok(md) = fs::metadata(p) else { continue };
        let (size, mtime) = (md.len(), mtime_ms(&md));
        let cached = index.get(rel).filter(|c| {
            c["size"].as_u64() == Some(size)
                && c["mtime_ms"].as_u64() == Some(mtime)
                && c["chunks"].as_array().is_some_and(|a| {
                    a.iter()
                        .all(|n| n.as_str().is_some_and(|n| existing.contains(n)))
                })
        });
        let entry = match cached {
            Some(c) => c.clone(),
            None => {
                let Ok(mut f) = fs::File::open(p) else {
                    continue;
                };
                let mut chunks = Vec::new();
                let mut whole = ring::digest::Context::new(&ring::digest::SHA256);
                let mut buf = vec![0u8; CHUNK];
                loop {
                    let mut n = 0;
                    while n < CHUNK {
                        match f.read(&mut buf[n..]) {
                            Ok(0) => break,
                            Ok(k) => n += k,
                            Err(e) => {
                                return Err(BackendError::new(
                                    ErrorKind::Other,
                                    format!("cannot read {rel}: {e}"),
                                ))
                            }
                        }
                    }
                    if n == 0 && !chunks.is_empty() {
                        break;
                    }
                    let part = &buf[..n];
                    whole.update(part);
                    let cp = chunk_path(key, part);
                    if !existing.contains(&cp) && !chunks.contains(&json!(cp)) {
                        backend.put(&cp, &key.seal(&cp, part))?;
                        rep.uploaded_chunks += 1;
                    }
                    chunks.push(json!(cp));
                    if n < CHUNK {
                        break;
                    }
                }
                let sha: String = whole
                    .finish()
                    .as_ref()
                    .iter()
                    .map(|b| format!("{b:02x}"))
                    .collect();
                json!({"size": size, "mtime_ms": mtime, "sha256": sha, "chunks": chunks})
            }
        };
        rep.files += 1;
        rep.bytes += size;
        let mut item = entry.clone();
        item["path"] = json!(rel);
        listed.push(item);
        index.insert(rel.clone(), entry);
    }
    let _ = fs::remove_dir_all(&tmp);
    index.retain(|k, _| files.iter().any(|(r, _)| r == k));
    let _ = write_json(
        &index_path(home),
        &Value::Object(index.into_iter().collect()),
    );
    let manifest = json!({
        "v": 1, "date": date, "created_ms": now, "pc_id": pc_id, "key_id": key.id_hex(),
        "files": listed,
    });
    let sp = snapshot_path(key, &date);
    backend.put(&sp, &key.seal(&sp, manifest.to_string().as_bytes()))?;
    prune(backend, key, &mut rep)?;
    Ok(rep)
}

/// Every snapshot manifest that opens: (relay path, manifest), newest first.
pub fn snapshots(backend: &dyn Backend, key: &Key) -> Result<Vec<(String, Value)>, BackendError> {
    Ok(read_snapshots(backend, key)?.0)
}

/// The manifests that open, newest first, and how many listed ones did not (a failed
/// download, another key, damage).
fn read_snapshots(
    backend: &dyn Backend,
    key: &Key,
) -> Result<(Vec<(String, Value)>, usize), BackendError> {
    let mut out = Vec::new();
    let mut unreadable = 0;
    for e in backend.list("backup/s/")? {
        let m = backend.get(&e.path).ok().and_then(|b| {
            key.open(&e.path, &b)
                .ok()
                .and_then(|p| serde_json::from_slice::<Value>(&p).ok())
        });
        match m {
            Some(m) => out.push((e.path, m)),
            None => unreadable += 1,
        }
    }
    out.sort_by(|a, b| b.1["created_ms"].as_u64().cmp(&a.1["created_ms"].as_u64()));
    Ok((out, unreadable))
}

fn days_of(date: &str) -> i64 {
    let ms = super::super::pause::parse_rfc3339_ms(&format!("{date}T00:00:00Z")).unwrap_or(0);
    (ms / 86_400_000) as i64
}

/// The snapshot dates to keep: the newest of each of the last 7 days that have one, and
/// the newest of each of the last 4 weeks (weeks start on Monday).
pub fn keep(dates: &[String]) -> BTreeSet<String> {
    let mut sorted: Vec<&String> = dates.iter().collect();
    sorted.sort();
    sorted.dedup();
    sorted.reverse();
    let mut keep: BTreeSet<String> = sorted
        .iter()
        .take(KEEP_DAYS)
        .map(|d| d.to_string())
        .collect();
    let mut weeks = BTreeSet::new();
    for d in sorted {
        // 1970-01-01 was a Thursday: +3 makes Monday the first day of a week
        let w = (days_of(d) + 3).div_euclid(7);
        if weeks.len() < KEEP_WEEKS && weeks.insert(w) {
            keep.insert(d.to_string());
        }
    }
    keep
}

fn prune(backend: &dyn Backend, key: &Key, rep: &mut Report) -> Result<(), BackendError> {
    let (snaps, unreadable) = read_snapshots(backend, key)?;
    rep.unreadable_snapshots = unreadable;
    let dates: Vec<String> = snaps
        .iter()
        .filter_map(|(_, m)| m["date"].as_str().map(str::to_string))
        .collect();
    let keep = keep(&dates);
    let mut used = BTreeSet::new();
    for (p, m) in &snaps {
        if keep.contains(m["date"].as_str().unwrap_or("")) {
            rep.kept_snapshots += 1;
            for f in m["files"].as_array().into_iter().flatten() {
                for c in f["chunks"].as_array().into_iter().flatten() {
                    if let Some(c) = c.as_str() {
                        used.insert(c.to_string());
                    }
                }
            }
        } else {
            backend.delete(p)?;
            rep.deleted_snapshots += 1;
        }
    }
    if unreadable > 0 {
        // never collect chunks from a partial view: they may belong to the unread snapshot
        return Ok(());
    }
    for e in backend.list("backup/c/")? {
        if !used.contains(&e.path) {
            backend.delete(&e.path)?;
            rep.deleted_chunks += 1;
        }
    }
    Ok(())
}

/// Restore a snapshot (`date`, or the newest) into the empty folder `target`. Every file is
/// checked against its SHA-256 before it is renamed into place. Returns the number of files.
pub fn restore(
    backend: &dyn Backend,
    key: &Key,
    date: Option<&str>,
    target: &Path,
) -> Result<usize, String> {
    let snaps = snapshots(backend, key).map_err(|e| e.msg)?;
    let (_, m) = snaps
        .iter()
        .find(|(_, m)| date.is_none_or(|d| m["date"].as_str() == Some(d)))
        .ok_or("no backup for that day")?;
    let mut n = 0;
    for f in m["files"].as_array().into_iter().flatten() {
        let rel = f["path"].as_str().unwrap_or("");
        if rel.is_empty()
            || rel
                .split('/')
                .any(|s| s.is_empty() || s == "." || s == "..")
        {
            return Err(format!("bad path in the backup: {rel:?}"));
        }
        let mut data = Vec::new();
        for c in f["chunks"].as_array().into_iter().flatten() {
            let c = c.as_str().unwrap_or("");
            let blob = backend.get(c).map_err(|e| e.msg)?;
            data.extend(key.open(c, &blob).map_err(|e| format!("{rel}: {e}"))?);
        }
        if f["sha256"].as_str() != Some(sha256_hex(&data).as_str()) {
            return Err(format!(
                "{rel}: the restored file does not match its checksum"
            ));
        }
        let p = rel.split('/').fold(target.to_path_buf(), |p, s| p.join(s));
        super::super::store::write_atomic(&p, &data).map_err(|e| e.to_string())?;
        n += 1;
    }
    Ok(n)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retention_keeps_7_days_and_4_weeks() {
        // 60 consecutive days, 2026-10-01 .. 2026-11-29
        let dates: Vec<String> = (0..60)
            .map(|i| {
                super::super::super::store::utc_date(
                    (days_of("2026-10-01") + i) as u64 * 86_400_000,
                )
            })
            .collect();
        let k = keep(&dates);
        for d in &dates[53..] {
            assert!(k.contains(d), "daily {d}");
        }
        // + the newest of the 4 newest weeks (two of them are already daily ones)
        assert!(
            k.len() <= KEEP_DAYS + KEEP_WEEKS && k.len() >= KEEP_DAYS + 2,
            "{k:?}"
        );
        assert!(!k.contains("2026-10-01"));
        // a Sunday is the newest day of its week
        assert!(k.contains("2026-11-22"), "{k:?}");
        assert!(k.contains("2026-11-15"), "{k:?}");
    }

    #[test]
    fn skipped_paths() {
        for s in [
            "logs/app.log",
            "relay/keyring.json",
            "google/account.json",
            "sync/key.der",
            "stats/phone/index.json",
            "a.tmp",
            "media/x.part",
        ] {
            assert!(skipped(s), "{s}");
        }
        for s in [
            "pipestory.duckdb",
            "media/2026-12-01/note-x.json",
            "stats/other.json",
            "pipestory.toml",
        ] {
            assert!(!skipped(s), "{s}");
        }
    }
}
