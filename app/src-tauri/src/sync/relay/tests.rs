//! Two simulated phones and the main PC over the `folder` backend (docs/RELAY.md):
//! phone data lands in the same inbox files as LAN sync, re-delivery changes nothing,
//! the PC publishes its episode, the backup restores, and nothing readable reaches the relay.

use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use super::super::store::{now_ms, save_devices, utc_date};
use super::super::Shared;
use super::backend::{Backend, FolderBackend};
use super::crypto::{self, Key};
use super::edits::hlc;
use super::*;

const A: &str = "android-00000000000000aa";
const B: &str = "android-00000000000000bb";
const EPISODE_TEXT: &str = "Marker-Episode-Lighthouse at dawn";
const NOTE_TEXT: &str = "Marker-Note remember the blue kettle";
const APP_LABEL: &str = "Marker-App-Gramophone";
const PACKAGE: &str = "com.markerapp.gramophone";

fn tmp(tag: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("ps-relay-{tag}-{}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(&d).unwrap();
    d
}

/// A PC data folder with two paired phones, a to-do and one built episode.
fn pc_home(tag: &str, day: &str) -> PathBuf {
    let h = tmp(tag);
    save_devices(
        &h,
        &[
            json!({"device_id": A, "name": "Phone A", "token_sha256": "x"}),
            json!({"device_id": B, "name": "Phone B", "token_sha256": "y"}),
        ],
    )
    .unwrap();
    let eps = h.join("episodes");
    fs::create_dir_all(&eps).unwrap();
    fs::write(
        eps.join("index.json"),
        json!({"episodes": [{"id": day, "story_date": day, "title": EPISODE_TEXT, "part": 1}]})
            .to_string(),
    )
    .unwrap();
    fs::write(
        eps.join(format!("{day}.json")),
        json!({"story_date": day, "title": EPISODE_TEXT, "acts": [{"text": EPISODE_TEXT}], "photos": []}).to_string(),
    )
    .unwrap();
    fs::write(
        h.join("todos.json"),
        json!({"v":1,"todos":[{"id":"td-aaaa","text":"Marker-Todo buy stamps","status":"open","updated_ms": now_ms() - 3_600_000}]}).to_string(),
    )
    .unwrap();
    fs::write(
        h.join("pipestory.duckdb"),
        b"DUCK fake database with Marker-Episode-Lighthouse",
    )
    .unwrap();
    h
}

/// What a phone does: seal one outbox document into `outbox/<its dir>/<random>`.
fn phone_upload(b: &dyn Backend, k: &Key, dev: &str, doc: &Value) -> String {
    let p = format!(
        "outbox/{}/{}",
        k.device_dir(dev),
        crypto::hex(&crypto::random_bytes::<16>())
    );
    b.put(&p, &k.seal(&p, doc.to_string().as_bytes())).unwrap();
    p
}

fn opts() -> CycleOpts<'static> {
    CycleOpts {
        paused: false,
        backup: BackupWhen::Never,
        db_copy: None,
    }
}

fn read_published(b: &dyn Backend, k: &Key, label: &str) -> Value {
    let p = publish::path(k, label);
    serde_json::from_slice(&k.open(&p, &b.get(&p).unwrap()).unwrap()).unwrap()
}

fn usage_lines(h: &Path, dev: &str) -> usize {
    let dir = h.join("inbox").join("android").join(dev);
    fs::read_dir(&dir)
        .map(|r| {
            r.flatten()
                .filter(|e| e.file_name().to_string_lossy().starts_with("usage-"))
                .map(|e| fs::read_to_string(e.path()).unwrap().lines().count())
                .sum()
        })
        .unwrap_or(0)
}

