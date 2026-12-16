//! Morning trigger (M3, PRD §2/§6, FR-11).
//!
//! The app asks the pipeline `pipestory morning --json` when it starts (logon),
//! when the time the pipeline named has come (08:30 by default, `[app]
//! morning_time`), after the PC wakes (the wall clock jumps) and when the tray's
//! backup task or a second launch passes `--morning`. The pipeline decides: not
//! due yet, already built (idempotent per story_date), nothing recorded, or it
//! builds D-1 and shows the toast. It answers with the seconds until the next
//! check.
//!
//! Backup: a Windows Task Scheduler entry "PipeStory Morning" runs
//! `pipestory-app.exe --morning` daily at the morning time (and as soon as
//! possible after a missed start). If the app is running, the single-instance
//! plugin hands the flag to it; if not, that process builds the day headless
//! and exits. Uninstall deletes the task, the autostart entry and the toast
//! registration (windows/hooks.nsh).

use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, SystemTime};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};

use crate::tracking::app_log;
use crate::{cli_capture, data_home};

pub const TASK_NAME: &str = "PipeStory Morning";
pub const AUMID: &str = "app.pipestory.desktop";

/// Only one pipeline build at a time (DuckDB has a single writer).
pub static BUILD_LOCK: Mutex<()> = Mutex::new(());
static CHECK_NOW: AtomicBool = AtomicBool::new(false);

pub fn request_check() {
    CHECK_NOW.store(true, Ordering::SeqCst);
}

/// `HH:MM` (24 h), else None.
pub fn valid_hhmm(s: &str) -> Option<(u32, u32)> {
    let (h, m) = s.trim().split_once(':')?;
    if h.is_empty() || h.len() > 2 || m.len() != 2 {
        return None;
    }
    let (h, m) = (h.parse::<u32>().ok()?, m.parse::<u32>().ok()?);
    (h < 24 && m < 60).then_some((h, m))
}

/// Seconds to wait after a `morning` answer: what the pipeline asked for,
/// clamped to [60 s, 6 h]; 30 min after a failure or an answer without one.
pub fn next_wait(answer: &Value) -> Duration {
    let secs = answer
        .get("next_check_sec")
        .and_then(Value::as_u64)
        .unwrap_or(1800);
    Duration::from_secs(secs.clamp(60, 6 * 3600))
}

/// One check. Returns the pipeline's JSON answer (or an error object).
pub fn check_once(app: Option<&AppHandle>) -> Value {
    let home = data_home();
    if !home.join("pipestory.toml").exists() {
        return json!({"action": "not_setup", "next_check_sec": 600});
    }
    crate::relay_service::sync_calendar();
    let _guard = BUILD_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let args = vec!["morning".to_string(), "--json".to_string()];
    let ans = match cli_capture(&args, None) {
        Ok(r) => {
            let j = r.get("json").cloned().unwrap_or(Value::Null);
            if j.is_object() {
                j
            } else {
                json!({"action": "failed", "message": r.get("stderr").cloned().unwrap_or_default(), "next_check_sec": 1800})
            }
        }
        Err(e) => json!({"action": "failed", "message": e, "next_check_sec": 1800}),
    };
    let action = ans.get("action").and_then(Value::as_str).unwrap_or("?");
    if action != "not_due" && action != "exists" {
        app_log(&home, &format!("morning check: {ans}"));
    }
    if let Some(app) = app {
        let _ = app.emit("morning", ans.clone());
    }
    ans
}

/// The scheduler thread: checks at start, at the time the pipeline names,
/// after wake-ups and on request.
pub fn schedule(app: AppHandle) {
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(20));
        let mut next = SystemTime::now();
        let mut last = SystemTime::now();
        loop {
            let now = SystemTime::now();
            let woke = now
                .duration_since(last)
                .map(|d| d > Duration::from_secs(120))
                .unwrap_or(true);
            last = now;
            if woke || now >= next || CHECK_NOW.swap(false, Ordering::SeqCst) {
                let ans = check_once(Some(&app));
                next = SystemTime::now() + next_wait(&ans);
            }
            std::thread::sleep(Duration::from_secs(15));
        }
    });
}

