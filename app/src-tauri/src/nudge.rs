//! The daily nudge (0.17): "Your story for today is ready", once a day at the time
//! chosen in Settings (`[app] nudge_time`, default 21:00; `nudge = false` = off).
//!
//! Same shape as the morning trigger: this thread asks `pipestory nudge --json`; the
//! pipeline decides (not due, off, nothing recorded, already sent), builds today's
//! episode first when it is not there yet, shows the toast (a tap opens the episode
//! through the `pipestory://episode/D` link) and says when to ask again.

use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, SystemTime};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};

use crate::morning::{next_wait, BUILD_LOCK};
use crate::tracking::app_log;
use crate::{cli_capture, data_home};

static CHECK_NOW: AtomicBool = AtomicBool::new(false);

/// Settings were saved or the PC woke: look again soon.
pub fn request_check() {
    CHECK_NOW.store(true, Ordering::SeqCst);
}

pub fn check_once(app: &AppHandle) -> Value {
    let home = data_home();
    if !home.join("pipestory.toml").exists() {
        return json!({"action": "not_setup", "next_check_sec": 600});
    }
    // building today's episode writes DuckDB: one build at a time
    let _guard = BUILD_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let ans = match cli_capture(&["nudge".to_string(), "--json".to_string()], None) {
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
    if !matches!(action, "not_due" | "off" | "sent" | "no_data") {
        app_log(&home, &format!("nudge check: {ans}"));
    }
    let _ = app.emit("nudge", ans.clone());
    ans
}

pub fn schedule(app: AppHandle) {
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(40));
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
                let ans = check_once(&app);
                next = SystemTime::now() + next_wait(&ans);
            }
            std::thread::sleep(Duration::from_secs(15));
        }
    });
}
