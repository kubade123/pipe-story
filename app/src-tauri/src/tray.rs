//! Tray icon and menu (M3, PRD §3.5):
//! Open today's episode · Record a note · Pause tracking (PC + phone / PC only /
//! phone only, each 15 min / 1 h / until resumed; 0.16) · Resume tracking · Run
//! episode now · Settings · Quit. A paused-state icon and a tooltip that says what is
//! paused ("PC paused until 15:30 · phone recording") while anything is paused.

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
    /// PC + phone / PC only / phone only, under Pause
    pub scopes: Vec<(Submenu<Wry>, &'static str)>,
    pub resume: MenuItem<Wry>,
    pub run: MenuItem<Wry>,
    /// the items whose text never changes except with the language
    pub fixed: Vec<(MenuItem<Wry>, &'static str)>,
    pub last: Mutex<Option<Option<String>>>,
}

fn t(key: &str) -> String {
    tr(key, &[])
}

/// "PC paused until 15:30 · phone recording" (0.16): both sides, in the app language.
pub fn both_text(
    pc: Option<Option<chrono::DateTime<chrono::Utc>>>,
    phone: Option<Option<chrono::DateTime<chrono::Utc>>>,
) -> Option<String> {
    if pc.is_none() && phone.is_none() {
        return None;
    }
    let side = |p: Option<Option<chrono::DateTime<chrono::Utc>>>, who: &str| match p {
        None => t(&format!("tray.{who}_recording")),
        Some(None) => t(&format!("tray.{who}_paused_forever")),
        Some(Some(at)) => tr(
            &format!("tray.{who}_paused_until"),
            &[(
                "time",
                at.with_timezone(&chrono::Local).format("%H:%M").to_string(),
            )],
        ),
    };
    Some(format!("{} · {}", side(pc, "pc"), side(phone, "phone")))
}

/// Tray item id -> (scope, minutes): `pause:both:15`, `pause:pc:0` (0 = until resumed).
pub fn parse_pause_id(id: &str) -> Option<(tracking::Scope, Option<i64>)> {
    let mut it = id.split(':');
    if it.next()? != "pause" {
        return None;
    }
    let scope = tracking::Scope::parse(Some(it.next()?))?;
    let m: i64 = it.next()?.parse().ok()?;
    Some((scope, (m > 0).then_some(m)))
}

const ICON: &[u8] = include_bytes!("../icons/tray.png");
const ICON_PAUSED: &[u8] = include_bytes!("../icons/tray-paused.png");
const ICON_SHOTS: &[u8] = include_bytes!("../icons/tray-shots.png");
const ICON_ERROR: &[u8] = include_bytes!("../icons/tray-error.png");

/// The recorder should be running (the owner wants it, nothing is paused) but is not:
/// the tray shows a red dot until the supervisor has it back (0.17).
pub fn recorder_error(wanted: Option<bool>, paused: bool, running: bool) -> bool {
    wanted == Some(true) && !paused && !running
}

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
    let mut fixed_items: Vec<(MenuItem<Wry>, &'static str)> = Vec::new();
    let mut scopes = Vec::new();
    for (scope, key) in [
        ("both", "tray.scope_both"),
        ("pc", "tray.scope_pc"),
        ("phone", "tray.scope_phone"),
    ] {
        let mut items = Vec::new();
        for (m, k) in [
            (15, "tray.pause15"),
            (60, "tray.pause60"),
            (0, "tray.pause_forever"),
        ] {
            let it =
                MenuItem::with_id(app, format!("pause:{scope}:{m}"), t(k), true, None::<&str>)?;
            fixed_items.push((it.clone(), k));
            items.push(it);
        }
        let refs: Vec<&dyn tauri::menu::IsMenuItem<Wry>> = items
            .iter()
            .map(|i| i as &dyn tauri::menu::IsMenuItem<Wry>)
            .collect();
        let sub =
            Submenu::with_id_and_items(app, format!("pausemenu:{scope}"), t(key), true, &refs)?;
        scopes.push((sub, key));
    }
    let scope_refs: Vec<&dyn tauri::menu::IsMenuItem<Wry>> = scopes
        .iter()
        .map(|(s, _)| s as &dyn tauri::menu::IsMenuItem<Wry>)
        .collect();
    let pause = Submenu::with_id_and_items(app, "pausemenu", t("tray.pause"), true, &scope_refs)?;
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
        scopes,
        resume,
        run,
        fixed: {
            let mut f = vec![
                (open, "tray.open"),
                (note, "tray.note"),
                (settings, "tray.settings"),
                (quit, "tray.quit"),
            ];
            f.extend(fixed_items);
            f
        },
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
        for (sub, key) in &st.scopes {
            let _ = sub.set_text(t(key));
        }
        let _ = st.run.set_text(t("tray.run"));
    }
    force_refresh(app);
}

/// Icon, tooltip and Pause/Resume items follow the pause file.
pub fn refresh(app: &AppHandle) {
    let Some(st) = app.try_state::<TrayState>() else {
        return;
    };
    let (pc, phone) = (
        tracking::pause_state(&data_home()),
        tracking::phone_pause_state(&data_home()),
    );
    let pause = both_text(pc, phone);
    let shots_on = screenshots_on(&data_home());
    let error = recorder_error(
        tracking::wanted(&data_home()),
        pause.is_some(),
        tracking::collector_running(&collector_exe()),
    );
    let label = pause
        .clone()
        .map(|p| format!("{p}|{shots_on}|{error}"))
        .or(Some(format!("|{shots_on}|{error}")));
    let mut last = st.last.lock().unwrap_or_else(|e| e.into_inner());
    if last.as_ref() == Some(&label) {
        return;
    }
    let paused = pause.is_some();
    let icon = if paused {
        ICON_PAUSED
    } else if error {
        ICON_ERROR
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
        None if error => t("tray.tip_error"),
        None if shots_on => t("tray.tip_shots"),
        None => t("tray.tip_tracking"),
    };
    let _ = st.tray.set_tooltip(Some(&tip));
    let _ = st.pause.set_enabled(pc.is_none() || phone.is_none());
    let _ = st.resume.set_enabled(paused);
    let _ = st.resume.set_text(match &pause {
        Some(l) => tr("tray.resume_label", &[("label", l.clone())]),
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
        p if p.starts_with("pause:") => {
            if let Some((scope, m)) = parse_pause_id(p) {
                if let Err(e) = tracking::pause(&home, m, scope) {
                    app_log(&home, &e);
                }
            }
            force_refresh(app);
        }
        "resume" => {
            tracking::resume(&home, tracking::Scope::Both);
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pause_menu_ids() {
        assert_eq!(
            parse_pause_id("pause:both:15"),
            Some((tracking::Scope::Both, Some(15)))
        );
        assert_eq!(
            parse_pause_id("pause:phone:0"),
            Some((tracking::Scope::Phone, None))
        );
        assert_eq!(
            parse_pause_id("pause:pc:60"),
            Some((tracking::Scope::Pc, Some(60)))
        );
        assert_eq!(parse_pause_id("pause:tv:15"), None);
        assert_eq!(parse_pause_id("resume"), None);
        assert_eq!(both_text(None, None), None);
    }

    #[test]
    fn error_only_when_it_should_be_recording() {
        assert!(recorder_error(Some(true), false, false));
        assert!(!recorder_error(Some(true), false, true));
        assert!(!recorder_error(Some(true), true, false)); // paused: not an error
        assert!(!recorder_error(Some(false), false, false)); // the owner stopped it
        assert!(!recorder_error(None, false, false)); // never decided (first run)
    }
}
