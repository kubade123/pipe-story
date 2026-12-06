//! Settings > Storage: move the data folder. The app stops what writes to it (the
//! collector, the phone sync, the morning/new-episode builds), the pipeline copies and
//! checks everything (`pipestory storage move`, which also writes location.json), then the
//! services start again in the new folder. Progress goes to the UI as `storage-progress`.

use std::io::{BufRead, BufReader, Read};
use std::process::{Command, Stdio};
use std::sync::atomic::Ordering;

use serde_json::{json, Value};
use tauri::{Emitter, Manager};

use crate::{collector_exe, data_home, hidden, morning, pipeline_cli, tracking};

/// One `storage move` line: `{"progress": 40, "step": "..."}`.
pub fn progress_of(line: &str) -> Option<u64> {
    serde_json::from_str::<Value>(line.trim())
        .ok()?
        .get("progress")?
        .as_u64()
}

#[tauri::command]
pub async fn storage_move(app: tauri::AppHandle, target: String) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        // no build may write to the database while it is copied
        let _g = morning::BUILD_LOCK
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        tracking::HOLD.store(true, Ordering::SeqCst);
        let exe = collector_exe();
        let collector_was_on = tracking::collector_running(&exe);
        if collector_was_on {
            tracking::stop_collector(&exe);
        }
        let companion = app.state::<crate::companion::Companion>();
        let sync_was_on = companion.is_running();
        if sync_was_on {
            companion.stop();
        }
        let old_home = data_home();
        tracking::app_log(&old_home, &format!("moving the data folder to {target}"));
        let result = run_move(&app, &target);
        // success or not: services come back (in the new folder after a success)
        let home = data_home();
        if sync_was_on {
            let _ = companion.start();
        }
        if collector_was_on {
            let _ = tracking::start_collector(&exe);
        }
        tracking::HOLD.store(false, Ordering::SeqCst);
        match &result {
            Ok(v) if v["ok"] == json!(true) => tracking::app_log(
                &home,
                &format!("data folder moved from {}", old_home.display()),
            ),
            Ok(v) => tracking::app_log(&old_home, &format!("move failed: {}", v["error"])),
            Err(e) => tracking::app_log(&old_home, &format!("move failed: {e}")),
        }
        result
    })
    .await
    .map_err(|e| e.to_string())?
}

fn run_move(app: &tauri::AppHandle, target: &str) -> Result<Value, String> {
    let pipe = pipeline_cli();
    let mut cmd = Command::new(&pipe);
    hidden(&mut cmd)
        .args(["storage", "move", "--to", target])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let mut child = cmd
        .spawn()
        .map_err(|e| format!("cannot start the pipeline ({}): {e}", pipe.display()))?;
    let mut err = child.stderr.take().ok_or("no stderr")?;
    let err_t = std::thread::spawn(move || {
        let mut s = String::new();
        let _ = err.read_to_string(&mut s);
        s
    });
    let mut last = Value::Null;
    if let Some(out) = child.stdout.take() {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            if let Some(p) = progress_of(&line) {
                let _ = app.emit("storage-progress", p);
            } else if line.trim_start().starts_with('{') {
                if let Ok(v) = serde_json::from_str::<Value>(&line) {
                    last = v;
                }
            }
        }
    }
    let st = child.wait().map_err(|e| e.to_string())?;
    let stderr = err_t.join().unwrap_or_default();
    if last.is_null() {
        let tail: Vec<&str> = stderr.lines().rev().take(3).collect();
        let why = tail.into_iter().rev().collect::<Vec<_>>().join(" / ");
        return Ok(
            json!({ "ok": false, "error": if why.is_empty() { format!("the pipeline stopped (code {:?})", st.code()) } else { why } }),
        );
    }
    Ok(last)
}

/// The Windows folder picker (PowerShell's FolderBrowserDialog; no extra dependency).
/// `None` when cancelled, or on a system without one.
#[tauri::command]
pub async fn pick_folder() -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(|| {
        if !cfg!(windows) {
            return Ok(None);
        }
        let script = "Add-Type -AssemblyName System.Windows.Forms; \
            $d = New-Object System.Windows.Forms.FolderBrowserDialog; \
            $d.ShowNewFolderButton = $true; \
            if ($d.ShowDialog() -eq 'OK') { [Console]::OutputEncoding = [Text.Encoding]::UTF8; Write-Output $d.SelectedPath }";
        let mut c = Command::new("powershell.exe");
        hidden(&mut c).args(["-NoProfile", "-STA", "-Command", script]);
        let out = c.output().map_err(|e| e.to_string())?;
        let p = String::from_utf8_lossy(&out.stdout).trim().to_string();
        Ok(if p.is_empty() { None } else { Some(p) })
    })
    .await
    .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn progress_lines() {
        assert_eq!(
            progress_of(r#"{"progress": 40, "step": "spool/a"}"#),
            Some(40)
        );
        assert_eq!(progress_of(r#"{"ok": true}"#), None);
        assert_eq!(progress_of("junk"), None);
    }
}
