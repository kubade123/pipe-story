//! Quick note (0.24): a system-wide hotkey (default Ctrl+Alt+N, changeable and switchable
//! off in Settings > App) that opens a small always-on-top window to type a note or hold to
//! record a voice note for the current story day. The window is the same web app
//! (`index.html?quicknote=1`); it saves through the usual notes path and asks to be closed
//! with `close_quicknote`. Nothing here leaves the PC.

use std::str::FromStr;

use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};

use crate::i18n::tr;
use crate::tracking::app_log;
use crate::{browser_args, data_home};

pub const DEFAULT_HOTKEY: &str = "Ctrl+Alt+N";
const LABEL: &str = "quicknote";

/// "Ctrl+Alt+N", "Ctrl+Shift+F9": at least one of Ctrl, Alt, Super and a key; the same rule the
/// pipeline checks when saving (settings.py valid_hotkey).
pub fn parse(s: &str) -> Result<Shortcut, String> {
    let s = s.trim();
    let parts: Vec<&str> = s.split('+').collect();
    let has_mod = parts[..parts.len().saturating_sub(1)]
        .iter()
        .any(|p| matches!(p.to_ascii_lowercase().as_str(), "ctrl" | "control" | "alt" | "super" | "cmd"));
    if parts.len() < 2 || !has_mod {
        return Err(format!("{s:?} needs Ctrl, Alt or Win plus a key"));
    }
    Shortcut::from_str(s).map_err(|e| format!("{s:?}: {e}"))
}

/// Registers (or removes) the hotkey. Called at start and after Settings are saved.
pub fn apply(app: &AppHandle, enabled: bool, hotkey: &str) -> Result<(), String> {
    let gs = app.global_shortcut();
    let _ = gs.unregister_all();
    if !enabled {
        return Ok(());
    }
    let sc = parse(hotkey)?;
    gs.on_shortcut(sc, |app, _, ev| {
        if ev.state() == ShortcutState::Pressed {
            show(app);
        }
    })
    .map_err(|e| format!("{hotkey} is taken by another program ({e})"))
}

/// Opens the small window, or brings the open one to the front. Built on its own thread:
/// creating a window from an event handler can deadlock on Windows.
pub fn show(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        if let Some(w) = app.get_webview_window(LABEL) {
            let _ = w.show();
            let _ = w.set_focus();
            return;
        }
        let mut b = WebviewWindowBuilder::new(&app, LABEL, WebviewUrl::App("index.html?quicknote=1".into()))
            .title(tr("tray.note", &[]))
            .inner_size(440.0, 300.0)
            .resizable(false)
            .maximizable(false)
            .minimizable(false)
            .always_on_top(true)
            .skip_taskbar(true)
            .center()
            .focused(true);
        // WebView2 windows of one app share a profile: same browser arguments as the main window
        if let Some(args) = browser_args(std::env::var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS").ok()) {
            b = b.additional_browser_args(&args);
        }
        if let Err(e) = b.build() {
            app_log(&data_home(), &format!("quick note window: {e}"));
        }
    });
}

#[tauri::command]
pub fn close_quicknote(app: AppHandle) {
    if let Some(w) = app.get_webview_window(LABEL) {
        let _ = w.close();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hotkeys() {
        assert!(parse("Ctrl+Alt+N").is_ok());
        assert!(parse("ctrl+shift+F9").is_ok());
        assert!(parse("N").is_err());
        assert!(parse("Shift+N").is_err());
        assert!(parse("").is_err());
        assert!(parse(DEFAULT_HOTKEY).is_ok());
    }
}