#[test]
fn two_phones_and_the_pc_over_a_folder() {
    let now = now_ms();
    let day = utc_date(now);
    let h = pc_home("e2e", &day);
    let relay = tmp("e2e-relay");
    let b = FolderBackend::new(&relay);
    let k = crypto::load_or_create(&h).unwrap();
    let sh = Shared::local(h.clone(), None);

    let usage = json!({"path": "/v1/usage", "body": {"batch_id": "b1b1", "events": [
        {"id": "e1", "package": PACKAGE, "label": APP_LABEL, "start_ms": now - 600_000, "end_ms": now - 300_000},
        {"id": "e2", "package": PACKAGE, "label": APP_LABEL, "start_ms": now - 200_000, "end_ms": now - 100_000}
    ]}});
    let note = json!({"path": "/v1/notes", "body": {"note_id": "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0",
        "kind": "text", "story_date": day, "recorded_utc": "2026-12-16T08:00:00Z", "text": NOTE_TEXT}});
    // Health Connect (on in the PC's settings): sleep and steps, the same call as over LAN
    fs::write(h.join("pipestory.toml"), "[health]\nphone = true\n").unwrap();
    let start = now - 9 * 3600 * 1000;
    let health = json!({"path": "/v1/health", "body": {"batch_id": "a1a1",
        "sleep": [{"id": "aa01", "start_ms": start, "end_ms": start + 6 * 3600 * 1000}],
        "steps": [{"id": "bb01", "start_ms": start, "end_ms": start + 3600 * 1000, "count": 2000}]}});
    phone_upload(
        &b,
        &k,
        A,
        &json!({"v": 1, "device_id": A, "created_ms": now, "calls": [usage, note, health], "edits": [
            {"op": "todo.status", "target": "td-aaaa", "value": "done", "device": A, "hlc": hlc(now - 2_000, 0, A)}
        ]}),
    );
    phone_upload(
        &b,
        &k,
        B,
        &json!({"v": 1, "device_id": B, "created_ms": now, "calls": [
            {"path": "/v1/pair", "body": {}}
        ], "edits": [
            {"op": "todo.status", "target": "td-aaaa", "value": "open", "device": B, "hlc": hlc(now - 1_000, 0, B)},
            {"op": "bet.side", "target": day, "value": "agree", "device": B, "hlc": hlc(now - 1_000, 1, B)},
            {"op": "nonsense", "target": "x", "value": 1, "device": B, "hlc": hlc(now - 1_000, 2, B)}
        ]}),
    );

    let rep = cycle(&sh, &b, &k, &opts()).unwrap();
    assert_eq!(rep.outbox.blobs, 2);
    assert_eq!(rep.outbox.calls, 3);
    let hf = h
        .join("inbox/android")
        .join(A)
        .join(format!("health-{}.jsonl", utc_date(start)));
    assert_eq!(fs::read_to_string(&hf).unwrap().lines().count(), 2);
    assert_eq!(
        rep.outbox.refused_calls, 1,
        "only uploads may come through the relay"
    );
    assert_eq!(rep.outbox.bad_events, 1);
    assert_eq!(rep.edits.applied, 3);
    // phone data: the same files LAN sync writes
    assert_eq!(usage_lines(&h, A), 2);
    let notes: Vec<_> = fs::read_dir(h.join("media").join(&day))
        .unwrap()
        .flatten()
        .filter(|e| e.file_name().to_string_lossy().starts_with("note-"))
        .collect();
    assert_eq!(notes.len(), 1);
    let n: Value = serde_json::from_slice(&fs::read(notes[0].path()).unwrap()).unwrap();
    assert_eq!(n["text"], NOTE_TEXT);
    assert_eq!(n["device_id"], A);
    // edits in HLC order: B's later "open" wins
    assert_eq!(super::super::todos::list(&h)["todos"][0]["status"], "open");
    assert_eq!(super::super::feedback::list(&h)["sides"][&day], "agree");
    // applied blobs are acknowledged by deleting them
    assert!(b.list("outbox/").unwrap().is_empty());

    // published: the manifest names the episode; the phone opens it
    let m = read_published(&b, &k, "manifest");
    assert_eq!(m["key_id"], k.id_hex());
    assert!(m["entries"][format!("episode/{day}")].is_object());
    assert_eq!(
        read_published(&b, &k, &format!("episode/{day}"))["title"],
        EPISODE_TEXT
    );
    assert_eq!(read_published(&b, &k, "ready")["episode_id"], day);
    assert_eq!(
        read_published(&b, &k, "todos")["todos"][0]["status"],
        "open"
    );

    // nothing changed: nothing uploaded again
    let rep = cycle(&sh, &b, &k, &opts()).unwrap();
    assert_eq!(
        (rep.publish.uploaded, rep.publish.ready_changed),
        (0, false)
    );

    // re-delivery: the same batch under a new name, a damaged blob, a blob of an unknown phone
    phone_upload(
        &b,
        &k,
        A,
        &json!({"v": 1, "device_id": A, "created_ms": now, "calls": [usage, note], "edits": []}),
    );
    let bad = phone_upload(
        &b,
        &k,
        A,
        &json!({"v": 1, "device_id": A, "calls": [], "edits": []}),
    );
    let mut bytes = fs::read(bad.split('/').fold(relay.clone(), |p, s| p.join(s))).unwrap();
    let last = bytes.len() - 1;
    bytes[last] ^= 1;
    b.put(&bad, &bytes).unwrap();
    let stranger = phone_upload(
        &b,
        &k,
        "android-00000000000000cc",
        &json!({"v": 1, "device_id": "android-00000000000000cc", "calls": [usage], "edits": []}),
    );
    let rep = cycle(&sh, &b, &k, &opts()).unwrap();
    assert_eq!(rep.outbox.duplicates, 2, "batch and note seen before");
    assert_eq!(rep.outbox.bad_blobs, 1);
    assert_eq!(usage_lines(&h, A), 2, "no doubled screen time");
    // the damaged one is not retried; the unknown phone's waits for pairing
    let left: Vec<String> = b
        .list("outbox/")
        .unwrap()
        .into_iter()
        .map(|e| e.path)
        .collect();
    assert_eq!(left.len(), 2);
    assert!(left.contains(&stranger));
    let rep = cycle(&sh, &b, &k, &opts()).unwrap();
    assert_eq!(rep.outbox.bad_blobs, 0);
    assert!(State::load(&h).bad.contains(&bad));

    // paused: edits still apply, but no episode is published and no backup is made
    fs::write(
        h.join("episodes").join(format!("{day}.json")),
        json!({"title": "changed"}).to_string(),
    )
    .unwrap();
    let paused = CycleOpts {
        paused: true,
        backup: BackupWhen::Now,
        db_copy: None,
    };
    let rep = cycle(&sh, &b, &k, &paused).unwrap();
    assert!(rep.backup.is_none());
    assert_eq!(
        read_published(&b, &k, &format!("episode/{day}"))["title"],
        EPISODE_TEXT
    );
}