/// Task Scheduler XML for the backup task (UTF-16 when written).
pub fn task_xml(exe: &str, hhmm: &str) -> String {
    let (h, m) = valid_hhmm(hhmm).unwrap_or((8, 30));
    let esc = |s: &str| {
        s.replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;")
    };
    format!(
        r#"<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>PipeStory backup: builds yesterday's episode when the PipeStory app is not running. Removed when PipeStory is uninstalled.</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>2026-01-01T{h:02}:{m:02}:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{}</Command>
      <Arguments>--morning</Arguments>
    </Exec>
  </Actions>
</Task>
"#,
        esc(exe)
    )
}

#[cfg(windows)]
fn schtasks(args: &[&str]) -> Result<String, String> {
    let mut c = std::process::Command::new("schtasks.exe");
    crate::hidden(&mut c).args(args);
    let out = c.output().map_err(|e| format!("schtasks: {e}"))?;
    let text =
        String::from_utf8_lossy(&out.stdout).to_string() + &String::from_utf8_lossy(&out.stderr);
    if out.status.success() {
        Ok(text)
    } else {
        Err(text.trim().to_string())
    }
}

/// Create or replace the backup task at `hhmm`.
#[cfg(windows)]
pub fn install_task(hhmm: &str) -> Result<(), String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let xml = task_xml(&exe.display().to_string(), hhmm);
    let p = std::env::temp_dir().join("pipestory-morning-task.xml");
    let mut bytes = vec![0xFF, 0xFE];
    for u in xml.encode_utf16() {
        bytes.extend_from_slice(&u.to_le_bytes());
    }
    std::fs::write(&p, bytes).map_err(|e| e.to_string())?;
    let r = schtasks(&[
        "/Create",
        "/TN",
        TASK_NAME,
        "/XML",
        &p.display().to_string(),
        "/F",
    ]);
    let _ = std::fs::remove_file(&p);
    r.map(|_| ())
}

#[cfg(not(windows))]
pub fn install_task(_hhmm: &str) -> Result<(), String> {
    Ok(())
}

/// Register the toast sender name for our AUMID (HKCU), so toasts say
/// "PipeStory" instead of "Windows PowerShell". The icon file is written to the
/// data folder.
#[cfg(windows)]
pub fn register_aumid(home: &Path) -> Result<(), String> {
    use winreg::enums::HKEY_CURRENT_USER;
    use winreg::RegKey;
    let icon = home.join("icons").join("pipestory.png");
    let _ = std::fs::create_dir_all(icon.parent().unwrap_or(home));
    let _ = std::fs::write(&icon, include_bytes!("../icons/128x128.png"));
    let (k, _) = RegKey::predef(HKEY_CURRENT_USER)
        .create_subkey(format!("Software\\Classes\\AppUserModelId\\{AUMID}"))
        .map_err(|e| e.to_string())?;
    k.set_value("DisplayName", &"PipeStory")
        .map_err(|e| e.to_string())?;
    k.set_value("IconUri", &icon.display().to_string())
        .map_err(|e| e.to_string())?;
    Ok(())
}

#[cfg(not(windows))]
pub fn register_aumid(_home: &Path) -> Result<(), String> {
    Ok(())
}

const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
const STARTUP_APPROVED: &str =
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run";
pub const RUN_VALUE: &str = "PipeStory";

/// The Run value: the app in the tray, without a window.
pub fn autostart_command(exe: &str) -> String {
    format!("\"{exe}\" --background")
}

/// Autostart for the current user only (HKCU Run), never machine-wide, so the
/// uninstaller can remove it. Turning it on also clears a "disabled" override
/// left by Task Manager.
#[cfg(windows)]
pub fn set_autostart(on: bool) -> Result<bool, String> {
    use winreg::enums::{HKEY_CURRENT_USER, KEY_SET_VALUE};
    use winreg::RegKey;
    let hkcu = RegKey::predef(HKEY_CURRENT_USER);
    let (run, _) = hkcu.create_subkey(RUN_KEY).map_err(|e| e.to_string())?;
    if on {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        run.set_value(RUN_VALUE, &autostart_command(&exe.display().to_string()))
            .map_err(|e| e.to_string())?;
        if let Ok(k) = hkcu.open_subkey_with_flags(STARTUP_APPROVED, KEY_SET_VALUE) {
            let _ = k.delete_value(RUN_VALUE);
        }
    } else {
        let _ = run.delete_value(RUN_VALUE);
    }
    Ok(run.get_value::<String, _>(RUN_VALUE).is_ok())
}

