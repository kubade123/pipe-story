//! Files of the sync service in the data folder (docs/ANDROID_COMPANION.md §3):
//! `sync/state.json`, `sync/devices.json`, `sync/cert.der`, `sync/key.der`,
//! `logs/sync.log`, and the inboxes the pipeline reads.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

pub const DEFAULT_PORT: u16 = 47823;
const LOG_MAX: u64 = 1024 * 1024;
pub const MAX_RECENT_BATCHES: usize = 500;

pub fn sync_dir(home: &Path) -> PathBuf {
    home.join("sync")
}

pub fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

/// Days since 1970-01-01 -> (year, month, day) (Howard Hinnant's civil_from_days).
fn civil(days: i64) -> (i64, u32, u32) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if m <= 2 { y + 1 } else { y }, m, d)
}

/// `2026-11-27` (UTC) for epoch milliseconds.
pub fn utc_date(ms: u64) -> String {
    let (y, m, d) = civil((ms / 1000 / 86_400) as i64);
    format!("{y:04}-{m:02}-{d:02}")
}

/// `2026-11-27T13:05:09Z` for epoch milliseconds.
pub fn iso_utc(ms: u64) -> String {
    let s = ms / 1000;
    let t = s % 86_400;
    format!(
        "{}T{:02}:{:02}:{:02}Z",
        utc_date(ms),
        t / 3600,
        (t / 60) % 60,
        t % 60
    )
}

pub fn read_json(p: &Path) -> Option<Value> {
    let text = fs::read_to_string(p).ok()?;
    serde_json::from_str(&text).ok()
}

/// Write to a temp file, then rename: readers never see half a file.
pub fn write_atomic(p: &Path, bytes: &[u8]) -> std::io::Result<()> {
    if let Some(dir) = p.parent() {
        fs::create_dir_all(dir)?;
    }
    // `<name>.tmp` next to it: readers (the pipeline) ignore `*.tmp`
    let mut tmp_name = p.file_name().unwrap_or_default().to_os_string();
    tmp_name.push(".tmp");
    let tmp = p.with_file_name(tmp_name);
    {
        let mut f = fs::File::create(&tmp)?;
        f.write_all(bytes)?;
        f.sync_all()?;
    }
    fs::rename(&tmp, p)
}

pub fn write_json(p: &Path, v: &Value) -> std::io::Result<()> {
    let text = serde_json::to_string_pretty(v).unwrap_or_else(|_| "{}".into());
    write_atomic(p, text.as_bytes())
}

/// One line per event in `logs/sync.log`; never secrets or tokens.
pub fn log(home: &Path, msg: &str) {
    let p = home.join("logs").join("sync.log");
    let _ = fs::create_dir_all(p.parent().unwrap_or(home));
    if fs::metadata(&p).map(|m| m.len() > LOG_MAX).unwrap_or(false) {
        let _ = fs::rename(&p, p.with_extension("log.1"));
    }
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(&p) {
        let _ = writeln!(
            f,
            "{} {}",
            iso_utc(now_ms()),
            msg.replace(['\n', '\r'], " ")
        );
    }
}

// ------------------------------------------------------------------ state --

/// `sync/state.json`: whether the user turned the companion on, the port, the PC id.
pub fn load_state(home: &Path) -> Value {
    let mut v = read_json(&sync_dir(home).join("state.json")).unwrap_or_else(|| json!({}));
    if !v.is_object() {
        v = json!({});
    }
    if v.get("pc_id").and_then(Value::as_str).is_none() {
        v["pc_id"] = json!(format!("pc-{}", super::random_hex(8)));
        let _ = write_json(&sync_dir(home).join("state.json"), &v);
    }
    v
}

pub fn save_state(home: &Path, v: &Value) -> std::io::Result<()> {
    write_json(&sync_dir(home).join("state.json"), v)
}

pub fn enabled(home: &Path) -> bool {
    load_state(home)
        .get("enabled")
        .and_then(Value::as_bool)
        .unwrap_or(false)
}

pub fn port(home: &Path) -> u16 {
    load_state(home)
        .get("port")
        .and_then(Value::as_u64)
        .and_then(|p| u16::try_from(p).ok())
        .filter(|p| *p >= 1024)
        .unwrap_or(DEFAULT_PORT)
}

// ---------------------------------------------------------------- devices --

pub fn devices_path(home: &Path) -> PathBuf {
    sync_dir(home).join("devices.json")
}

/// The paired phones (token hashes only).
pub fn load_devices(home: &Path) -> Vec<Value> {
    read_json(&devices_path(home))
        .and_then(|v| v.get("devices").cloned())
        .and_then(|v| v.as_array().cloned())
        .unwrap_or_default()
}

pub fn save_devices(home: &Path, devs: &[Value]) -> std::io::Result<()> {
    write_json(&devices_path(home), &json!({ "v": 1, "devices": devs }))
}

/// One lock for `devices.json` in the whole process: the LAN server, the relay, pairing
/// and unpairing all read-modify-write the file under it, so none of them loses another's
/// change (a new token, or an unpair a stale write would bring back).
static DEVICES_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

pub fn devices_guard() -> std::sync::MutexGuard<'static, ()> {
    DEVICES_LOCK.lock().unwrap_or_else(|e| e.into_inner())
}

