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
//! * Settings, Health and the first-run wizard talk to the same CLI with JSON
//!   (`config show|save|reset`, `llm-check --json`, `health --json`, ...); the
//!   app never edits pipestory.toml itself.
//! * Starts, stops and checks the bundled collector (`pipestory-collector.exe`).
//!
//! * Phone companion (off by default): the LAN sync service in `sync/`, controlled
//!   from Settings through `companion.rs` (docs/ANDROID_COMPANION.md).
//!
//! 0.10: auto-update (`updates.rs`): signed packages from the GitHub release feed,
//! installed only between builds and with the collector stopped.
//!
//! M3: tray (`tray.rs`), collector supervision and pause (`tracking.rs`),
//! morning trigger, backup task, autostart and toast registration
//! (`morning.rs`), single instance (a second launch focuses this window and
//! hands over its `pipestory://` link or `--morning`). Closing the window hides
//! it to the tray; Quit in the tray stops the app and the collector.

use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use serde_json::{json, Value};
use tauri::{Emitter, Manager};

mod companion;
pub mod datafolder;
pub mod heavy;
pub mod i18n;
pub mod icons;
pub mod location;
pub mod morning;
pub mod notes;
pub mod nudge;
pub mod open;
pub mod quicknote;
pub mod relay_service;
pub mod storage;
pub mod sync;
pub mod tracking;
pub mod tray;
pub mod updates;

/// Same rules as the pipeline: PIPESTORY_HOME, else location.json, else %LOCALAPPDATA%\PipeStory.
pub fn data_home() -> PathBuf {
    location::data_home()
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

/// 0.17: an episode id: the day (`2026-12-02`, the day's first episode) or the day and
/// the number of a later one (`2026-12-02-p2` ... `-p9`).
pub fn valid_episode_id(s: &str) -> bool {
    match s.len() {
        10 => valid_date(s),
        13 => valid_date(&s[..10]) && matches!(s.as_bytes()[10..], [b'-', b'p', b'2'..=b'9']),
        _ => false,
    }
}

/// A built-in voice or the file name of one of the owner's storytellers (souls):
/// `[a-z0-9][a-z0-9-]{1,39}`, so it can never be a path or an option.
pub fn valid_voice(s: &str) -> bool {
    let b = s.as_bytes();
    (2..=40).contains(&b.len())
        && (b[0].is_ascii_lowercase() || b[0].is_ascii_digit())
        && b.iter()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
}

/// `pipestory://episode/2026-11-27` (optionally with a trailing slash) -> date.
pub fn date_from_link(arg: &str) -> Option<String> {
    let rest = arg.strip_prefix("pipestory://episode/")?;
    let d = rest.trim_end_matches('/');
    valid_episode_id(d).then(|| d.to_string())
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
    if !valid_episode_id(&date) {
        return Err(format!("bad date {date:?}"));
    }
    read_json(&data_home().join("episodes").join(format!("{date}.json")))
}

/// The pipeline CLI: PIPESTORY_CLI, else the sidecar next to this exe, else PATH.
/// A bundled sidecar: the env override, else next to this exe, else PATH.
fn sidecar(env: &str, stem: &str) -> PathBuf {
    if let Some(p) = std::env::var_os(env) {
        return PathBuf::from(p);
    }
    let name = if cfg!(windows) {
        format!("{stem}.exe")
    } else {
        stem.to_string()
    };
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let p = dir.join(&name);
            if p.exists() {
                return p;
            }
        }
    }
    PathBuf::from(name)
}

pub(crate) fn pipeline_cli() -> PathBuf {
    sidecar("PIPESTORY_CLI", "pipestory")
}

pub(crate) fn collector_exe() -> PathBuf {
    sidecar("PIPESTORY_COLLECTOR", "pipestory-collector")
}

/// No console window for child processes; unbuffered Python output.
pub(crate) fn hidden(cmd: &mut Command) -> &mut Command {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.env("PYTHONUNBUFFERED", "1")
        .env("PIPESTORY_LANG", i18n::lang())
}

