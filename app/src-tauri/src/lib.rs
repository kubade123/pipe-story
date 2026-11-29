//! PipeStory app (M2): a viewer for the episodes the pipeline writes.
//!
//! * Reads `episodes/index.json` and `episodes/YYYY-MM-DD.json` from the data
//!   folder. It never opens the DuckDB file (the pipeline is its single writer).
//! * Regenerates an episode in another voice by running the pipeline CLI
//!   (`pipestory episode --date D --voice V --json --no-toast`), bundled next to
//!   the app as a sidecar.
//! * Opens on the episode named in a `pipestory://episode/YYYY-MM-DD` link
//!   (the toast's click target). The installer registers the scheme.
//!
//! No tray, autostart or collector yet (M3).

use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::Value;

/// Same rules as the pipeline: PIPESTORY_HOME, else %LOCALAPPDATA%\PipeStory.
pub fn data_home() -> PathBuf {
    if let Some(h) = std::env::var_os("PIPESTORY_HOME") {
        return PathBuf::from(h);
    }
    if let Some(l) = std::env::var_os("LOCALAPPDATA") {
        return PathBuf::from(l).join("PipeStory");
    }
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_default();
    home.join(".local").join("share").join("PipeStory")
}

/// `YYYY-MM-DD` only, so a date can never become a path outside episodes/.
pub fn valid_date(s: &str) -> bool {
    let b = s.as_bytes();
    b.len() == 10
        && b.iter().enumerate().all(|(i, c)| {
            if i == 4 || i == 7 {
                *c == b'-'
            } else {
                c.is_ascii_digit()
            }
        })
}

pub fn valid_voice(s: &str) -> bool {
    matches!(s, "roast" | "coach" | "noir")
}

/// `pipestory://episode/2026-11-27` (optionally with a trailing slash) -> date.
pub fn date_from_link(arg: &str) -> Option<String> {
    let rest = arg.strip_prefix("pipestory://episode/")?;
    let d = rest.trim_end_matches('/');
    valid_date(d).then(|| d.to_string())
}

fn read_json(p: &Path) -> Result<Value, String> {
    let text =
        std::fs::read_to_string(p).map_err(|e| format!("cannot read {}: {e}", p.display()))?;
    serde_json::from_str(&text).map_err(|e| format!("{} is not valid JSON: {e}", p.display()))
}

#[tauri::command]
fn list_episodes() -> Result<Value, String> {
    let p = data_home().join("episodes").join("index.json");
    if !p.exists() {
        return Ok(Value::Array(vec![]));
    }
    Ok(read_json(&p)?
        .get("episodes")
        .cloned()
        .unwrap_or(Value::Array(vec![])))
}

#[tauri::command]
fn get_episode(date: String) -> Result<Value, String> {
    if !valid_date(&date) {
        return Err(format!("bad date {date:?}"));
    }
    read_json(&data_home().join("episodes").join(format!("{date}.json")))
}

/// The pipeline CLI: PIPESTORY_CLI, else the sidecar next to this exe, else PATH.
fn pipeline_cli() -> PathBuf {
    if let Some(p) = std::env::var_os("PIPESTORY_CLI") {
        return PathBuf::from(p);
    }
    let name = if cfg!(windows) {
        "pipestory.exe"
    } else {
        "pipestory"
    };
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let p = dir.join(name);
            if p.exists() {
                return p;
            }
        }
    }
    PathBuf::from(name)
}

fn run_cli(args: &[&str]) -> Result<Value, String> {
    let cli = pipeline_cli();
    let mut cmd = Command::new(&cli);
    cmd.args(args);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    let out = cmd
        .output()
        .map_err(|e| format!("cannot start the pipeline ({}): {e}", cli.display()))?;
    if !out.status.success() {
        let err = String::from_utf8_lossy(&out.stderr);
        let tail: Vec<&str> = err.lines().rev().take(4).collect();
        return Err(tail.into_iter().rev().collect::<Vec<_>>().join(" / "));
    }
    serde_json::from_slice(&out.stdout)
        .map_err(|e| format!("the pipeline returned no episode JSON: {e}"))
}

#[tauri::command]
async fn regenerate_episode(date: String, voice: String) -> Result<Value, String> {
    if !valid_date(&date) || !valid_voice(&voice) {
        return Err("bad date or voice".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        run_cli(&[
            "episode",
            "--date",
            &date,
            "--voice",
            &voice,
            "--json",
            "--no-toast",
        ])
    })
    .await
    .map_err(|e| e.to_string())?
}

struct StartupDate(Option<String>);

#[tauri::command]
fn initial_date(state: tauri::State<'_, StartupDate>) -> Option<String> {
    state.0.clone()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let startup = std::env::args().skip(1).find_map(|a| date_from_link(&a));
    tauri::Builder::default()
        .plugin(tauri_plugin_deep_link::init())
        .manage(StartupDate(startup))
        .setup(|_app| {
            // Installed builds get the scheme from the installer; dev builds register it here.
            #[cfg(all(debug_assertions, windows))]
            {
                use tauri_plugin_deep_link::DeepLinkExt;
                let _ = _app.deep_link().register_all();
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            list_episodes,
            get_episode,
            regenerate_episode,
            initial_date
        ])
        .run(tauri::generate_context!())
        .expect("error while running PipeStory");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dates_and_links() {
        assert!(valid_date("2026-11-27"));
        assert!(!valid_date("2026-11-27/../x"));
        assert!(!valid_date("../../etc"));
        assert_eq!(
            date_from_link("pipestory://episode/2026-11-27/"),
            Some("2026-11-27".into())
        );
        assert_eq!(date_from_link("pipestory://episode/..%2F"), None);
        assert_eq!(date_from_link("C:\\x.md"), None);
        assert!(valid_voice("noir") && !valid_voice("--force"));
    }

    #[test]
    fn data_home_override() {
        std::env::set_var("PIPESTORY_HOME", "/tmp/ps-test-home");
        assert_eq!(data_home(), PathBuf::from("/tmp/ps-test-home"));
        std::env::remove_var("PIPESTORY_HOME");
    }
}
