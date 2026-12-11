//! Collector supervision and pause (M3).
//!
//! * The collector (`pipestory-collector.exe`) runs under the app: a supervisor
//!   thread restarts it within ~10 s when it stops without being asked to (a
//!   crash, a kill). What the owner wants is kept in `app_state.json`
//!   (`"collector": "on" | "off"`), so Stop in Health stays stopped across restarts.
//! * Pause writes the collector's own pause file (`pause_until`: `forever` or an
//!   RFC 3339 UTC instant); the collector records paused time as `paused`.
//!   0.16: PC + phone / PC only / phone only, through `sync/pause.rs`.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::time::Duration;

use chrono::{DateTime, Local, Utc};
use serde_json::{json, Value};

use crate::sync::pause as syncpause;
pub use crate::sync::pause::Scope;
use crate::{collector_exe, data_home, hidden};

/// Restarts done by the supervisor since the app started (shown in Health).
pub static RESTARTS: AtomicU32 = AtomicU32::new(0);

/// Set while an update installs: the supervisor must not start the collector again.
pub static HOLD: AtomicBool = AtomicBool::new(false);

pub fn state_path(home: &Path) -> PathBuf {
    home.join("app_state.json")
}

pub fn read_state(home: &Path) -> Value {
    std::fs::read_to_string(state_path(home))
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .filter(Value::is_object)
        .unwrap_or_else(|| json!({}))
}

pub fn write_state_key(home: &Path, key: &str, v: Value) {
    let mut st = read_state(home);
    st[key] = v;
    if !crate::datafolder::ensure_dir(home) {
        return;
    }
    let tmp = state_path(home).with_extension("json.tmp");
    if std::fs::write(&tmp, serde_json::to_vec_pretty(&st).unwrap_or_default()).is_ok() {
        let _ = std::fs::rename(&tmp, state_path(home));
    }
}

/// `Some(true)` = keep it running, `Some(false)` = the owner stopped it, `None` = never decided.
pub fn wanted(home: &Path) -> Option<bool> {
    match read_state(home).get("collector").and_then(Value::as_str) {
        Some("on") => Some(true),
        Some("off") => Some(false),
        _ => None,
    }
}

pub fn set_wanted(home: &Path, on: bool) {
    write_state_key(home, "collector", json!(if on { "on" } else { "off" }));
}

pub fn collector_running(exe: &Path) -> bool {
    let mut c = Command::new(exe);
    hidden(&mut c)
        .arg("status")
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    c.status().map(|s| s.success()).unwrap_or(false)
}

/// Start detached (it must not die with a console or the app's job object), then
/// wait up to 5 s until it answers `status`.
pub fn start_collector(exe: &Path) -> Result<(), String> {
    if collector_running(exe) {
        return Ok(());
    }
    let mut c = Command::new(exe);
    hidden(&mut c)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const DETACHED_PROCESS: u32 = 0x0000_0008;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        c.creation_flags(DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW);
    }
    c.spawn()
        .map_err(|e| format!("cannot start the collector ({}): {e}", exe.display()))?;
    for _ in 0..20 {
        std::thread::sleep(Duration::from_millis(250));
        if collector_running(exe) {
            return Ok(());
        }
    }
    Ok(())
}

pub fn stop_collector(exe: &Path) {
    let mut c = Command::new(exe);
    hidden(&mut c)
        .arg("stop")
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    let _ = c.status();
}

/// logs/app.log is rotated at ~5 MB (app.log.1 .. .3).
const LOG_MAX: u64 = 5 * 1024 * 1024;
const LOG_KEEP: u32 = 3;

pub fn rotate_log(path: &Path, max: u64, keep: u32) {
    if std::fs::metadata(path).map(|m| m.len()).unwrap_or(0) < max {
        return;
    }
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned());
    let Some(name) = name else { return };
    for i in (1..=keep).rev() {
        let from = if i == 1 {
            path.to_path_buf()
        } else {
            path.with_file_name(format!("{name}.{}", i - 1))
        };
        if from.exists() {
            let _ = std::fs::rename(&from, path.with_file_name(format!("{name}.{i}")));
        }
    }
}

pub fn app_log(home: &Path, msg: &str) {
    use std::io::Write;
    let dir = home.join("logs");
    if !crate::datafolder::ensure_dir(&dir) {
        return;
    }
    rotate_log(&dir.join("app.log"), LOG_MAX, LOG_KEEP);
    if let Ok(mut f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("app.log"))
    {
        let _ = writeln!(f, "{} {msg}", Local::now().format("%Y-%m-%d %H:%M:%S"));
    }
}

/// The supervisor: every 10 s, if the owner wants the collector and it is not
/// running, start it again. Settings must exist (the wizard decides first).
pub fn supervise() {
    std::thread::spawn(|| loop {
        std::thread::sleep(Duration::from_secs(10));
        let home = data_home();
        if HOLD.load(Ordering::SeqCst)
            || wanted(&home) != Some(true)
            || !home.join("pipestory.toml").exists()
        {
            continue;
        }
        let exe = collector_exe();
        if collector_running(&exe) {
            continue;
        }
        let n = RESTARTS.fetch_add(1, Ordering::SeqCst) + 1;
        app_log(
            &home,
            &format!("collector was not running; restarting it (restart {n})"),
        );
        if let Err(e) = start_collector(&exe) {
            app_log(&home, &format!("restart failed: {e}"));
        }
    });
}

// ------------------------------------------------------------------ pause --

pub fn pause_path(home: &Path) -> PathBuf {
    home.join("pause_until")
}