/// Read-modify-write `devices.json` under the process-wide lock. `f` returns whether
/// to save; the result is `f`'s answer and whether the save worked.
pub fn update_devices<R>(home: &Path, f: impl FnOnce(&mut Vec<Value>) -> (bool, R)) -> (R, bool) {
    let _g = devices_guard();
    let mut devs = load_devices(home);
    let (save, r) = f(&mut devs);
    let ok = !save || save_devices(home, &devs).is_ok();
    (r, ok)
}

/// What the UI may show about a device: never the token hash or batch ids.
pub fn public_device(d: &Value) -> Value {
    json!({
        "device_id": d.get("device_id"),
        "name": d.get("name"),
        "app_version": d.get("app_version"),
        "paired_utc": d.get("paired_utc"),
        "last_seen_utc": d.get("last_seen_utc"),
        "last_upload_utc": d.get("last_upload_utc"),
        "events_received": d.get("events_received"),
        "notes_received": d.get("notes_received"),
    })
}

// ----------------------------------------------------------- certificate --

/// The PC's self-signed TLS certificate (ECDSA P-256), created once. -> (cert DER, PKCS#8 key DER).
pub fn load_or_create_cert(home: &Path) -> Result<(Vec<u8>, Vec<u8>), String> {
    let dir = sync_dir(home);
    let (cp, kp) = (dir.join("cert.der"), dir.join("key.der"));
    if let (Ok(c), Ok(k)) = (fs::read(&cp), fs::read(&kp)) {
        if !c.is_empty() && !k.is_empty() {
            return Ok((c, k));
        }
    }
    let key = rcgen::KeyPair::generate_for(&rcgen::PKCS_ECDSA_P256_SHA256)
        .map_err(|e| format!("cannot create a key: {e}"))?;
    let mut params = rcgen::CertificateParams::new(vec!["pipestory.local".to_string()])
        .map_err(|e| e.to_string())?;
    params
        .distinguished_name
        .push(rcgen::DnType::CommonName, "PipeStory phone companion");
    params.not_before = rcgen::date_time_ymd(2024, 1, 1);
    params.not_after = rcgen::date_time_ymd(2049, 12, 31);
    let cert = params
        .self_signed(&key)
        .map_err(|e| format!("cannot create the certificate: {e}"))?;
    let c = cert.der().to_vec();
    let k = key.serialize_der();
    write_atomic(&kp, &k).map_err(|e| e.to_string())?;
    restrict(&kp);
    write_atomic(&cp, &c).map_err(|e| e.to_string())?;
    log(home, "certificate created");
    Ok((c, k))
}

/// Private key readable by the owner only (Unix); on Windows the data folder is per user.
fn restrict(p: &Path) {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(p, fs::Permissions::from_mode(0o600));
    }
    #[cfg(not(unix))]
    let _ = p;
}

/// Delete the certificate: the next start makes a new one and every phone must pair again.
pub fn reset_cert(home: &Path) {
    let dir = sync_dir(home);
    let _ = fs::remove_file(dir.join("cert.der"));
    let _ = fs::remove_file(dir.join("key.der"));
    log(home, "certificate reset");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dates() {
        assert_eq!(utc_date(0), "1970-01-01");
        assert_eq!(iso_utc(1_764_248_400_000), "2025-11-27T13:00:00Z");
        assert_eq!(utc_date(951_782_400_000), "2000-02-29");
        assert_eq!(utc_date(1_798_761_599_000), "2026-12-31");
    }

    /// Pairs, last-seen touches and an unpair from many threads at once: every new
    /// device survives and the unpaired one does not come back (one lock for the file).
    #[test]
    fn devices_read_modify_write_is_serialized() {
        let h = std::env::temp_dir().join(format!("ps-devices-lock-{}", std::process::id()));
        let _ = fs::remove_dir_all(&h);
        fs::create_dir_all(sync_dir(&h)).unwrap();
        save_devices(&h, &[json!({"device_id": "gone", "n": 0})]).unwrap();
        let mut threads = Vec::new();
        for i in 0..16 {
            let h = h.clone();
            threads.push(std::thread::spawn(move || {
                // like a relay cycle touching a device it read before the unpair
                for _ in 0..5 {
                    update_devices(&h, |d| {
                        match d.iter_mut().find(|d| d["device_id"] == "gone") {
                            Some(d) => {
                                d["n"] = json!(d["n"].as_u64().unwrap_or(0) + 1);
                                (true, ())
                            }
                            None => (false, ()),
                        }
                    });
                }
                // like a LAN pair
                update_devices(&h, |d| {
                    d.push(json!({"device_id": format!("p{i}")}));
                    (true, ())
                });
                if i == 8 {
                    update_devices(&h, |d| {
                        d.retain(|d| d["device_id"] != "gone");
                        (true, ())
                    });
                }
            }));
        }
        for t in threads {
            t.join().unwrap();
        }
        let ids: Vec<String> = load_devices(&h)
            .iter()
            .map(|d| d["device_id"].as_str().unwrap().to_string())
            .collect();
        assert_eq!(ids.len(), 16, "{ids:?}");
        assert!(!ids.contains(&"gone".to_string()));
        let _ = fs::remove_dir_all(&h);
    }
}
