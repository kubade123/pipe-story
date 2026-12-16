//! PipeStory Android companion (docs/ANDROID_COMPANION.md).
//!
//! The Svelte UI calls one command, `phone`, which forwards an allowlisted call to
//! the Kotlin plugin `app.pipestory.companion.CompanionPlugin` (UsageStatsManager,
//! WorkManager, recording, QR scanning, the TLS-pinned sync client). The sync itself
//! runs in Kotlin so WorkManager can do it while the app is closed.

use serde_json::Value;
use tauri::plugin::{Builder, PluginHandle, TauriPlugin};
use tauri::{Manager, Runtime};

/// The calls the UI may make (everything else is refused).
pub const CALLS: &[&str] = &[
    "state",
    "pair",
    "scan",
    "unpair",
    "syncNow",
    "relayConnect",
    "relayDisconnect",
    "episodes",
    "episode",
    "modes",
    // 0.24 to-dos from notes
    "todos",
    "todoTick",
    // F2/I1 bet sides and story ratings
    "feedback",
    "betSide",
    "rateEpisode",
    // 0.16.1 episode photos
    "photos",
    "photo",
    // 0.21.1 a day's notes, their words and audio
    "notes",
    "noteWords",
    "noteAudio",
    // 0.13 Stats from the PC (StatsSync.kt)
    "statsIndex",
    "statsPage",
    "statsIcons",
    "openUsageAccess",
    "setPaused",
    // 0.16 pause for PC + phone
    "setPause",
    "pauseRefresh",
    "setDeviceName",
    // 0.13 music
    "setMusic",
    // sleep and steps (Health Connect)
    "setHealth",
    "askHealth",
    "openHealthSettings",
    // 0.17 daily reminder
    "setNudge",
    "takeOpen",
    "openNotificationAccess",
    "recordStart",
    "recordStop",
    "recordCancel",
    "recordStatus",
    // the notes still on the phone (waiting for the PC, or refused by it)
    "pendingNotes",
    "retryNote",
    "openAppSettings",
    "testQueueNote",
    "saveNote",
    // Share menu, widget, Settings switches, toast
    "takeLaunch",
    "shareSave",
    "shareDiscard",
    "setShareTarget",
    "setFeedback",
    "toast",
    "requestNotifications",
    "setStrings",
    "simulateDay",
    // 0.9 updates (Updater.kt)
    "updateState",
    "updateCheck",
    "updateSet",
    "updateDownload",
    "updateInstall",
    "updateOpenUnknownSources",
    "updateLater",
    "updateSetFeed",
];

pub fn allowed(call: &str) -> bool {
    CALLS.contains(&call)
}

struct Phone<R: Runtime>(Option<PluginHandle<R>>);

#[tauri::command]
async fn phone<R: Runtime>(app: tauri::AppHandle<R>, call: String, args: Option<Value>) -> Result<Value, String> {
    if !allowed(&call) {
        return Err(format!("unknown call {call}"));
    }
    let app2 = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let st = app2.state::<Phone<R>>();
        let h = st.0.as_ref().ok_or("The phone features only exist in the Android app.")?;
        h.run_mobile_plugin::<Value>(&call, args.unwrap_or(Value::Object(Default::default())))
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

fn companion<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("companion")
        .setup(|app, api| {
            #[cfg(target_os = "android")]
            let handle = Some(api.register_android_plugin("app.pipestory.companion", "CompanionPlugin")?);
            #[cfg(not(target_os = "android"))]
            let handle = {
                let _ = api;
                None
            };
            app.manage(Phone::<R>(handle));
            Ok(())
        })
        .build()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(companion())
        .invoke_handler(tauri::generate_handler![phone])
        .run(tauri::generate_context!())
        .expect("error while running the PipeStory companion");
}

#[cfg(test)]
mod tests {
    #[test]
    fn only_known_calls() {
        assert!(super::allowed("syncNow") && super::allowed("pair"));
        assert!(super::allowed("updateDownload") && super::allowed("updateState"));
        assert!(!super::allowed("exec") && !super::allowed(""));
    }
}
