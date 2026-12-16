//! Settings › Sync & backup (docs/RELAY.md): the desktop app's side of the relay. The work
//! is done in `sync/relay/` (no Tauri types, tested in `mobile/pc-sync`); this file starts
//! its thread, gives it the build lock for the database copy, tells the UI after each cycle
//! (`relay-cycle`: conflicts go to the Jobs page) and holds the Settings commands.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::{json, Value};
use tauri::{Emitter, Manager};

use crate::{data_home, sync};
use sync::relay::{self, backend::BackendError, google, service};

/// The OAuth client built into this build (GitHub secrets in release builds; empty in CI).
const BUILT_IN: (Option<&'static str>, Option<&'static str>) = (
    option_env!("GOOGLE_OAUTH_CLIENT_ID"),
    option_env!("GOOGLE_OAUTH_CLIENT_SECRET"),
);

/// Stats pages for phones are exported again at most this often for the relay.
const STATS_EVERY_MS: u64 = 60 * 60 * 1000;

#[derive(Default)]
pub struct Relay {
    svc: Mutex<Option<service::Service>>,
}

/// The database files, copied while no build writes to them (RELAY.md §7).
fn db_copy(tmp: &Path) -> Vec<(String, PathBuf)> {
    let _g = crate::morning::BUILD_LOCK
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    let home = data_home();
    let _ = std::fs::create_dir_all(tmp);
    let mut out = Vec::new();
    for name in relay::backup::DB_FILES {
        let src = home.join(name);
        let dst = tmp.join(name);
        if src.is_file() && std::fs::copy(&src, &dst).is_ok() {
            out.push((name.to_string(), dst));
        }
    }
    out
}

/// What the relay may ask of the app: stats pages (rarely, never waiting), no icons.
fn hooks() -> Arc<sync::Hooks> {
    static LAST: AtomicU64 = AtomicU64::new(0);
    Arc::new(sync::Hooks {
        stats: Box::new(|_wait| {
            let now = sync::store::now_ms();
            if now.saturating_sub(LAST.load(Ordering::SeqCst)) > STATS_EVERY_MS {
                LAST.store(now, Ordering::SeqCst);
                crate::companion::export_stats(false);
            }
        }),
        icons: Box::new(|_, _, _| json!({ "apps": {}, "names": {}, "sites": {} })),
    })
}

/// The `relay-cycle` event: ok or the error in plain words, and conflicts with device names.
fn cycle_event(home: &Path, r: &Result<relay::Report, BackendError>) -> Value {
    let devices = sync::store::load_devices(home);
    let name_of = |id: &str| -> String {
        devices
            .iter()
            .find(|d| d["device_id"].as_str() == Some(id))
            .and_then(|d| d["name"].as_str())
            .unwrap_or(id)
            .to_string()
    };
    match r {
        Ok(rep) => {
            let conflicts: Vec<Value> = rep
                .edits
                .conflicts
                .iter()
                .map(|c| {
                    json!({
                        "device": name_of(c["lost"]["device"].as_str().unwrap_or("")),
                        "op": c["lost"]["op"],
                        "target": c["lost"]["target"],
                        "reason": c.get("reason"),
                    })
                })
                .collect();
            json!({ "ok": true, "conflicts": conflicts, "backup": rep.backup.as_ref().map(|b| b.files) })
        }
        Err(e) => {
            json!({ "ok": false, "error": { "kind": relay::error_key(&e.kind), "message": e.msg } })
        }
    }
}

impl Relay {
    /// At app start (the thread idles while the relay is off).
    pub fn start(&self, app: tauri::AppHandle) {
        let Ok(mut s) = self.svc.lock() else { return };
        if s.is_some() {
            return;
        }
        *s = Some(service::Service::start(service::Env {
            home: Box::new(data_home),
            built_in_client: BUILT_IN,
            hooks: Some(hooks()),
            db_copy: Some(Box::new(db_copy)),
            on_cycle: Box::new(move |home, r| {
                let _ = app.emit("relay-cycle", cycle_event(home, r));
            }),
        }));
    }

    fn with(&self, f: impl FnOnce(&service::Service)) {
        if let Ok(s) = self.svc.lock() {
            if let Some(s) = s.as_ref() {
                f(s);
            }
        }
    }

    fn reset(&self) {
        self.with(|s| s.reset());
    }

    fn busy(&self) -> bool {
        let mut b = false;
        self.with(|s| b = s.busy());
        b
    }
}

fn status_of(r: &Relay) -> Value {
    let home = data_home();
    let mut v = relay::status(&home);
    let client = google::client(&home, BUILT_IN);
    v["google"] = json!({
        "account": google::account(&home),
        "configured": client.is_some(),
        "client_source": client.as_ref().map(|c| c.source),
        "own_client_id": client.as_ref().filter(|c| c.source == "own").map(|c| c.id.clone()),
    });
    v["busy"] = json!(r.busy());
    v
}

#[tauri::command]
pub fn relay_status(state: tauri::State<'_, Relay>) -> Value {
    status_of(state.inner())
}