/// Subcommands the UI may run. Everything else is refused.
pub fn allowed(args: &[String]) -> bool {
    // moving the data folder needs the services stopped first: only `storage_move` may run it
    if args.first().map(String::as_str) == Some("storage")
        && args.get(1).map(String::as_str) == Some("move")
    {
        return false;
    }
    matches!(
        args.first().map(String::as_str),
        Some(
            "config"
                | "llm-check"
                | "llm-models"
                | "health"
                | "cloud-preview"
                | "cloud-approve"
                | "secret"
                | "episodes"
                | "episode"
                | "new-episode"
                | "run"
                | "notes"
                | "todos"
                | "bets"
                | "ratings"
                | "voice"
                | "photos"
                | "screenshots"
                | "lookback"
                | "star"
                | "export"
                | "soul"
                | "style"
                | "languages"
                | "mode"
                | "portfolio"
                | "learner"
                | "pick"
                | "stats"
                | "search"
                | "storage"
                | "heavy"
                | "build-status"
        )
    )
}

/// Subcommands that write DuckDB: one at a time (see morning::BUILD_LOCK).
pub fn builds(args: &[String]) -> bool {
    // `mode peek` only reads the cached page: it never waits for a build
    if args.first().map(String::as_str) == Some("mode")
        && args.get(1).map(String::as_str) == Some("peek")
    {
        return false;
    }
    // M7: opening a mode page may build it, a portfolio decision syncs the gold table
    matches!(
        args.first().map(String::as_str),
        Some("run" | "episode" | "new-episode" | "mode" | "portfolio")
    )
}

/// A day is about to be written: fetch the calendar first (nothing when it is off).
fn before_build(args: &[String]) {
    if matches!(
        args.first().map(String::as_str),
        Some("run" | "new-episode")
    ) {
        relay_service::sync_calendar();
    }
}

/// The JSON answer is the last stdout line that starts with `{`.
pub fn last_json(stdout: &str) -> Value {
    stdout
        .lines()
        .rev()
        .find(|l| l.trim_start().starts_with('{'))
        .and_then(|l| serde_json::from_str::<Value>(l).ok())
        .unwrap_or(Value::Null)
}

pub(crate) fn cli_capture(args: &[String], stdin: Option<&str>) -> Result<Value, String> {
    cli_capture_within(args, stdin, None)
}

/// Like `cli_capture`; with `timeout`, a pipeline that has not answered by then is
/// killed and the answer says `timed_out` (0.15.1: the Stats page never waits forever).
pub(crate) fn cli_capture_within(
    args: &[String],
    stdin: Option<&str>,
    timeout: Option<std::time::Duration>,
) -> Result<Value, String> {
    let exe = pipeline_cli();
    let mut cmd = Command::new(&exe);
    hidden(&mut cmd).args(args);
    capture(&mut cmd, stdin, timeout)
        .map_err(|e| format!("cannot start the pipeline ({}): {e}", exe.display()))
}

/// Runs `cmd` with piped stdio and collects its answer (see `cli_capture_within`).
fn capture(
    cmd: &mut Command,
    stdin: Option<&str>,
    timeout: Option<std::time::Duration>,
) -> Result<Value, String> {
    let mut child = cmd
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| e.to_string())?;
    if let Some(mut si) = child.stdin.take() {
        let _ = si.write_all(stdin.unwrap_or("").as_bytes());
    }
    let drain = |r: Option<Box<dyn Read + Send>>| {
        std::thread::spawn(move || {
            let mut s = Vec::new();
            if let Some(mut r) = r {
                let _ = r.read_to_end(&mut s);
            }
            String::from_utf8_lossy(&s).to_string()
        })
    };
    let out_t = drain(
        child
            .stdout
            .take()
            .map(|x| Box::new(x) as Box<dyn Read + Send>),
    );
    let err_t = drain(
        child
            .stderr
            .take()
            .map(|x| Box::new(x) as Box<dyn Read + Send>),
    );
    let deadline = timeout.map(|t| std::time::Instant::now() + t);
    let mut timed_out = false;
    let status = loop {
        if let Some(st) = child.try_wait().map_err(|e| e.to_string())? {
            break Some(st);
        }
        if deadline.is_some_and(|d| std::time::Instant::now() >= d) {
            let _ = child.kill();
            let _ = child.wait();
            timed_out = true;
            break None;
        }
        std::thread::sleep(std::time::Duration::from_millis(20));
    };
    // after a kill the pipes close with the process (no grandchildren: one-folder build)
    let stdout = out_t.join().unwrap_or_default();
    let stderr = err_t.join().unwrap_or_default();
    Ok(json!({
        "code": status.and_then(|s| s.code()).unwrap_or(-1),
        "json": if timed_out { Value::Null } else { last_json(&stdout) },
        "stdout": stdout,
        "stderr": stderr,
        "timed_out": timed_out,
    }))
}