#[test]
fn backup_restores_and_keeps_secrets_out() {
    let day = utc_date(now_ms());
    let h = pc_home("bk", &day);
    fs::create_dir_all(h.join("logs")).unwrap();
    fs::write(h.join("logs").join("app.log"), "log").unwrap();
    fs::create_dir_all(h.join("media").join(&day)).unwrap();
    // a file bigger than one chunk
    let big: Vec<u8> = (0..(backup::CHUNK + 1000))
        .map(|i| (i % 251) as u8)
        .collect();
    fs::write(h.join("media").join(&day).join("big.bin"), &big).unwrap();
    let relay = tmp("bk-relay");
    let b = FolderBackend::new(&relay);
    let k = crypto::load_or_create(&h).unwrap();
    let r = backup::run(&h, &b, &k, "pc-1", None).unwrap();
    assert!(r.files >= 5 && r.uploaded_chunks >= 6, "{r:?}");
    // the second run uploads nothing new
    let r2 = backup::run(&h, &b, &k, "pc-1", None).unwrap();
    assert_eq!(r2.uploaded_chunks, 0);
    assert_eq!(r2.kept_snapshots, 1);

    let target = tmp("bk-restore");
    let n = backup::restore(&b, &k, None, &target).unwrap();
    assert_eq!(n, r.files);
    assert_eq!(
        fs::read(target.join("media").join(&day).join("big.bin")).unwrap(),
        big
    );
    assert!(target.join("pipestory.duckdb").exists());
    assert!(!target.join("relay").exists(), "the key is never backed up");
    assert!(!target.join("logs").exists());
    assert!(!target.join("sync").exists());

    // a damaged chunk stops the restore
    let c = b.list("backup/c/").unwrap()[0].path.clone();
    b.put(&c, b"PSR1garbage-garbage-garbage-garbage-garbage-garbage")
        .unwrap();
    assert!(backup::restore(&b, &k, None, &tmp("bk-restore2")).is_err());
}