/// Turn the relay on or off, or change where it is (`gdrive` | `folder` + a folder).
#[tauri::command]
pub fn relay_set(
    state: tauri::State<'_, Relay>,
    enabled: Option<bool>,
    backend: Option<String>,
    folder: Option<String>,
) -> Result<Value, String> {
    let home = data_home();
    let mut s = relay::settings(&home);
    if let Some(b) = backend {
        if !matches!(b.as_str(), "gdrive" | "folder") {
            return Err("unknown relay kind".into());
        }
        s["backend"] = json!(b);
    }
    if let Some(f) = folder {
        s["folder"] = json!(f.trim());
    }
    if let Some(on) = enabled {
        if on {
            if s["backend"] == json!("folder")
                && !Path::new(s["folder"].as_str().unwrap_or("")).is_dir()
            {
                return Err("That folder is not there. Choose another one.".into());
            }
            relay::crypto::load_or_create(&home)?;
        }
        s["enabled"] = json!(on);
    }
    relay::save_settings(&home, &s).map_err(|e| format!("cannot save the setting: {e}"))?;
    state.reset();
    Ok(status_of(state.inner()))
}

#[tauri::command]
pub fn relay_sync_now(state: tauri::State<'_, Relay>) -> Value {
    state.with(|s| s.sync_now());
    status_of(state.inner())
}

#[tauri::command]
pub fn relay_backup_now(state: tauri::State<'_, Relay>) -> Value {
    state.with(|s| s.backup_now());
    status_of(state.inner())
}

/// Sign in with Google in the browser (drive.appdata only). Waits up to 5 minutes.
#[tauri::command]
pub async fn google_connect(app: tauri::AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || -> Result<Value, String> {
        let home = data_home();
        let client = google::client(&home, BUILT_IN).ok_or_else(|| {
            "Google sign-in isn't set up in this build. Add your own client under Advanced."
                .to_string()
        })?;
        let open = |url: &str| crate::open::open_target("url".into(), url.to_string());
        let acc = google::connect(
            &home,
            &client,
            &[google::SCOPE_DRIVE_APPDATA],
            &google::Endpoints::default(),
            &open,
            google::SIGN_IN_TIMEOUT,
        )?;
        let mut s = relay::settings(&home);
        s["account_email"] = acc["email"].clone();
        let _ = relay::save_settings(&home, &s);
        let r = app.state::<Relay>();
        r.reset();
        Ok(status_of(r.inner()))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Forget the Google sign-in (revoked at Google too). A Drive relay turns off.
#[tauri::command]
pub async fn google_disconnect(app: tauri::AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || -> Result<Value, String> {
        let home = data_home();
        google::disconnect(&home, &google::Endpoints::default());
        let mut s = relay::settings(&home);
        s["account_email"] = Value::Null;
        if s["backend"] == json!("gdrive") {
            s["enabled"] = json!(false);
        }
        relay::save_settings(&home, &s).map_err(|e| e.to_string())?;
        let r = app.state::<Relay>();
        r.reset();
        Ok(status_of(r.inner()))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Fetch the calendar before a build or on "Sync now" (nothing when it is off). A
/// failure never stops the build: Settings shows it.
pub fn sync_calendar() {
    let home = data_home();
    let client = google::client(&home, BUILT_IN);
    let ep = google::Endpoints::default();
    let _ = sync::calendar::sync(&home, client, ep, sync::calendar::API);
}

#[tauri::command]
pub fn calendar_status() -> Value {
    sync::calendar::status(&data_home())
}

#[tauri::command]
pub async fn calendar_sync() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(|| {
        sync_calendar();
        calendar_status()
    })
    .await
    .map_err(|e| e.to_string())
}

/// Adds `calendar.readonly` to the Google sign-in (asked only when Calendar is turned on).
#[tauri::command]
pub async fn calendar_connect() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(|| -> Result<Value, String> {
        let home = data_home();
        let client = google::client(&home, BUILT_IN).ok_or_else(|| {
            "Google sign-in isn't set up in this build. Add your own client under Sync & backup › Advanced."
                .to_string()
        })?;
        let open = |url: &str| crate::open::open_target("url".into(), url.to_string());
        google::connect(
            &home,
            &client,
            &[sync::calendar::SCOPE_CALENDAR],
            &google::Endpoints::default(),
            &open,
            google::SIGN_IN_TIMEOUT,
        )?;
        sync_calendar();
        Ok(calendar_status())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn calendar_disconnect() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(|| {
        sync::calendar::disconnect(&data_home(), &google::Endpoints::default());
        calendar_status()
    })
    .await
    .map_err(|e| e.to_string())
}

/// Settings › Advanced: the owner's own OAuth client (an empty id goes back to the built-in one).
#[tauri::command]
pub fn google_set_client(
    state: tauri::State<'_, Relay>,
    id: String,
    secret: String,
) -> Result<Value, String> {
    google::set_own_client(&data_home(), &id, &secret)?;
    state.reset();
    Ok(status_of(state.inner()))
}
