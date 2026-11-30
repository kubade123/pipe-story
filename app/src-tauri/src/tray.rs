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

use crate::i18n::tr;
use crate::morning::BUILD_LOCK;
use crate::tracking::{self, app_log};
use crate::{cli_capture, collector_exe, data_home};

pub struct TrayState {
    pub shots: MenuItem<Wry>,
    pub tray: TrayIcon<Wry>,
    pub pause: Submenu<Wry>,
    pub resume: MenuItem<Wry>,
    pub run: MenuItem<Wry>,
    /// the items whose text never changes except with the language
    pub fixed: Vec<(MenuItem<Wry>, &'static str)>,
    pub last: Mutex<Option<Option<String>>>,
}

fn t(key: &str) -> String {
    tr(key, &[])
}

/// "Paused until 14:30" / "Paused until you resume" in the app language.
pub fn pause_text(state: Option<Option<chrono::DateTime<chrono::Utc>>>) -> Option<String> {
    match state? {
        None => Some(t("tray.paused_forever")),
        Some(at) => Some(tr(
            "tray.paused_until",
            &[(
                "time",
                at.with_timezone(&chrono::Local).format("%H:%M").to_string(),
            )],
        )),
    }
}

const ICON: &[u8] = include_bytes!("../icons/tray.png");
const ICON_PAUSED: &[u8] = include_bytes!("../icons/tray-paused.png");
const ICON_SHOTS: &[u8] = include_bytes!("../icons/tray-shots.png");

/// `[screenshots] enabled` from pipestory.toml, read only (the pipeline writes it).
pub fn screenshots_on(home: &std::path::Path) -> bool {
    let Ok(text) = std::fs::read_to_string(home.join("pipestory.toml")) else {
        return false;
    };
    let mut in_section = false;
    for line in text.lines() {
        let l = line.trim();
        if l.starts_with('[') {
            in_section = l == "[screenshots]";
        } else if in_section {
            if let Some((k, v)) = l.split_once('=') {
                if k.trim() == "enabled" {
                    return v.split('#').next().unwrap_or("").trim() == "true";
                }
            }
        }
    }
    false
}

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
    let open = MenuItem::with_id(app, "open", t("tray.open"), true, None::<&str>)?;
    let note = MenuItem::with_id(app, "note", t("tray.note"), true, None::<&str>)?;
    let p15 = MenuItem::with_id(app, "pause15", t("tray.pause15"), true, None::<&str>)?;
    let p60 = MenuItem::with_id(app, "pause60", t("tray.pause60"), true, None::<&str>)?;
    let pinf = MenuItem::with_id(app, "pause", t("tray.pause_forever"), true, None::<&str>)?;
    let pause = Submenu::with_id_and_items(
        app,
        "pausemenu",
        t("tray.pause"),
        true,
        &[&p15, &p60, &pinf],
    )?;
    let resume = MenuItem::with_id(app, "resume", t("tray.resume"), false, None::<&str>)?;
    let shots = MenuItem::with_id(app, "shots", t("tray.shots_off"), true, None::<&str>)?;
    let run = MenuItem::with_id(app, "run", t("tray.run"), true, None::<&str>)?;
    let settings = MenuItem::with_id(app, "settings", t("tray.settings"), true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", t("tray.quit"), true, None::<&str>)?;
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
        shots,
        tray,
        pause,
        resume,
        run,
        fixed: vec![
            (open, "tray.open"),
            (note, "tray.note"),
            (p15, "tray.pause15"),
            (p60, "tray.pause60"),
            (pinf, "tray.pause_forever"),
            (settings, "tray.settings"),
            (quit, "tray.quit"),
        ],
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

/// The app language changed: every label again, then the state-dependent ones.
pub fn relabel(app: &AppHandle) {
    if let Some(st) = app.try_state::<TrayState>() {
        for (item, key) in &st.fixed {
            let _ = item.set_text(t(key));
        }
        let _ = st.pause.set_text(t("tray.pause"));
        let _ = st.run.set_text(t("tray.run"));
    }
    force_refresh(app);
}

/// Icon, tooltip and Pause/Resume items follow the pause file.
pub fn refresh(app: &AppHandle) {
    let Some(st) = app.try_state::<TrayState>() else {
        return;
    };
    let pause = pause_text(tracking::pause_state(&data_home()));
    let shots_on = screenshots_on(&data_home());
    let label = pause
        .clone()
        .map(|p| format!("{p}|{shots_on}"))
        .or(Some(format!("|{shots_on}")));
    let mut last = st.last.lock().unwrap_or_else(|e| e.into_inner());
    if last.as_ref() == Some(&label) {
        return;
    }
    let paused = pause.is_some();
    let icon = if paused {
        ICON_PAUSED
    } else if shots_on {
        ICON_SHOTS
    } else {
        ICON
    };
    let _ = st.shots.set_text(if shots_on {
        t("tray.shots_on")
    } else {
        t("tray.shots_off")
    });
    if let Ok(img) = Image::from_bytes(icon) {
        let _ = st.tray.set_icon(Some(img));
    }
    let tip = match &pause {
        Some(l) => tr("tray.tip_paused", &[("label", l.clone())]),
        None if shots_on => t("tray.tip_shots"),
        None => t("tray.tip_tracking"),
    };
    let _ = st.tray.set_tooltip(Some(&tip));
    let _ = st.pause.set_enabled(!paused);
    let _ = st.resume.set_enabled(paused);
    let _ = st.resume.set_text(match &pause {
        Some(l) => tr("tray.resume_label", &[("label", l.to_lowercase())]),
        None => t("tray.resume"),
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
        "shots" => {
            let on = !screenshots_on(&home);
            let h = app.clone();
            std::thread::spawn(move || {
                let r = cli_capture(
                    &["screenshots".into(), if on { "on" } else { "off" }.into()],
                    None,
                );
                app_log(
                    &data_home(),
                    &format!(
                        "tray: screenshots {} -> {:?}",
                        if on { "on" } else { "off" },
                        r.map(|v| v["code"].clone())
                    ),
                );
                force_refresh(&h);
                let _ = h.emit("settings-changed", ());
            });
        }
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
        let _ = st.run.set_text(t("tray.running"));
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
            let _ = st.run.set_text(t("tray.run"));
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