/// A folder relay whose downloads of one path fail (a timeout, a 5xx, a stale Drive id).
struct FailingGet {
    inner: FolderBackend,
    fail: std::sync::Mutex<Option<String>>,
}

impl Backend for FailingGet {
    fn list(&self, prefix: &str) -> Result<Vec<backend::Entry>, backend::BackendError> {
        self.inner.list(prefix)
    }
    fn get(&self, path: &str) -> Result<Vec<u8>, backend::BackendError> {
        if self.fail.lock().unwrap().as_deref() == Some(path) {
            return Err(backend::BackendError::new(
                backend::ErrorKind::Offline,
                "timed out",
            ));
        }
        self.inner.get(path)
    }
    fn put(&self, path: &str, bytes: &[u8]) -> Result<(), backend::BackendError> {
        self.inner.put(path, bytes)
    }
    fn delete(&self, path: &str) -> Result<(), backend::BackendError> {
        self.inner.delete(path)
    }
}

/// Chunk clean-up never works from a partial view: when one kept snapshot cannot be read,
/// no chunk is deleted (it may be that snapshot's); the next good run cleans up.
#[test]
fn backup_keeps_chunks_when_a_snapshot_is_unreadable() {
    let day = utc_date(now_ms());
    let h = pc_home("bk-gc", &day);
    fs::create_dir_all(h.join("media").join(&day)).unwrap();
    let f = h.join("media").join(&day).join("a.bin");
    fs::write(&f, b"first version of the file").unwrap();
    let relay = tmp("bk-gc-relay");
    let b = FailingGet {
        inner: FolderBackend::new(&relay),
        fail: std::sync::Mutex::new(None),
    };
    let k = crypto::load_or_create(&h).unwrap();
    backup::run(&h, &b, &k, "pc-1", None).unwrap();
    // yesterday's snapshot: today's manifest under yesterday's date
    let yesterday = utc_date(now_ms() - 86_400_000);
    let today_path = backup::snapshot_path(&k, &day);
    let mut m: Value =
        serde_json::from_slice(&k.open(&today_path, &b.get(&today_path).unwrap()).unwrap())
            .unwrap();
    m["date"] = json!(yesterday);
    m["created_ms"] = json!(now_ms() - 86_400_000);
    let yp = backup::snapshot_path(&k, &yesterday);
    b.put(&yp, &k.seal(&yp, m.to_string().as_bytes())).unwrap();
    // only yesterday's snapshot will use the old version's chunk
    fs::write(&f, b"second version of the file").unwrap();
    let before: Vec<String> = b
        .list("backup/c/")
        .unwrap()
        .into_iter()
        .map(|e| e.path)
        .collect();
    let orphan = format!("backup/c/{}", k.name("orphan"));
    b.put(&orphan, &k.seal(&orphan, b"unused")).unwrap();

    *b.fail.lock().unwrap() = Some(yp.clone());
    let r = backup::run(&h, &b, &k, "pc-1", None).unwrap();
    assert_eq!(r.unreadable_snapshots, 1);
    assert_eq!(r.deleted_chunks, 0, "{r:?}");
    let after: Vec<String> = b
        .list("backup/c/")
        .unwrap()
        .into_iter()
        .map(|e| e.path)
        .collect();
    for c in &before {
        assert!(
            after.contains(c),
            "chunk {c} of a kept snapshot was deleted"
        );
    }
    assert!(after.contains(&orphan));

    // the next run sees everything: the orphan goes, yesterday's chunks stay
    *b.fail.lock().unwrap() = None;
    let r = backup::run(&h, &b, &k, "pc-1", None).unwrap();
    assert_eq!((r.unreadable_snapshots, r.deleted_chunks), (0, 1), "{r:?}");
    let after: Vec<String> = b
        .list("backup/c/")
        .unwrap()
        .into_iter()
        .map(|e| e.path)
        .collect();
    assert!(!after.contains(&orphan));
    for c in &before {
        assert!(after.contains(c));
    }
    let target = tmp("bk-gc-restore");
    backup::restore(&b, &k, Some(&yesterday), &target).unwrap();
    assert_eq!(
        fs::read(target.join("media").join(&day).join("a.bin")).unwrap(),
        b"first version of the file"
    );
}

