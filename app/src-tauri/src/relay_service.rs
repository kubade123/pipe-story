//! Settings › Sync & backup (docs/RELAY.md): the desktop app's side of the relay. The work
//! is done in `sync/relay/` (no Tauri types, tested in `mobile/pc-sync`); this file starts
//! its thread, gives it the build lock for the database copy, tells the UI after each cycle
//! (`relay-cycle`: conflicts go to the Jobs page) and holds the Settings commands.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::{json, Value};
use tauri::{Emitter, Manager};

use crate::{data_home, sync};
use sync::relay::{self, backend::BackendError, google, phrase, restore, service};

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
    /// a recovery phrase shown to the owner, waiting for the 3 words (memory only)
    pending: Mutex<Option<phrase::Pending>>,
    /// the keys a typed phrase opened, for the restore the owner is setting up
    unlocked: Mutex<Option<Arc<phrase::RingAndKek>>>,
    cancel: Arc<AtomicBool>,
    restoring: Arc<AtomicBool>,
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
            json!({ "ok": true, "conflicts": conflicts, "backup": rep.backup.as_ref().map(|b| b.files), "stood_down": rep.stood_down })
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

    /// A device was removed and the key changed: the next cycle finishes the rotation.
    pub fn reset_after_revoke(&self) {
        self.reset();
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
    v["restoring"] = json!(r.restoring.load(Ordering::SeqCst));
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

// ------------------------------------------------------ recovery phrase --

/// A new recovery phrase (RELAY.md §2.3): its 24 words, shown once, and the 3 positions the
/// owner must type back. Nothing is stored until [`relay_phrase_confirm`].
#[tauri::command]
pub fn relay_phrase_new(state: tauri::State<'_, Relay>) -> Result<Value, String> {
    if relay::crypto::load(&data_home())?.is_none() {
        return Err("i18n:ui.recovery.err.no_key".into());
    }
    let p = phrase::Pending::new();
    let words = p.words();
    let list: Vec<&str> = words.split(' ').collect();
    let out = json!({ "words": list, "ask": p.ask });
    *state.pending.lock().map_err(|e| e.to_string())? = Some(p);
    Ok(out)
}

/// The 3 words typed back: right, the phrase's key is kept (never the words) and the relay
/// thread uploads the wrapped keys; wrong, nothing changes.
#[tauri::command]
pub fn relay_phrase_confirm(
    state: tauri::State<'_, Relay>,
    answers: Vec<String>,
) -> Result<Value, String> {
    let home = data_home();
    let mut pending = state.pending.lock().map_err(|e| e.to_string())?;
    let p = pending.as_ref().ok_or("i18n:ui.recovery.err.expired")?;
    if !p.check(&answers) {
        return Err("i18n:ui.recovery.err.confirm".into());
    }
    relay::crypto::set_phrase_kek(&home, &p.kek())?;
    *pending = None;
    drop(pending);
    mark_prompted(&home);
    sync::store::log(&home, "relay: a new recovery phrase was made");
    state.reset();
    Ok(status_of(state.inner()))
}

#[tauri::command]
pub fn relay_phrase_cancel(state: tauri::State<'_, Relay>) {
    if let Ok(mut p) = state.pending.lock() {
        *p = None;
    }
}

fn mark_prompted(home: &Path) {
    let mut s = relay::settings(home);
    s["phrase_prompted"] = json!(true);
    let _ = relay::save_settings(home, &s);
}

/// The owner saw the one-time "make your recovery phrase" prompt (relay on before 1c).
#[tauri::command]
pub fn relay_phrase_prompted(state: tauri::State<'_, Relay>) -> Value {
    mark_prompted(&data_home());
    status_of(state.inner())
}

// -------------------------------------------------------------- restore --

fn backend_for_restore(
    backend: Option<String>,
    folder: Option<String>,
) -> Result<Box<dyn relay::backend::Backend>, String> {
    let home = data_home();
    let mut s = relay::settings(&home);
    if s["enabled"] != json!(true) {
        if let Some(b) = backend.filter(|b| matches!(b.as_str(), "gdrive" | "folder")) {
            s["backend"] = json!(b);
        }
        if let Some(f) = folder {
            s["folder"] = json!(f.trim());
        }
        relay::save_settings(&home, &s).map_err(|e| e.to_string())?;
    }
    service::make_backend(&home, BUILT_IN).map_err(|e| e.msg)
}

/// Step 1 of a restore: is there a backup? `{keywrap, snapshots, newest_ms, data_files}`.
#[tauri::command]
pub async fn restore_peek(
    backend: Option<String>,
    folder: Option<String>,
) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let b = backend_for_restore(backend, folder)?;
        let mut v = restore::peek(b.as_ref())?;
        v["data_files"] = json!(restore::data_files(&data_home()).len());
        Ok(v)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Step 2: the typed phrase opens the keys; the snapshots they open, newest first.
#[tauri::command]
pub async fn restore_unlock(app: tauri::AppHandle, words: String) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let words = zeroize::Zeroizing::new(words);
        let b = backend_for_restore(None, None)?;
        let rk = phrase::open_keywrap(b.as_ref(), &words)?;
        let (list, unreadable) = restore::overview(b.as_ref(), &rk.ring)?;
        let r = app.state::<Relay>();
        *r.unlocked.lock().map_err(|e| e.to_string())? = Some(Arc::new(rk));
        Ok(json!({ "snapshots": list, "unreadable": unreadable }))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Step 3: restore a snapshot into the data folder, on its own thread. `relay-restore`
/// events: `{progress}`, then `{done: files}` or `{error}`. The relay is off meanwhile.
#[tauri::command]
pub fn restore_start(
    app: tauri::AppHandle,
    state: tauri::State<'_, Relay>,
    snapshot: String,
    overwrite: bool,
) -> Result<(), String> {
    let rk = state
        .unlocked
        .lock()
        .map_err(|e| e.to_string())?
        .clone()
        .ok_or("i18n:ui.recovery.err.expired")?;
    if state.restoring.swap(true, Ordering::SeqCst) {
        return Err("i18n:ui.restore.err.running".into());
    }
    let home = data_home();
    let mut s = relay::settings(&home);
    let was_on = s["enabled"] == json!(true);
    s["enabled"] = json!(false);
    let _ = relay::save_settings(&home, &s);
    state.reset();
    state.cancel.store(false, Ordering::SeqCst);
    let (cancel, restoring) = (state.cancel.clone(), state.restoring.clone());
    std::thread::spawn(move || {
        let r = (|| -> Result<usize, String> {
            let b = service::make_backend(&home, BUILT_IN).map_err(|e| e.msg)?;
            // no episode build writes to the data folder while it is replaced
            let _g = crate::morning::BUILD_LOCK
                .lock()
                .unwrap_or_else(|e| e.into_inner());
            let req = restore::Request {
                snapshot_path: &snapshot,
                overwrite,
                fail_after_moves: None,
            };
            let a = app.clone();
            let progress = move |p: &restore::Progress| {
                let _ = a.emit("relay-restore", json!({ "progress": p.json() }));
            };
            restore::run(&home, b.as_ref(), &rk, &req, &progress, &cancel)
        })();
        let ev = match r {
            Ok(n) => {
                // this PC is the brain now: the relay goes on with the restored keys
                let mut s = relay::settings(&home);
                s["enabled"] = json!(true);
                s["phrase_prompted"] = json!(true);
                let _ = relay::save_settings(&home, &s);
                if let Some(r) = app.try_state::<Relay>() {
                    if let Ok(mut u) = r.unlocked.lock() {
                        *u = None;
                    }
                    r.reset();
                }
                json!({ "done": n })
            }
            Err(e) => {
                // stopped before any file moved: the relay goes on as before. Stopped while
                // moving (a held file): the relay stays off until Finish or Undo (§7.1)
                if was_on && !restore::unfinished(&home) {
                    let mut s = relay::settings(&home);
                    s["enabled"] = json!(true);
                    let _ = relay::save_settings(&home, &s);
                    if let Some(r) = app.try_state::<Relay>() {
                        r.reset();
                    }
                }
                json!({ "error": e })
            }
        };
        restoring.store(false, Ordering::SeqCst);
        let _ = app.emit("relay-restore", ev);
    });
    Ok(())
}

/// Stop a running restore (what is downloaded stays staged; starting again resumes).
#[tauri::command]
pub fn restore_cancel(state: tauri::State<'_, Relay>) {
    state.cancel.store(true, Ordering::SeqCst);
}

/// Turn the relay on again (or not) and wake its thread.
fn relay_on(app: &tauri::AppHandle, home: &Path, on: bool) {
    let mut s = relay::settings(home);
    s["enabled"] = json!(on);
    if on {
        s["phrase_prompted"] = json!(true);
    }
    let _ = relay::save_settings(home, &s);
    if let Some(r) = app.try_state::<Relay>() {
        r.reset();
    }
}

/// A restore stopped while moving files: finish it (RELAY.md §7.1). The app restarts after.
#[tauri::command]
pub fn restore_resume(
    app: tauri::AppHandle,
    state: tauri::State<'_, Relay>,
) -> Result<usize, String> {
    if state.restoring.load(Ordering::SeqCst) {
        return Err("i18n:ui.restore.err.running".into());
    }
    let home = data_home();
    let n = {
        let _g = crate::morning::BUILD_LOCK
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        restore::resume(&home)?
    };
    relay_on(&app, &home, true);
    Ok(n)
}

/// A restore stopped while moving files: undo it, the old library and keys come back
/// (RELAY.md §7.1). The app restarts after.
#[tauri::command]
pub fn restore_rollback(
    app: tauri::AppHandle,
    state: tauri::State<'_, Relay>,
) -> Result<(), String> {
    if state.restoring.load(Ordering::SeqCst) {
        return Err("i18n:ui.restore.err.running".into());
    }
    let home = data_home();
    let was_on = {
        let _g = crate::morning::BUILD_LOCK
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        restore::rollback(&home)?
    };
    relay_on(&app, &home, was_on);
    Ok(())
}

/// "Make this PC the main again" (RELAY.md §1.1): the next cycle claims the relay. Only a PC
/// with the recovery phrase's key can claim.
#[tauri::command]
pub fn relay_take_over(state: tauri::State<'_, Relay>) -> Result<(), String> {
    let home = data_home();
    if relay::brain::key(&home).is_none() {
        return Err("i18n:ui.relay.err.take_over_phrase".into());
    }
    relay::brain::ask_take_over(&home);
    state.reset();
    Ok(())
}

/// After a restore: start the app again on the restored data folder.
#[tauri::command]
pub fn restore_restart(app: tauri::AppHandle) {
    app.restart();
}
