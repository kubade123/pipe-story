//! Settings → Phone companion: starts and stops the in-process sync service
//! (`sync/`), shows the pairing QR code, lists and unpairs phones. Off by default;
//! the on/off choice is kept in `sync/state.json` and restored at app start.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::Manager;

use crate::{data_home, sync};

static EXPORTING: AtomicBool = AtomicBool::new(false);

/// 0.17 Stats on the phone: `pipestory stats export` writes the pages the sync service
/// serves. One run at a time; `wait` (a phone has no pages yet) waits for it to finish.
pub(crate) fn export_stats(wait: bool) {
    if !EXPORTING.swap(true, Ordering::SeqCst) {
        let job = || {
            let args = ["stats".to_string(), "export".to_string()];
            let r = crate::cli_capture_within(&args, None, Some(Duration::from_secs(120)));
            if let Err(e) = r {
                sync::store::log(&data_home(), &format!("stats export failed: {e}"));
            }
            EXPORTING.store(false, Ordering::SeqCst);
        };
        if wait {
            job();
            return;
        }
        let _ = std::thread::Builder::new()
            .name("stats-export".into())
            .spawn(job);
        return;
    }
    if wait {
        let t = Instant::now();
        while EXPORTING.load(Ordering::SeqCst) && t.elapsed() < sync::stats::FIRST_WAIT {
            std::thread::sleep(Duration::from_millis(250));
        }
    }
}

fn hooks() -> Arc<sync::Hooks> {
    Arc::new(sync::Hooks {
        stats: Box::new(export_stats),
        icons: Box::new(|apps, names, sites| {
            crate::icons::lookup(
                &data_home(),
                &crate::icons::chrome_user_data(),
                apps,
                names,
                sites,
            )
        }),
    })
}

#[derive(Default)]
pub struct Companion {
    service: Mutex<Option<sync::Service>>,
    error: Mutex<Option<String>>,
}

impl Companion {
    pub(crate) fn start(&self) -> Result<(), String> {
        let mut svc = self.service.lock().map_err(|e| e.to_string())?;
        if svc.is_none() {
            let r = sync::Service::start(sync::Options {
                home: data_home(),
                hooks: Some(hooks()),
                ..Default::default()
            });
            *self.error.lock().map_err(|e| e.to_string())? = r.as_ref().err().cloned();
            *svc = Some(r?);
        }
        Ok(())
    }

    pub(crate) fn is_running(&self) -> bool {
        self.service.lock().map(|s| s.is_some()).unwrap_or(false)
    }

    pub(crate) fn stop(&self) {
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
            "advertised": running.map(|s| s.advertised().to_vec()).unwrap_or_default(),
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

/// Remove a phone. With the relay's key made, the key is changed too (docs/RELAY.md §2.4):
/// the removed phone cannot read anything new, even from the Drive.
#[tauri::command]
pub fn companion_unpair(
    app: tauri::AppHandle,
    state: tauri::State<'_, Companion>,
    device_id: String,
) -> Result<Value, String> {
    if sync::relay::revoke(&data_home(), &device_id)? {
        if let Some(r) = app.try_state::<crate::relay_service::Relay>() {
            r.reset_after_revoke();
        }
    }
    Ok(state.status())
}

// ------------------------------------------------------------ reachability --

/// The exe the firewall rules are for: this app (it hosts the sync service).
fn app_exe() -> String {
    std::env::current_exe()
        .map(|p| p.display().to_string())
        .unwrap_or_default()
}

/// Windows: firewall rules for the app and the network profile of each adapter
/// (language-neutral JSON from PowerShell; nothing is changed).
#[cfg(windows)]
fn windows_probe() -> Option<sync::diag::Probe> {
    let mut c = std::process::Command::new("powershell.exe");
    crate::hidden(&mut c).args([
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        &sync::diag::probe_script(&app_exe()),
    ]);
    let out = c.output().ok()?;
    sync::diag::parse_probe(&String::from_utf8_lossy(&out.stdout))
}

#[cfg(not(windows))]
fn windows_probe() -> Option<sync::diag::Probe> {
    None
}

impl Companion {
    fn reachability(&self) -> Value {
        let probe = windows_probe();
        let svc = self.service.lock().ok();
        let running = svc.as_ref().and_then(|s| s.as_ref());
        let listening = running.map(|s| s.addr().to_string());
        let advertised: Vec<String> = running.map(|s| s.advertised().to_vec()).unwrap_or_default();
        let ifaces: Vec<(String, String)> = running
            .map(|s| {
                s.candidates()
                    .iter()
                    .map(|c| (c.interface.clone(), c.ip.to_string()))
                    .collect()
            })
            .unwrap_or_default();
        let (seen, n) = running.map(|s| s.last_seen()).unwrap_or((None, 0));
        let port = running
            .map(|s| s.addr().port())
            .unwrap_or_else(|| sync::store::port(&data_home()));
        let mut v = sync::diag::assess(
            listening.as_deref(),
            &advertised,
            &ifaces,
            probe.as_ref(),
            seen.as_ref(),
            n,
            port,
        );
        v["candidates"] = json!(running
            .map(|s| s
                .candidates()
                .iter()
                .map(
                    |c| json!({"ip": c.ip.to_string(), "interface": c.interface, "score": c.score})
                )
                .collect::<Vec<_>>())
            .unwrap_or_default());
        v
    }
}

/// Settings → Phone companion → "Check phone reachability".
#[tauri::command]
pub async fn companion_check(state: tauri::State<'_, Companion>) -> Result<Value, String> {
    Ok(state.reachability())
}

/// "Repair": remove every firewall rule for this app (also block rules left by a
/// dismissed Windows prompt) and add the PipeStory rule, elevated (Windows asks).
#[tauri::command]
pub async fn companion_fix_firewall(state: tauri::State<'_, Companion>) -> Result<Value, String> {
    #[cfg(windows)]
    {
        let port = state
            .service
            .lock()
            .ok()
            .and_then(|s| s.as_ref().map(|s| s.addr().port()))
            .unwrap_or(sync::store::DEFAULT_PORT);
        let cmds = sync::diag::repair_commands(&app_exe(), port);
        let script = std::env::temp_dir().join("pipestory-firewall.cmd");
        std::fs::write(&script, format!("@echo off\r\n{}\r\n", cmds.join("\r\n")))
            .map_err(|e| e.to_string())?;
        let ps = format!(
            "try {{ $p = Start-Process -FilePath '{}' -Verb RunAs -WindowStyle Hidden -Wait -PassThru; exit $p.ExitCode }} catch {{ exit 1223 }}",
            script.display().to_string().replace('\'', "''")
        );
        let mut c = std::process::Command::new("powershell.exe");
        crate::hidden(&mut c).args([
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            &ps,
        ]);
        let code = c.status().map_err(|e| e.to_string())?.code().unwrap_or(-1);
        let _ = std::fs::remove_file(&script);
        sync::store::log(
            &data_home(),
            &format!("firewall repair finished with code {code}"),
        );
        if code == 1223 {
            return Err("Windows did not get permission (the question was answered No). Nothing was changed.".into());
        }
        if code != 0 {
            return Err(format!(
                "Windows Firewall could not be changed (code {code})."
            ));
        }
    }
    Ok(state.reachability())
}

/// Opens Windows' network settings, where a network can be set to Private.
#[tauri::command]
pub fn companion_open_network_settings() -> Result<(), String> {
    #[cfg(windows)]
    {
        std::process::Command::new("explorer.exe")
            .arg("ms-settings:network-status")
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
    #[cfg(not(windows))]
    Err("only on Windows".into())
}