/// RELAY.md §11: every byte the PC writes to the relay (a full cycle with phone data,
/// publishing and a backup) is scanned for plaintext it knows; none may be found.
#[test]
fn relay_privacy() {
    let now = now_ms();
    let day = utc_date(now);
    let h = pc_home("priv", &day);
    let relay = tmp("priv-relay");
    let b = FolderBackend::new(&relay);
    let k = crypto::load_or_create(&h).unwrap();
    let sh = Shared::local(h.clone(), None);
    phone_upload(
        &b,
        &k,
        A,
        &json!({"v": 1, "device_id": A, "created_ms": now, "calls": [
            {"path": "/v1/usage", "body": {"batch_id": "b2b2", "events": [
                {"id": "e3", "package": PACKAGE, "label": APP_LABEL, "start_ms": now - 600_000, "end_ms": now - 300_000}]}},
            {"path": "/v1/notes", "body": {"note_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "kind": "text",
                "story_date": day, "recorded_utc": "2026-12-16T08:00:00Z", "text": NOTE_TEXT}}
        ], "edits": [{"op": "bet.side", "target": day, "value": "agree", "device": A, "hlc": hlc(now, 0, A)}]}),
    );
    let o = CycleOpts {
        paused: false,
        backup: BackupWhen::Now,
        db_copy: None,
    };
    let rep = cycle(&sh, &b, &k, &o).unwrap();
    assert!(rep.backup.is_some() && rep.publish.uploaded > 3);
    // the data did reach the PC (so the markers were really in play)
    assert_eq!(usage_lines(&h, A), 1);

    let markers: Vec<String> = vec![
        EPISODE_TEXT.into(),
        "Lighthouse".into(),
        NOTE_TEXT.into(),
        "blue kettle".into(),
        APP_LABEL.into(),
        "Gramophone".into(),
        PACKAGE.into(),
        "Marker-Todo".into(),
        A.into(),
        "00000000000000aa".into(),
        day.clone(),
        "story_date".into(),
        "DUCK".into(),
        "episode".into(),
        "\"title\":".into(),
    ];
    // markers are ≥ 4 bytes: shorter ones turn up in random ciphertext by chance
    let mut files = Vec::new();
    fn walk(d: &Path, out: &mut Vec<PathBuf>) {
        for e in fs::read_dir(d).unwrap().flatten() {
            if e.path().is_dir() {
                walk(&e.path(), out);
            } else {
                out.push(e.path());
            }
        }
    }
    walk(&relay, &mut files);
    assert!(files.len() > 8, "{}", files.len());
    for f in &files {
        let rel = f
            .strip_prefix(&relay)
            .unwrap()
            .to_string_lossy()
            .to_string();
        let bytes = fs::read(f).unwrap();
        assert_eq!(&bytes[..4], crypto::MAGIC, "{rel} is not a sealed blob");
        for m in &markers {
            let hay = [bytes.as_slice(), rel.as_bytes()];
            for x in hay {
                assert!(
                    !x.windows(m.len()).any(|w| w == m.as_bytes()),
                    "{m:?} found in {rel}"
                );
            }
        }
    }
}
