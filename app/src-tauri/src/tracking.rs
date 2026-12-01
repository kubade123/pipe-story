//! Collector supervision and pause (M3).
//!
//! * The collector (`pipestory-collector.exe`) runs under the app: a supervisor
//!   thread restarts it within ~10 s when it stops without being asked to (a
//!   crash, a kill). What the owner wants is kept in `app_state.json`
//!   (`"collector": "on" | "off"`), so Stop in Health stays stopped across restarts.
//! * Pause writes the collector's own pause file (`pause_until`: `forever` or an
//!   RFC 3339 UTC instant); the collector records paused time as `paused`.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::time::Duration;

use chrono::{DateTime, Local, Utc};
use serde_json::{json, Value};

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
    let _ = std::fs::create_dir_all(home);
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

pub fn app_log(home: &Path, msg: &str) {
    use std::io::Write;
    let dir = home.join("logs");
    let _ = std::fs::create_dir_all(&dir);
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

/// `minutes`: None = until resumed.
pub fn pause(home: &Path, minutes: Option<i64>) -> Result<(), String> {
    let v = match minutes {
        Some(m) if m > 0 => (Utc::now() + chrono::Duration::minutes(m)).to_rfc3339(),
        _ => "forever".to_string(),
    };
    std::fs::create_dir_all(home).map_err(|e| e.to_string())?;
    std::fs::write(pause_path(home), v).map_err(|e| format!("cannot pause: {e}"))?;
    app_log(home, &format!("tracking paused ({minutes:?} min)"));
    Ok(())
}

pub fn resume(home: &Path) {
    let _ = std::fs::remove_file(pause_path(home));
    app_log(home, "tracking resumed");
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
    json!({
        "running": collector_running(exe),
        "exe": exe.display().to_string(),
        "log": home.join("logs").join("collector.log").display().to_string(),
        "wanted": wanted(&home),
        "restarts": RESTARTS.load(Ordering::SeqCst),
        "paused": p.is_some(),
        "paused_until": p.flatten().map(|t| t.to_rfc3339()),
        "pause_label": pause_label(p),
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
        pause(&home, Some(15)).unwrap();
        assert!(pause_state(&home).unwrap().is_some());
        resume(&home);
        assert!(pause_state(&home).is_none());
        std::fs::remove_dir_all(&home).unwrap();
    }
}
