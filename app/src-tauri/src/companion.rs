//! Settings → Phone companion: starts and stops the in-process sync service
//! (`sync/`), shows the pairing QR code, lists and unpairs phones. Off by default;
//! the on/off choice is kept in `sync/state.json` and restored at app start.

use std::sync::Mutex;

use serde_json::{json, Value};

use crate::{data_home, sync};

#[derive(Default)]
pub struct Companion {
    service: Mutex<Option<sync::Service>>,
    error: Mutex<Option<String>>,
}

impl Companion {
    fn start(&self) -> Result<(), String> {
        let mut svc = self.service.lock().map_err(|e| e.to_string())?;
        if svc.is_none() {
            let r = sync::Service::start(sync::Options {
                home: data_home(),
                ..Default::default()
            });
            *self.error.lock().map_err(|e| e.to_string())? = r.as_ref().err().cloned();
            *svc = Some(r?);
        }
        Ok(())
    }

    fn stop(&self) {
        if let Ok(mut svc) = self.service.lock() {
            if let Some(s) = svc.take() {
                s.stop();
            }
        }
    }

    /// At app start: run the service if the user left it on.
    pub fn autostart(&self) {
        if sync::store::enabled(&data_home()) {
            if let Err(e) = self.start() {
                sync::store::log(&data_home(), &format!("could not start at app start: {e}"));
            }
        }
    }

    fn status(&self) -> Value {
        let home = data_home();
        let svc = self.service.lock().ok();
        let running = svc.as_ref().and_then(|s| s.as_ref());
        json!({
            "enabled": sync::store::enabled(&home),
            "running": running.is_some(),
            "address": running.map(|s| s.addr().to_string()),
            "fingerprint": running.map(|s| s.fingerprint().to_string()),
            "devices": sync::devices(&home),
            "error": self.error.lock().ok().and_then(|e| e.clone()),
            "log": home.join("logs").join("sync.log").display().to_string(),
        })
    }
}

fn set_enabled(on: bool) -> Result<(), String> {
    let home = data_home();
    let mut st = sync::store::load_state(&home);
    st["enabled"] = json!(on);
    sync::store::save_state(&home, &st).map_err(|e| format!("cannot save the setting: {e}"))
}

#[tauri::command]
pub fn companion_status(state: tauri::State<'_, Companion>) -> Value {
    state.status()
}

/// Turn the phone companion on (start the service) or off (stop it).
#[tauri::command]
pub async fn companion_enable(
    state: tauri::State<'_, Companion>,
    on: bool,
) -> Result<Value, String> {
    set_enabled(on)?;
    if on {
        state.start()?;
    } else {
        state.stop();
    }
    Ok(state.status())
}

/// A new one-time pairing code: `{payload, svg, expires_in_sec}`.
#[tauri::command]
pub fn companion_pair(state: tauri::State<'_, Companion>) -> Result<Value, String> {
    let svc = state.service.lock().map_err(|e| e.to_string())?;
    let s = svc.as_ref().ok_or("Turn on Phone companion first.")?;
    let o = s.new_pairing();
    Ok(json!({ "payload": o.payload, "svg": o.svg, "expires_in_sec": o.expires_in_sec }))
}

#[tauri::command]
pub fn companion_unpair(state: tauri::State<'_, Companion>, device_id: String) -> Value {
    sync::unpair(&data_home(), &device_id);
    state.status()
}
