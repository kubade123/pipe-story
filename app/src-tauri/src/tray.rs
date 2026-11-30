//! Tray icon and menu (M3, PRD §3.5):
//! Open today's episode · Record a note · Pause tracking (15 min / 1 h /
//! until resumed) · Resume tracking · Run episode now · Settings · Quit.
//! A paused-state icon and tooltip while tracking is paused.

use std::sync::Mutex;
use std::time::Duration;

use serde_json::json;
use tauri::image::Image;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::{MouseButton, MouseButtonState, TrayIcon, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, Wry};

use crate::morning::BUILD_LOCK;
use crate::tracking::{self, app_log};
use crate::{cli_capture, collector_exe, data_home};

pub struct TrayState {
    pub tray: TrayIcon<Wry>,
    pub pause: Submenu<Wry>,
    pub resume: MenuItem<Wry>,
    pub run: MenuItem<Wry>,
    pub last: Mutex<Option<Option<String>>>,
}

const ICON: &[u8] = include_bytes!("../icons/tray.png");
const ICON_PAUSED: &[u8] = include_bytes!("../icons/tray-paused.png");

/// Bring the main window forward (it hides to the tray when closed).
pub fn show_main(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
}

/// The window opens on `view` ("episode:latest", "episode:YYYY-MM-DD", "settings", ...).
pub fn navigate(app: &AppHandle, view: &str) {
    show_main(app);
    let _ = app.emit("navigate", json!({ "view": view }));
}

pub fn build(app: &AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open today's episode", true, None::<&str>)?;
    let note = MenuItem::with_id(
        app,
        "note",
        "Record a note (coming in the next version)",
        false,
        None::<&str>,
    )?;
    let p15 = MenuItem::with_id(app, "pause15", "For 15 minutes", true, None::<&str>)?;
    let p60 = MenuItem::with_id(app, "pause60", "For 1 hour", true, None::<&str>)?;
    let pinf = MenuItem::with_id(app, "pause", "Until I resume", true, None::<&str>)?;
    let pause = Submenu::with_id_and_items(
        app,
        "pausemenu",
        "Pause tracking",
        true,
        &[&p15, &p60, &pinf],
    )?;
    let resume = MenuItem::with_id(app, "resume", "Resume tracking", false, None::<&str>)?;
    let run = MenuItem::with_id(app, "run", "Run episode now", true, None::<&str>)?;
    let settings = MenuItem::with_id(app, "settings", "Settings", true, None::<&str>)?;
    let quit = MenuItem::with_id(
        app,
        "quit",
        "Quit PipeStory (stops tracking)",
        true,
        None::<&str>,
    )?;
    let sep1 = PredefinedMenuItem::separator(app)?;
    let sep2 = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(
        app,
        &[
            &open, &note, &sep1, &pause, &resume, &run, &sep2, &settings, &quit,
        ],
    )?;
    let tray = TrayIconBuilder::with_id("pipestory")
        .icon(Image::from_bytes(ICON)?)
        .tooltip("PipeStory")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, ev| on_menu(app, ev.id().as_ref()))
        .on_tray_icon_event(|tray, ev| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = ev
            {
                show_main(tray.app_handle());
            }
        })
        .build(app)?;
    app.manage(TrayState {
        tray,
        pause,
        resume,
        run,
        last: Mutex::new(None),
    });
    refresh(app);
    let h = app.clone();
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(15));
        refresh(&h);
    });
    Ok(())
}

/// Icon, tooltip and Pause/Resume items follow the pause file.
pub fn refresh(app: &AppHandle) {
    let Some(st) = app.try_state::<TrayState>() else {
        return;
    };
    let label = tracking::pause_label(tracking::pause_state(&data_home()));
    let mut last = st.last.lock().unwrap_or_else(|e| e.into_inner());
    if last.as_ref() == Some(&label) {
        return;
    }
    let paused = label.is_some();
    let icon = if paused { ICON_PAUSED } else { ICON };
    if let Ok(img) = Image::from_bytes(icon) {
        let _ = st.tray.set_icon(Some(img));
    }
    let tip = match &label {
        Some(l) => format!("PipeStory: {l}"),
        None => "PipeStory: tracking".to_string(),
    };
    let _ = st.tray.set_tooltip(Some(&tip));
    let _ = st.pause.set_enabled(!paused);
    let _ = st.resume.set_enabled(paused);
    let _ = st.resume.set_text(match &label {
        Some(l) => format!("Resume tracking ({})", l.to_lowercase()),
        None => "Resume tracking".to_string(),
    });
    *last = Some(label);
    let _ = app.emit("tracking", tracking::status_json(&collector_exe()));
}

fn on_menu(app: &AppHandle, id: &str) {
    let home = data_home();
    match id {
        "open" => navigate(app, "episode:latest"),
        "settings" => navigate(app, "settings"),
        "note" => navigate(app, "note:today"),
        "pause15" | "pause60" | "pause" => {
            let m = match id {
                "pause15" => Some(15),
                "pause60" => Some(60),
                _ => None,
            };
            if let Err(e) = tracking::pause(&home, m) {
                app_log(&home, &e);
            }
            force_refresh(app);
        }
        "resume" => {
            tracking::resume(&home);
            force_refresh(app);
        }
        "run" => run_now(app),
        "quit" => quit(app),
        _ => {}
    }
}

pub fn force_refresh(app: &AppHandle) {
    if let Some(st) = app.try_state::<TrayState>() {
        *st.last.lock().unwrap_or_else(|e| e.into_inner()) = None;
    }
    refresh(app);
}

/// Build today's episode so far (like Health's button), then open it.
fn run_now(app: &AppHandle) {
    let h = app.clone();
    if let Some(st) = app.try_state::<TrayState>() {
        let _ = st.run.set_enabled(false);
        let _ = st.run.set_text("Building today's episode…");
    }
    let _ = app.emit("build", json!({"state": "running", "by": "tray"}));
    std::thread::spawn(move || {
        let res = {
            let _g = BUILD_LOCK.lock().unwrap_or_else(|e| e.into_inner());
            cli_capture(
                &[
                    "run".into(),
                    "--date".into(),
                    "today".into(),
                    "--force".into(),
                ],
                None,
            )
        };
        let code = res
            .as_ref()
            .ok()
            .and_then(|r| r.get("code").and_then(|c| c.as_i64()))
            .unwrap_or(-1);
        app_log(
            &data_home(),
            &format!("tray: run episode now finished with code {code}"),
        );
        if let Some(st) = h.try_state::<TrayState>() {
            let _ = st.run.set_enabled(true);
            let _ = st.run.set_text("Run episode now");
        }
        let _ = h.emit(
            "build",
            json!({"state": "done", "by": "tray", "code": code}),
        );
        navigate(&h, "episode:today");
    });
}

/// Quit: the collector runs under the app, so it stops too.
pub fn quit(app: &AppHandle) {
    tracking::stop_collector(&collector_exe());
    app_log(&data_home(), "quit from the tray; collector stopped");
    app.exit(0);
}