#[cfg(not(windows))]
pub fn set_autostart(_on: bool) -> Result<bool, String> {
    Ok(false)
}

/// Apply `[app]` from pipestory.toml: autostart on/off, backup task time.
/// Called at start and after Settings are saved. Returns what was applied.
pub fn apply_settings(app: &AppHandle) -> Value {
    let home = data_home();
    if !home.join("pipestory.toml").exists() {
        return json!({"applied": false, "reason": "no settings yet"});
    }
    let cfg = cli_capture(&["config".into(), "show".into()], None)
        .ok()
        .and_then(|r| r.get("json").cloned())
        .unwrap_or(Value::Null);
    let appcfg = cfg.pointer("/values/app").cloned().unwrap_or(json!({}));
    let autostart = appcfg
        .get("autostart")
        .and_then(Value::as_bool)
        .unwrap_or(true);
    let morning = appcfg
        .get("morning_time")
        .and_then(Value::as_str)
        .filter(|s| valid_hhmm(s).is_some())
        .unwrap_or("08:30")
        .to_string();
    let quick = cfg.pointer("/values/quicknote").cloned().unwrap_or(json!({}));
    let quick_on = quick.get("enabled").and_then(Value::as_bool).unwrap_or(true);
    let quick_key = quick
        .get("hotkey")
        .and_then(Value::as_str)
        .unwrap_or(crate::quicknote::DEFAULT_HOTKEY)
        .to_string();
    let quick_res = crate::quicknote::apply(app, quick_on, &quick_key);
    let auto_res = set_autostart(autostart);
    let task_res = install_task(&morning);
    let aumid_res = register_aumid(&home);
    let out = json!({
        "applied": true,
        "autostart": autostart,
        "autostart_enabled": auto_res.as_ref().ok().copied(),
        "autostart_error": auto_res.err(),
        "morning_time": morning,
        "quicknote": quick_on,
        "quicknote_error": quick_res.err(),
        "task_error": task_res.err(),
        "aumid_error": aumid_res.err(),
    });
    app_log(&home, &format!("app settings applied: {out}"));
    let _ = app.emit("app-settings", out.clone());
    request_check();
    crate::nudge::request_check();
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hhmm() {
        assert_eq!(valid_hhmm("08:30"), Some((8, 30)));
        assert_eq!(valid_hhmm("8:05"), Some((8, 5)));
        assert_eq!(valid_hhmm("24:00"), None);
        assert_eq!(valid_hhmm("08:3"), None);
        assert_eq!(valid_hhmm("x"), None);
    }

    #[test]
    fn waits_are_clamped() {
        assert_eq!(
            next_wait(&json!({"next_check_sec": 5})),
            Duration::from_secs(60)
        );
        assert_eq!(
            next_wait(&json!({"next_check_sec": 999_999})),
            Duration::from_secs(6 * 3600)
        );
        assert_eq!(
            next_wait(&json!({"next_check_sec": 600})),
            Duration::from_secs(600)
        );
        assert_eq!(next_wait(&json!({})), Duration::from_secs(1800));
    }

    #[test]
    fn autostart_starts_in_the_tray() {
        assert_eq!(
            autostart_command(r"C:\Program Files\PipeStory\pipestory-app.exe"),
            r#""C:\Program Files\PipeStory\pipestory-app.exe" --background"#
        );
    }

    #[test]
    fn task_xml_runs_the_app_with_morning() {
        let x = task_xml(r"C:\Program Files\PipeStory\pipestory-app.exe", "07:05");
        assert!(x.contains("<StartBoundary>2026-01-01T07:05:00</StartBoundary>"));
        assert!(x.contains(r"<Command>C:\Program Files\PipeStory\pipestory-app.exe</Command>"));
        assert!(x.contains("<Arguments>--morning</Arguments>"));
        assert!(x.contains("<StartWhenAvailable>true</StartWhenAvailable>"));
        assert!(
            task_xml("a&b", "bad").contains("a&amp;b")
                && task_xml("x", "bad").contains("T08:30:00")
        );
    }
}