/// Run the pipeline CLI (allowlisted subcommands) with optional stdin; with
/// `timeout_ms` it is killed when it takes longer.
#[tauri::command]
async fn cli(
    args: Vec<String>,
    stdin: Option<String>,
    timeout_ms: Option<u64>,
) -> Result<Value, String> {
    if !allowed(&args) {
        return Err("not allowed".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        before_build(&args);
        let _g = builds(&args).then(|| {
            morning::BUILD_LOCK
                .lock()
                .unwrap_or_else(|e| e.into_inner())
        });
        cli_capture_within(
            &args,
            stdin.as_deref(),
            timeout_ms.map(std::time::Duration::from_millis),
        )
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Long jobs (building a day): stdout lines go to the UI as `pipeline-output` events.
#[tauri::command]
async fn cli_stream(
    app: tauri::AppHandle,
    job: String,
    args: Vec<String>,
) -> Result<Value, String> {
    if !allowed(&args) {
        return Err("not allowed".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        before_build(&args);
        let _g = builds(&args).then(|| {
            morning::BUILD_LOCK
                .lock()
                .unwrap_or_else(|e| e.into_inner())
        });
        let exe = pipeline_cli();
        let mut cmd = Command::new(&exe);
        hidden(&mut cmd)
            .args(&args)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        let mut child = cmd
            .spawn()
            .map_err(|e| format!("cannot start the pipeline ({}): {e}", exe.display()))?;
        let mut err = child.stderr.take().ok_or("no stderr")?;
        let err_thread = std::thread::spawn(move || {
            let mut s = Vec::new();
            let _ = err.read_to_end(&mut s);
            String::from_utf8_lossy(&s).to_string()
        });
        if let Some(out) = child.stdout.take() {
            for line in BufReader::new(out).lines().map_while(Result::ok) {
                let _ = app.emit("pipeline-output", json!({ "job": job, "line": line }));
            }
        }
        let status = child.wait().map_err(|e| e.to_string())?;
        let stderr = err_thread.join().unwrap_or_default();
        Ok(json!({ "code": status.code().unwrap_or(-1), "stderr": stderr }))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// `status`, `start` or `stop` the collector. Start/Stop also record what the
/// owner wants, so the supervisor keeps it running (or not).
#[tauri::command]
async fn collector(action: String) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let exe = collector_exe();
        let home = data_home();
        match action.as_str() {
            "status" => {}
            "start" => {
                tracking::set_wanted(&home, true);
                tracking::start_collector(&exe)?;
            }
            "stop" => {
                tracking::set_wanted(&home, false);
                tracking::stop_collector(&exe);
            }
            _ => return Err("unknown action".into()),
        }
        Ok(tracking::status_json(&exe))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Pause tracking for `minutes` (None or 0 = until resumed); `scope` "both" (default),
/// "pc" or "phone" (0.16).
#[tauri::command]
fn pause_tracking(
    app: tauri::AppHandle,
    minutes: Option<i64>,
    scope: Option<String>,
) -> Result<Value, String> {
    let scope = tracking::Scope::parse(scope.as_deref()).ok_or("unknown pause scope")?;
    tracking::pause(&data_home(), minutes, scope)?;
    tray::force_refresh(&app);
    Ok(tracking::status_json(&collector_exe()))
}

#[tauri::command]
fn resume_tracking(app: tauri::AppHandle, scope: Option<String>) -> Value {
    tracking::resume(
        &data_home(),
        tracking::Scope::parse(scope.as_deref()).unwrap_or(tracking::Scope::Both),
    );
    tray::force_refresh(&app);
    tracking::status_json(&collector_exe())
}

/// Autostart, backup task and toast registration from `[app]` in pipestory.toml.
#[tauri::command]
async fn apply_app_settings(app: tauri::AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || morning::apply_settings(&app))
        .await
        .map_err(|e| e.to_string())
}

/// Ask for a morning check now (Health's "Check the morning build").
#[tauri::command]
async fn morning_check(app: tauri::AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || morning::check_once(Some(&app)))
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn app_info(app: tauri::AppHandle) -> Value {
    json!({
        // tauri.conf.json's version (tools/bump_version.py keeps Cargo.toml equal)
        "version": app.package_info().version.to_string(),
        "background": std::env::args().any(|a| a == "--background"),
        "task": morning::TASK_NAME,
    })
}

/// The webview resolved the app language ("auto" -> Windows): tray, toasts and the
/// pipeline's messages follow it.
#[tauri::command]
fn set_language(app: tauri::AppHandle, lang: String) -> String {
    let before = i18n::lang();
    let now = i18n::set(&lang);
    if now != before {
        tray::relabel(&app);
        tracking::app_log(&data_home(), &format!("app language: {now}"));
    }
    now
}

/// `{missing, path, default_path}`: `missing` when location.json points to a folder that is not
/// there. The app then shows its "data folder not found" screen instead of the first-run wizard.
#[tauri::command]
fn data_folder_state() -> Value {
    let gone = datafolder::missing_pointer();
    json!({
        "missing": gone.is_some(),
        "path": gone.map(|p| p.display().to_string()).unwrap_or_default(),
        "default_path": location::default_home().display().to_string(),
    })
}

/// The owner picked an existing folder (the drive's data, or a new one) as the data folder.
#[tauri::command]
fn data_folder_use(path: String) -> Result<(), String> {
    datafolder::write_pointer(Some(std::path::Path::new(path.trim())))
}

/// The owner confirmed: go back to the built-in folder (a fresh start there).
#[tauri::command]
fn data_folder_use_default() -> Result<(), String> {
    datafolder::write_pointer(None)
}

#[tauri::command]
fn data_folder() -> String {
    data_home().display().to_string()
}

/// Show an exported file in Explorer (only files inside the data folder's exports/).
#[tauri::command]
fn reveal_export(path: String) -> Result<(), String> {
    let p = PathBuf::from(&path);
    let exports = data_home().join("exports");
    if !p.starts_with(&exports)
        || p.components()
            .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err("not an export".into());
    }
    if cfg!(windows) {
        Command::new("explorer")
            .arg(format!("/select,{}", p.display()))
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    } else {
        Command::new("xdg-open")
            .arg(&exports)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
}

#[tauri::command]
fn open_data_folder() -> Result<(), String> {
    let p = data_home();
    std::fs::create_dir_all(&p).map_err(|e| e.to_string())?;
    let opener = if cfg!(windows) {
        "explorer"
    } else {
        "xdg-open"
    };
    Command::new(opener)
        .arg(&p)
        .spawn()
        .map(|_| ())
        .map_err(|e| format!("cannot open {}: {e}", p.display()))
}

fn run_cli(args: &[&str]) -> Result<Value, String> {
    let exe = pipeline_cli();
    let mut cmd = Command::new(&exe);
    hidden(&mut cmd).args(args);
    let out = cmd
        .output()
        .map_err(|e| format!("cannot start the pipeline ({}): {e}", exe.display()))?;
    if !out.status.success() {
        let err = String::from_utf8_lossy(&out.stderr);
        let tail: Vec<&str> = err.lines().rev().take(4).collect();
        return Err(tail.into_iter().rev().collect::<Vec<_>>().join(" / "));
    }
    serde_json::from_slice(&out.stdout)
        .map_err(|e| format!("the pipeline returned no episode JSON: {e}"))
}

#[tauri::command]
async fn regenerate_episode(
    date: String,
    voice: String,
    depth: Option<String>,
) -> Result<Value, String> {
    if !valid_episode_id(&date) || !valid_voice(&voice) {
        return Err("bad date or voice".into());
    }
    // 0.18 "Go deeper": the longer cut; anything else is the standard episode
    let depth = if depth.as_deref() == Some("deep") {
        "deep"
    } else {
        "standard"
    };
    // `date` is an episode id: the day, plus `-pN` for the day's later episodes
    let (day, part) = match date.get(10..) {
        Some(rest) if !rest.is_empty() => (date[..10].to_string(), Some(rest[2..].to_string())),
        _ => (date.clone(), None),
    };
    tauri::async_runtime::spawn_blocking(move || {
        let _g = morning::BUILD_LOCK
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        let mut args = vec![
            "episode",
            "--date",
            &day,
            "--voice",
            &voice,
            "--depth",
            depth,
            "--json",
            "--no-toast",
        ];
        if let Some(p) = part.as_deref() {
            args.extend(["--part", p]);
        }
        run_cli(&args)
    })
    .await
    .map_err(|e| e.to_string())?
}

// ------------------------------------------------------------------ updates --

/// 0.14 real icons for app and site lists (src/icons.rs), off the UI thread; an
/// empty answer is never an error (the lists keep their letter tiles).
#[tauri::command]
async fn app_icons(apps: Vec<String>, names: Option<Vec<String>>, sites: Vec<String>) -> Value {
    let names = names.unwrap_or_default();
    tauri::async_runtime::spawn_blocking(move || {
        icons::lookup(
            &data_home(),
            &icons::chrome_user_data(),
            &apps,
            &names,
            &sites,
        )
    })
    .await
    .unwrap_or_else(|_| serde_json::json!({ "apps": {}, "names": {}, "sites": {} }))
}

#[tauri::command]
fn update_status(app: tauri::AppHandle) -> Value {
    updates::status(&app)
}

#[tauri::command]
fn update_set(
    app: tauri::AppHandle,
    auto: Option<bool>,
    channel: Option<String>,
) -> Result<Value, String> {
    updates::set(&app, auto, channel)
}

#[tauri::command]
async fn update_check(app: tauri::AppHandle) -> Result<Value, String> {
    updates::check(&app, true).await
}

#[tauri::command]
async fn update_install(app: tauri::AppHandle, page: Option<String>) -> Result<Value, String> {
    updates::install(app, page).await
}

#[tauri::command]
fn update_later(app: tauri::AppHandle, version: String) -> Value {
    updates::later(&app, version)
}

/// The page to reopen after an update restarted the app (once).
#[tauri::command]
fn update_resume() -> Option<String> {
    updates::take_resume()
}

struct StartupDate(Option<String>);

#[tauri::command]
fn initial_date(state: tauri::State<'_, StartupDate>) -> Option<String> {
    state.0.clone()
}

/// wry always hands WebView2 its own AdditionalBrowserArguments, and then WebView2
/// ignores the WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS environment variable, which is
/// how WebDriver (msedgedriver, tauri-driver; the UI end-to-end test) opens the
/// debugging port. When the variable is set: wry's default arguments plus it.
/// Unset: None, and wry keeps its defaults.
pub fn browser_args(env: Option<String>) -> Option<String> {
    let extra = env?.trim().to_string();
    if extra.is_empty() {
        return None;
    }
    Some(format!(
        "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection --autoplay-policy=no-user-gesture-required {extra}"
    ))
}

/// What a (second) launch asks for, from its command line.
#[derive(Debug, PartialEq, Eq)]
pub enum Launch {
    /// `pipestory://episode/D` (a toast click)
    Episode(String),
    /// `pipestory://health` (the toast after a failed morning build)
    Health,
    /// `pipestory://update` (the "update ready" toast)
    Update,
    /// `--morning` (the backup task)
    Morning,
    /// `--background` (autostart at logon): no window
    Background,
    /// plain start: show the window
    Show,
}

pub fn launch_kind<S: AsRef<str>>(args: &[S]) -> Launch {
    let a: Vec<&str> = args.iter().skip(1).map(|s| s.as_ref()).collect();
    if let Some(d) = a.iter().find_map(|x| date_from_link(x)) {
        return Launch::Episode(d);
    }
    if a.iter()
        .any(|x| x.trim_end_matches('/') == "pipestory://health")
    {
        return Launch::Health;
    }
    if a.iter()
        .any(|x| x.trim_end_matches('/') == "pipestory://update")
    {
        return Launch::Update;
    }
    if a.contains(&"--morning") {
        return Launch::Morning;
    }
    if a.contains(&"--background") {
        return Launch::Background;
    }
    Launch::Show
}

/// A second launch: hand its request to this (running) instance.
fn on_second_launch(app: &tauri::AppHandle, argv: Vec<String>) {
    match launch_kind(&argv) {
        Launch::Episode(d) => tray::navigate(app, &format!("episode:{d}")),
        Launch::Health => tray::navigate(app, "health"),
        Launch::Update => tray::navigate(app, "update"),
        Launch::Morning => morning::request_check(),
        Launch::Background => {}
        Launch::Show => tray::show_main(app),
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let argv: Vec<String> = std::env::args().collect();
    let kind = launch_kind(&argv);
    let startup = match &kind {
        Launch::Episode(d) => Some(d.clone()),
        Launch::Health => Some("health".to_string()),
        Launch::Update => Some("update".to_string()),
        _ => None,
    };
    let headless = kind == Launch::Morning;
    let background = kind == Launch::Background;
    // tray, toasts and CLI messages start in the saved language; the webview confirms it
    i18n::set(&i18n::from_settings(&data_home()));
    tauri::Builder::default()
        // must be the first plugin: a second launch exits here and hands over its arguments
        .plugin(tauri_plugin_single_instance::init(|app, argv, _cwd| {
            on_second_launch(app, argv)
        }))
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(StartupDate(startup))
        .manage(companion::Companion::default())
        .manage(relay_service::Relay::default())
        .setup(move |app| {
            // Installed builds get the scheme from the installer; dev builds register it here.
            #[cfg(all(debug_assertions, windows))]
            {
                use tauri_plugin_deep_link::DeepLinkExt;
                let _ = app.deep_link().register_all();
            }
            if headless {
                // backup task while the app is not running: build D-1, then exit
                let h = app.handle().clone();
                std::thread::spawn(move || {
                    let ans = morning::check_once(None);
                    tracking::app_log(
                        &data_home(),
                        &format!("backup task (--morning) without the app: {ans}"),
                    );
                    h.exit(0);
                });
                return Ok(());
            }
            // The main window ("create": false in tauri.conf.json) is built here so the
            // WebView2 browser arguments can include WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS.
            let cfg = app
                .config()
                .app
                .windows
                .iter()
                .find(|w| w.label == "main")
                .cloned()
                .ok_or("tauri.conf.json has no main window")?;
            let mut win = tauri::WebviewWindowBuilder::from_config(app.handle(), &cfg)?;
            if let Some(args) =
                browser_args(std::env::var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS").ok())
            {
                win = win.additional_browser_args(&args);
            }
            if background {
                win = win.visible(false);
            }
            win.build()?;
            // Phone companion: back on if the user left it on (docs/ANDROID_COMPANION.md)
            app.state::<companion::Companion>().autostart();
            // Sync & backup through the relay (docs/RELAY.md): idles while it is off
            app.state::<relay_service::Relay>().start(app.handle().clone());
            tray::build(app.handle())?;
            // An owner who had the collector running before this version keeps it running.
            let home = data_home();
            if tracking::wanted(&home).is_none() && home.join("pipestory.toml").exists() {
                tracking::set_wanted(&home, tracking::collector_running(&collector_exe()));
            }
            if tracking::wanted(&home) == Some(true) {
                std::thread::spawn(|| {
                    let _ = tracking::start_collector(&collector_exe());
                });
            }
            tracking::supervise();
            let h = app.handle().clone();
            std::thread::spawn(move || {
                morning::apply_settings(&h);
            });
            morning::schedule(app.handle().clone());
            nudge::schedule(app.handle().clone());
            heavy::schedule(app.handle().clone());
            updates::schedule(app.handle().clone());
            tracking::app_log(
                &home,
                &format!("app {} started ({kind:?})", env!("CARGO_PKG_VERSION")),
            );
            Ok(())
        })
        .on_window_event(|w, e| {
            // closing the window keeps PipeStory in the tray (Quit is in the tray menu)
            if let tauri::WindowEvent::CloseRequested { api, .. } = e {
                if w.label() == "main" {
                    api.prevent_close();
                    let _ = w.hide();
                    let _ = w.app_handle().emit("hidden-to-tray", ());
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            list_episodes,
            get_episode,
            regenerate_episode,
            initial_date,
            app_icons,
            cli,
            cli_stream,
            collector,
            pause_tracking,
            resume_tracking,
            apply_app_settings,
            morning_check,
            app_info,
            notes::write_note_audio,
            notes::read_note_audio,
            notes::read_shot,
            notes::read_reel,
            notes::read_photo,
            quicknote::close_quicknote,
            data_folder,
            data_folder_state,
            data_folder_use,
            data_folder_use_default,
            storage::storage_move,
            storage::pick_folder,
            reveal_export,
            open::open_target,
            open_data_folder,
            set_language,
            companion::companion_status,
            companion::companion_enable,
            companion::companion_pair,
            companion::companion_unpair,
            companion::companion_check,
            companion::companion_fix_firewall,
            companion::companion_open_network_settings,
            relay_service::relay_status,
            relay_service::relay_set,
            relay_service::relay_sync_now,
            relay_service::relay_backup_now,
            relay_service::google_connect,
            relay_service::google_disconnect,
            relay_service::google_set_client,
            relay_service::relay_phrase_new,
            relay_service::relay_phrase_confirm,
            relay_service::relay_phrase_cancel,
            relay_service::relay_phrase_prompted,
            relay_service::restore_peek,
            relay_service::restore_unlock,
            relay_service::restore_start,
            relay_service::restore_cancel,
            relay_service::restore_restart,
            relay_service::restore_resume,
            relay_service::restore_rollback,
            relay_service::relay_take_over,
            relay_service::calendar_status,
            relay_service::calendar_sync,
            relay_service::calendar_connect,
            relay_service::calendar_disconnect,
            update_status,
            update_set,
            update_check,
            update_install,
            update_later,
            update_resume
        ])
        .run(tauri::generate_context!())
        .expect("error while running PipeStory");
}

#[cfg(test)]
mod tests {
    use super::*;

    /// 0.15.1: a pipeline that never answers is killed at the deadline, and what it wrote
    /// so far is kept (for "copy details").
    #[test]
    fn capture_timeout_kills_a_stuck_process() {
        let mut cmd = if cfg!(windows) {
            let mut c = Command::new("powershell");
            c.args([
                "-NoProfile",
                "-Command",
                "Write-Output started; Start-Sleep -Seconds 60",
            ]);
            c
        } else {
            let mut c = Command::new("sh");
            c.args(["-c", "echo started; exec sleep 30"]);
            c
        };
        // PowerShell can take several seconds to start on a CI runner: give it time to print
        // "started" before the deadline on Windows
        let deadline = if cfg!(windows) { 12000 } else { 3000 };
        let t0 = std::time::Instant::now();
        let r = capture(
            &mut cmd,
            None,
            Some(std::time::Duration::from_millis(deadline)),
        )
        .unwrap();
        assert!(
            t0.elapsed() < std::time::Duration::from_secs(40),
            "{:?}",
            t0.elapsed()
        );
        assert_eq!(r["timed_out"], true);
        assert!(r["json"].is_null());
        assert!(r["stdout"].as_str().unwrap().contains("started"), "{r}");
    }

    #[test]
    fn capture_without_timeout_reads_the_answer() {
        let mut cmd = if cfg!(windows) {
            // Rust escapes `"` as `\"` in args, and cmd.exe echoes the backslashes: pass the
            // command line as it is.
            use std::os::windows::process::CommandExt;
            let mut c = Command::new("cmd");
            c.raw_arg("/C echo {\"ok\":true}");
            c
        } else {
            let mut c = Command::new("sh");
            c.args(["-c", "echo '{\"ok\":true}'"]);
            c
        };
        let r = capture(&mut cmd, None, Some(std::time::Duration::from_secs(20))).unwrap();
        assert_eq!(r["timed_out"], false);
        assert_eq!(r["json"]["ok"], true, "{r}");
    }

    #[test]
    fn webview2_browser_args() {
        assert_eq!(browser_args(None), None);
        assert_eq!(browser_args(Some("  ".into())), None);
        let a = browser_args(Some("--remote-debugging-port=9223".into())).unwrap();
        assert!(a.starts_with("--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection "));
        assert!(a.ends_with(" --remote-debugging-port=9223"));
    }

    #[test]
    fn dates_and_links() {
        assert!(valid_date("2026-11-27"));
        assert!(!valid_date("2026-11-27/../x"));
        assert!(!valid_date("../../etc"));
        assert!(valid_episode_id("2026-11-27") && valid_episode_id("2026-11-27-p2"));
        assert!(!valid_episode_id("2026-11-27-p1") && !valid_episode_id("2026-11-27-p10"));
        assert!(!valid_episode_id("2026-11-27/../x") && !valid_episode_id("2026-11-27-px"));
        assert_eq!(
            date_from_link("pipestory://episode/2026-11-27-p3/"),
            Some("2026-11-27-p3".into())
        );
        assert_eq!(
            date_from_link("pipestory://episode/2026-11-27/"),
            Some("2026-11-27".into())
        );
        assert_eq!(date_from_link("pipestory://episode/..%2F"), None);
        assert_eq!(date_from_link("C:\\x.md"), None);
        assert!(valid_voice("noir") && !valid_voice("--force"));
        assert!(valid_voice("mbak-senja") && valid_voice("roast-copy"));
        assert!(
            !valid_voice("../x") && !valid_voice("A") && !valid_voice("a b") && !valid_voice("")
        );
    }

    #[test]
    fn only_known_subcommands() {
        let a = |v: &[&str]| v.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        assert!(allowed(&a(&["config", "show"])) && allowed(&a(&["run", "--date", "today"])));
        assert!(!allowed(&a(&["ops"])) && !allowed(&a(&["--version"])) && !allowed(&[]));
        // M7 modes: pages and portfolio decisions write DuckDB (one at a time), review answers do not
        assert!(
            allowed(&a(&["mode", "show"]))
                && allowed(&a(&["portfolio", "decide"]))
                && allowed(&a(&["learner", "answer"]))
                && allowed(&a(&["pick", "sources"]))
                && allowed(&a(&["stats", "show"]))
                && allowed(&a(&["search", "reddit"]))
                && !builds(&a(&["search", "reddit"]))
                && !builds(&a(&["stats", "show"]))
        );
        assert!(
            builds(&a(&["mode", "show"]))
                && builds(&a(&["portfolio", "decide"]))
                && !builds(&a(&["learner", "answer"]))
                && !builds(&a(&["mode", "peek"]))
        );
    }

    #[test]
    fn launch_kinds() {
        assert_eq!(launch_kind(&["app"]), Launch::Show);
        assert_eq!(launch_kind(&["app", "--background"]), Launch::Background);
        assert_eq!(launch_kind(&["app", "--morning"]), Launch::Morning);
        assert_eq!(
            launch_kind(&["app", "pipestory://episode/2026-11-27/"]),
            Launch::Episode("2026-11-27".into())
        );
        assert_eq!(launch_kind(&["app", "pipestory://health/"]), Launch::Health);
        assert_eq!(launch_kind(&["app", "pipestory://update"]), Launch::Update);
        // the program path itself is never read as a request
        assert_eq!(launch_kind(&["--morning"]), Launch::Show);
        assert!(builds(&["run".to_string()]) && !builds(&["health".to_string()]));
    }

    #[test]
    fn last_json_line() {
        assert_eq!(last_json("note: x\n{\"ok\": true}\n")["ok"], json!(true));
        assert_eq!(last_json("no json"), Value::Null);
    }

    #[test]
    fn data_home_rules() {
        // it changes process environment variables
        let _g = datafolder::ENV_LOCK
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        let base = std::env::temp_dir().join(format!("ps-loc-{}", std::process::id()));
        let default = base.join("PipeStory");
        std::fs::create_dir_all(&default).unwrap();
        std::env::remove_var("PIPESTORY_HOME");
        std::env::set_var("LOCALAPPDATA", &base);
        assert_eq!(data_home(), default);
        std::fs::write(
            default.join("location.json"),
            r#"{"home": "/data/elsewhere"}"#,
        )
        .unwrap();
        assert_eq!(data_home(), PathBuf::from("/data/elsewhere"));
        std::env::set_var("PIPESTORY_HOME", "/tmp/wins");
        assert_eq!(data_home(), PathBuf::from("/tmp/wins"));
        std::env::set_var("PIPESTORY_HOME", "/tmp/ps-test-home");
        assert_eq!(data_home(), PathBuf::from("/tmp/ps-test-home"));
        std::env::remove_var("PIPESTORY_HOME");
        let _ = std::fs::remove_dir_all(&base);
    }
}