/// Pause state at `now`: None = not paused; Some(None) = until resumed;
/// Some(Some(t)) = until t.
pub fn paused_at(content: Option<&str>, now: DateTime<Utc>) -> Option<Option<DateTime<Utc>>> {
    let s = content?.trim();
    if s == "forever" {
        return Some(None);
    }
    let t = DateTime::parse_from_rfc3339(s).ok()?.with_timezone(&Utc);
    (now < t).then_some(Some(t))
}

pub fn pause_state(home: &Path) -> Option<Option<DateTime<Utc>>> {
    let s = std::fs::read_to_string(pause_path(home)).ok();
    paused_at(s.as_deref(), Utc::now())
}

/// `minutes`: None = until resumed. `scope`: the PC, the phone or both (0.16): the
/// phone takes its part over on its next sync (sync/pause.rs).
pub fn pause(home: &Path, minutes: Option<i64>, scope: Scope) -> Result<(), String> {
    let now = crate::sync::store::now_ms();
    syncpause::apply(
        home,
        scope,
        Some(syncpause::until_for(minutes, now)),
        "pc",
        now,
        now,
    )?;
    app_log(
        home,
        &format!("tracking paused ({scope:?}, {minutes:?} min)"),
    );
    Ok(())
}

pub fn resume(home: &Path, scope: Scope) {
    let now = crate::sync::store::now_ms();
    let _ = syncpause::apply(home, scope, None, "pc", now, now);
    app_log(home, &format!("tracking resumed ({scope:?})"));
}

/// The phone's pause as the PC last set or heard it (same shape as `pause_state`).
pub fn phone_pause_state(home: &Path) -> Option<Option<DateTime<Utc>>> {
    let (u, _) = syncpause::phone(home, crate::sync::store::now_ms());
    u.map(|o| o.and_then(|ms| DateTime::<Utc>::from_timestamp_millis(ms as i64)))
}

/// What the tray and Health show, e.g. "Paused until 14:30" / "Paused until you resume".
pub fn pause_label(state: Option<Option<DateTime<Utc>>>) -> Option<String> {
    match state? {
        None => Some("Paused until you resume".into()),
        Some(t) => Some(format!(
            "Paused until {}",
            t.with_timezone(&Local).format("%H:%M")
        )),
    }
}

pub fn status_json(exe: &Path) -> Value {
    let home = data_home();
    let p = pause_state(&home);
    let ph = phone_pause_state(&home);
    json!({
        "running": collector_running(exe),
        "exe": exe.display().to_string(),
        "log": home.join("logs").join("collector.log").display().to_string(),
        "wanted": wanted(&home),
        "restarts": RESTARTS.load(Ordering::SeqCst),
        "paused": p.is_some(),
        "paused_until": p.flatten().map(|t| t.to_rfc3339()),
        "pause_label": pause_label(p),
        // 0.16: the phone's side, and whether a phone is paired at all
        "phone_paused": ph.is_some(),
        "phone_paused_until": ph.flatten().map(|t| t.to_rfc3339()),
        "phone_paired": !crate::sync::devices(&home).is_empty(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pause_file_format_matches_the_collector() {
        let now: DateTime<Utc> = "2026-11-27T02:00:00Z".parse().unwrap();
        assert_eq!(paused_at(None, now), None);
        assert_eq!(paused_at(Some("forever\n"), now), Some(None));
        assert!(paused_at(Some("2026-11-27T02:15:00+00:00"), now).is_some());
        assert_eq!(paused_at(Some("2026-11-27T01:59:00Z"), now), None);
        assert_eq!(paused_at(Some("garbage"), now), None);
        assert_eq!(pause_label(Some(None)).unwrap(), "Paused until you resume");
        assert_eq!(pause_label(None), None);
    }

    #[test]
    fn log_rotation_keeps_three() {
        let dir = std::env::temp_dir().join(format!("ps-log-rot-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let log = dir.join("app.log");
        rotate_log(&log, 10, 3); // missing file: nothing
        for i in 0..6 {
            std::fs::write(&log, format!("run{i}-xxxxxxxxxx")).unwrap();
            rotate_log(&log, 10, 3);
        }
        std::fs::write(&log, "small").unwrap();
        rotate_log(&log, 10, 3);
        assert_eq!(std::fs::read_to_string(&log).unwrap(), "small");
        let mut names: Vec<String> = std::fs::read_dir(&dir)
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        names.sort();
        assert_eq!(names, ["app.log", "app.log.1", "app.log.2", "app.log.3"]);
        assert!(std::fs::read_to_string(dir.join("app.log.1"))
            .unwrap()
            .starts_with("run5"));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn wanted_state_round_trip() {
        let home = std::env::temp_dir().join(format!("ps-app-state-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&home);
        assert_eq!(wanted(&home), None);
        set_wanted(&home, true);
        assert_eq!(wanted(&home), Some(true));
        write_state_key(&home, "other", json!(1));
        set_wanted(&home, false);
        assert_eq!(wanted(&home), Some(false));
        assert_eq!(read_state(&home)["other"], json!(1));
        pause(&home, Some(15), Scope::Both).unwrap();
        assert!(pause_state(&home).unwrap().is_some());
        assert!(phone_pause_state(&home).unwrap().is_some());
        resume(&home, Scope::Pc);
        assert!(pause_state(&home).is_none());
        assert!(phone_pause_state(&home).is_some(), "PC only resumes the PC");
        resume(&home, Scope::Both);
        assert!(phone_pause_state(&home).is_none());
        std::fs::remove_dir_all(&home).unwrap();
    }
}
