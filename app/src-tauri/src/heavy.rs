//! Heavy background jobs (I3): once a minute the app asks `pipestory heavy tick`, which runs
//! the next queued job if the PC is idle or plugged in and nothing is paused (heavy.py).
//! The tick process, and so everything it starts (ffmpeg...), runs at BELOW_NORMAL priority
//! on Windows so the PC stays smooth. The Jobs list reads and changes the jobs through the
//! `heavy` CLI command; this thread only drives the ticks and tells the UI (`heavy` event).

use std::process::{Command, Stdio};
use std::time::Duration;

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};

use crate::{data_home, hidden, last_json, pipeline_cli};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const BELOW_NORMAL_PRIORITY_CLASS: u32 = 0x0000_4000;
const TICK: Duration = Duration::from_secs(60);

/// Windows process creation flags of a heavy tick: hidden window, below-normal priority.
pub const fn tick_flags() -> u32 {
    CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS
}

/// One tick. Returns the pipeline's list answer, if it gave one.
pub fn tick_once() -> Option<Value> {
    if !data_home().join("pipestory.toml").exists() {
        return None;
    }
    let mut cmd = Command::new(pipeline_cli());
    hidden(&mut cmd)
        .args(["heavy", "tick", "--json"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(tick_flags());
    }
    let out = cmd.output().ok()?;
    let v = last_json(&String::from_utf8_lossy(&out.stdout));
    v.is_object().then_some(v)
}

pub fn schedule(app: AppHandle) {
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(45));
        loop {
            // nothing to do (no job queued) costs one short process a minute
            if let Some(state) = tick_once() {
                let busy = state
                    .get("jobs")
                    .and_then(Value::as_array)
                    .map(|j| {
                        j.iter().any(|x| {
                            matches!(
                                x.get("state").and_then(Value::as_str),
                                Some("queued" | "running")
                            )
                        })
                    })
                    .unwrap_or(false);
                if busy {
                    let _ = app.emit("heavy", json!({ "jobs": state["jobs"] }));
                }
            }
            std::thread::sleep(TICK);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ticks_run_hidden_at_below_normal_priority() {
        assert_eq!(tick_flags(), 0x0800_4000);
    }
}
