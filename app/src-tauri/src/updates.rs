//! Auto-update (0.10, docs/RELEASING.md): Tauri's updater plugin with signed packages.
//!
//! * Feed: one `latest.json` per channel, attached to a GitHub release that only holds
//!   the feed (`updates-preview`, `updates-stable`). The check is one GET of that file;
//!   nothing about the user is sent (no version, id or settings in the URL).
//! * The package is the NSIS installer, signed with the updater key (minisign, not
//!   Windows code signing). The public key is compiled in (tauri.conf.json); a package
//!   whose signature does not match, or that was signed for another version, is refused.
//!   Only newer versions are offered (never a downgrade).
//! * Settings live in `updates.json` in the data folder (not pipestory.toml, which the
//!   pipeline owns): `auto` (default on), `channel` (default "preview"), last check,
//!   what is available, "Later". With `auto` off there is no network at all, except
//!   when the owner presses "Check now".
//! * Install & restart: waits for an episode build to finish (BUILD_LOCK), stops the
//!   collector cleanly (it flushes its spool), remembers the page, runs the installer
//!   in passive mode (`/P /UPDATE /R`) and exits. The installer updates in place: the
//!   data folder, the autostart value, the morning task and the toast registration are
//!   not touched (hooks.nsh skips them in update mode) and the firewall rule is
//!   written again. The new version starts the collector again if it was on.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use chrono::{DateTime, Utc};
use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};
use tauri_plugin_updater::UpdaterExt;

use crate::tracking::{self, app_log};
use crate::{collector_exe, data_home, i18n};

pub const FEED: &str =
    "https://github.com/kubade123/pipe-story/releases/download/updates-{channel}/latest.json";
pub const CHANNELS: &[&str] = &["preview", "stable"];
/// The owner tests previews; "stable" gets only releases published as stable.
pub const DEFAULT_CHANNEL: &str = "preview";
/// Automatic checks: the first a little after start, then once a day.
const FIRST_CHECK: Duration = Duration::from_secs(60);
const TICK: Duration = Duration::from_secs(30 * 60);
const EVERY_HOURS: i64 = 24;
/// "Later" hides the banner for this long (the version stays in Settings).
const LATER_HOURS: i64 = 24;

static INSTALLING: AtomicBool = AtomicBool::new(false);
static FILE_LOCK: Mutex<()> = Mutex::new(());

pub fn prefs_path(home: &Path) -> PathBuf {
    home.join("updates.json")
}

pub fn read(home: &Path) -> Value {
    std::fs::read_to_string(prefs_path(home))
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .filter(Value::is_object)
        .unwrap_or_else(|| json!({}))
}

/// Merge keys into updates.json (write to a temp file, then rename).
pub fn write_keys(home: &Path, kv: &[(&str, Value)]) -> Value {
    let _g = FILE_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let mut v = read(home);
    for (k, x) in kv {
        v[*k] = x.clone();
    }
    if !crate::datafolder::ensure_dir(home) {
        return v;
    }
    let tmp = prefs_path(home).with_extension("json.tmp");
    if std::fs::write(&tmp, serde_json::to_vec_pretty(&v).unwrap_or_default()).is_ok() {
        let _ = std::fs::rename(&tmp, prefs_path(home));
    }
    v
}

pub fn auto_on(v: &Value) -> bool {
    v.get("auto").and_then(Value::as_bool).unwrap_or(true)
}

pub fn channel(v: &Value) -> &'static str {
    let c = v.get("channel").and_then(Value::as_str).unwrap_or("");
    CHANNELS
        .iter()
        .find(|x| **x == c)
        .copied()
        .unwrap_or(DEFAULT_CHANNEL)
}

/// The feed for a channel. `PIPESTORY_UPDATE_FEED` replaces it (tests, a mirror);
/// it may contain `{channel}`. The package signature is checked either way.
pub fn feed_url(channel: &str, env: Option<String>) -> String {
    let base = env
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| FEED.to_string());
    base.trim().replace("{channel}", channel)
}

/// Plain `MAJOR.MINOR.PATCH` compare (pre-release suffixes sort before the release).
/// Only a strictly newer version is an update: never a downgrade.
pub fn is_newer(remote: &str, current: &str) -> bool {
    match (
        semver::Version::parse(remote.trim().trim_start_matches('v')),
        semver::Version::parse(current.trim().trim_start_matches('v')),
    ) {
        (Ok(r), Ok(c)) => r > c,
        _ => false,
    }
}

/// An automatic check is due: never checked, or the last one is a day old.
pub fn due(last: Option<&str>, now: DateTime<Utc>) -> bool {
    match last.and_then(|s| DateTime::parse_from_rfc3339(s).ok()) {
        Some(t) => {
            now.signed_duration_since(t.with_timezone(&Utc)).num_hours() >= EVERY_HOURS || t > now
        }
        None => true,
    }
}

/// "Later" for this version still holds.
pub fn snoozed(v: &Value, version: &str, now: DateTime<Utc>) -> bool {
    let Some(l) = v.get("later") else {
        return false;
    };
    if l.get("version").and_then(Value::as_str) != Some(version) {
        return false;
    }
    l.get("until")
        .and_then(Value::as_str)
        .and_then(|s| DateTime::parse_from_rfc3339(s).ok())
        .is_some_and(|t| t.with_timezone(&Utc) > now)
}

/// What the UI shows about an update, from the feed JSON (`notes` in English,
/// optional `notes_id` in Indonesian, any `notes_<code>`).
pub fn info(raw: &Value, version: &str, current: &str, date: Option<String>) -> Value {
    let mut notes = json!({});
    if let Some(o) = raw.as_object() {
        for (k, x) in o {
            if let (Some(code), Some(s)) = (k.strip_prefix("notes_"), x.as_str()) {
                notes[code] = json!(s);
            }
        }
    }
    if let Some(s) = raw.get("notes").and_then(Value::as_str) {
        notes["en"] = json!(s);
    }
    json!({
        "version": version,
        "current": current,
        "date": date,
        "notes": notes,
        "url": raw.get("release_url").and_then(Value::as_str),
    })
}

/// A message key for the UI (`ui.updates.err.<key>`).
pub fn error_key(e: &tauri_plugin_updater::Error) -> &'static str {
    use tauri_plugin_updater::Error as E;
    match e {
        E::Minisign(_) | E::Base64(_) | E::SignatureUtf8(_) | E::SignedVersionMismatch { .. } => {
            "signature"
        }
        E::Reqwest(_) | E::Network(_) | E::Io(_) => "network",
        E::ReleaseNotFound
        | E::Serialization(_)
        | E::Semver(_)
        | E::TargetNotFound(_)
        | E::TargetsNotFound(_) => "feed",
        _ => "other",
    }
}

fn now_iso() -> String {
    Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Secs, true)
}

fn current_version(app: &AppHandle) -> String {
    app.package_info().version.to_string()
}

/// Settings and state for the UI.
pub fn status(app: &AppHandle) -> Value {
    let home = data_home();
    let v = read(&home);
    let ch = channel(&v);
    json!({
        "auto": auto_on(&v),
        "channel": ch,
        "channels": CHANNELS,
        "current": current_version(app),
        "last_check_utc": v.get("last_check_utc"),
        "last_error": v.get("last_error"),
        "available": v.get("available").filter(|a| a.get("version").and_then(Value::as_str).is_some_and(|x| is_newer(x, &current_version(app)))),
        "snoozed": v.get("available").and_then(|a| a.get("version")).and_then(Value::as_str).is_some_and(|x| snoozed(&v, x, Utc::now())),
        "feed": feed_url(ch, std::env::var("PIPESTORY_UPDATE_FEED").ok()),
        "installing": INSTALLING.load(Ordering::SeqCst),
    })
}

fn updater(
    app: &AppHandle,
    channel: &str,
) -> Result<tauri_plugin_updater::Updater, tauri_plugin_updater::Error> {
    let url = feed_url(channel, std::env::var("PIPESTORY_UPDATE_FEED").ok());
    app.updater_builder()
        .endpoints(vec![url.parse()?])?
        .timeout(Duration::from_secs(60))
        // never a downgrade, never the same version again
        .version_comparator(|current, release| release.version > current)
        .build()
}

/// One check. `manual`: the owner pressed "Check now" (allowed with automatic checks
/// off); otherwise nothing is fetched when they are off.
pub async fn check(app: &AppHandle, manual: bool) -> Result<Value, String> {
    let home = data_home();
    let v = read(&home);
    if !manual && !auto_on(&v) {
        return Ok(status(app));
    }
    let ch = channel(&v);
    let res = match updater(app, ch) {
        Ok(u) => u.check().await,
        Err(e) => Err(e),
    };
    let current = current_version(app);
    match res {
        Ok(Some(u)) => {
            let inf = info(
                &u.raw_json,
                &u.version,
                &current,
                u.date.map(|d| d.to_string()),
            );
            let fresh = v.get("notified").and_then(Value::as_str) != Some(u.version.as_str());
            write_keys(
                &home,
                &[
                    ("last_check_utc", json!(now_iso())),
                    ("last_error", Value::Null),
                    ("available", inf.clone()),
                    ("notified", json!(u.version)),
                ],
            );
            app_log(
                &home,
                &format!(
                    "update: {} is available ({ch}; this is {current})",
                    u.version
                ),
            );
            let _ = app.emit("update-available", &inf);
            if fresh && !manual {
                toast(&u.version);
            }
        }
        Ok(None) => {
            write_keys(
                &home,
                &[
                    ("last_check_utc", json!(now_iso())),
                    ("last_error", Value::Null),
                    ("available", Value::Null),
                ],
            );
            app_log(&home, &format!("update: {current} is the newest ({ch})"));
        }
        Err(e) => {
            let key = error_key(&e);
            write_keys(
                &home,
                &[
                    ("last_check_utc", json!(now_iso())),
                    ("last_error", json!({"key": key, "detail": e.to_string()})),
                ],
            );
            app_log(&home, &format!("update check failed ({key}): {e}"));
        }
    }
    Ok(status(app))
}

/// Automatic checks: a minute after start, then whenever the last one is a day old.
pub fn schedule(app: AppHandle) {
    std::thread::spawn(move || {
        std::thread::sleep(FIRST_CHECK);
        loop {
            let v = read(&data_home());
            if auto_on(&v) && due(v.get("last_check_utc").and_then(Value::as_str), Utc::now()) {
                let _ = tauri::async_runtime::block_on(check(&app, false));
            }
            std::thread::sleep(TICK);
        }
    });
}

pub fn set(app: &AppHandle, auto: Option<bool>, ch: Option<String>) -> Result<Value, String> {
    let home = data_home();
    let mut kv: Vec<(&str, Value)> = vec![];
    if let Some(a) = auto {
        kv.push(("auto", json!(a)));
    }
    if let Some(c) = ch {
        if !CHANNELS.contains(&c.as_str()) {
            return Err(format!("unknown channel {c:?}"));
        }
        if c != channel(&read(&home)) {
            // what another channel offered does not apply to this one
            kv.push(("available", Value::Null));
            kv.push(("last_check_utc", Value::Null));
        }
        kv.push(("channel", json!(c)));
    }
    let v = write_keys(&home, &kv);
    // switched on (or another channel): check soon if a check is due
    if auto_on(&v) && due(v.get("last_check_utc").and_then(Value::as_str), Utc::now()) {
        let a = app.clone();
        tauri::async_runtime::spawn(async move {
            let _ = check(&a, false).await;
        });
    }
    Ok(status(app))
}

pub fn later(app: &AppHandle, version: String) -> Value {
    let until = (Utc::now() + chrono::Duration::hours(LATER_HOURS))
        .to_rfc3339_opts(chrono::SecondsFormat::Secs, true);
    write_keys(
        &data_home(),
        &[("later", json!({"version": version, "until": until}))],
    );
    status(app)
}

/// The page to open after an update restart, once.
pub fn take_resume() -> Option<String> {
    let home = data_home();
    let page = read(&home)
        .get("resume")
        .and_then(Value::as_str)
        .map(str::to_string);
    if let Some(p) = &page {
        write_keys(&home, &[("resume", Value::Null)]);
        app_log(&home, &format!("update: reopened {p} after the update"));
    }
    page.filter(|p| valid_page(p))
}

/// `home`, `settings:app`, `episode:2026-11-27`, ... (what App.svelte can open).
pub fn valid_page(p: &str) -> bool {
    p.len() <= 40
        && p.bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b':' || c == b'-' || c == b'_')
}

fn progress(app: &AppHandle, stage: &str, extra: Value) {
    let mut p = json!({ "stage": stage });
    if let (Some(o), Some(e)) = (p.as_object_mut(), extra.as_object()) {
        o.extend(e.clone());
    }
    let _ = app.emit("update-progress", p);
}

/// Download, verify, wait for builds, stop the collector, install and restart.
/// Returns only on failure (the installer replaces this process).
pub async fn install(app: AppHandle, page: Option<String>) -> Result<Value, String> {
    if INSTALLING.swap(true, Ordering::SeqCst) {
        return Err("i18n:ui.updates.err.busy".into());
    }
    let r = install_inner(&app, page).await;
    INSTALLING.store(false, Ordering::SeqCst);
    tracking::HOLD.store(false, Ordering::SeqCst);
    r
}

async fn install_inner(app: &AppHandle, page: Option<String>) -> Result<Value, String> {
    let home = data_home();
    let ch = channel(&read(&home));
    let fail = |key: &str, e: &dyn std::fmt::Display| {
        app_log(&home, &format!("update install failed ({key}): {e}"));
        write_keys(
            &home,
            &[("last_error", json!({"key": key, "detail": e.to_string()}))],
        );
        format!("i18n:ui.updates.err.{key}")
    };
    progress(app, "checking", json!({}));
    let upd = match updater(app, ch) {
        Ok(u) => u.check().await,
        Err(e) => Err(e),
    }
    .map_err(|e| fail(error_key(&e), &e))?
    .ok_or_else(|| fail("none", &"no update in the feed"))?;
    app_log(
        &home,
        &format!(
            "update: downloading {} from {}",
            upd.version, upd.download_url
        ),
    );
    let mut got = 0usize;
    let mut last = std::time::Instant::now();
    let app2 = app.clone();
    // `download` checks the signature against the compiled-in public key
    let bytes = upd
        .download(
            move |n, total| {
                got += n;
                if last.elapsed() > Duration::from_millis(200) {
                    last = std::time::Instant::now();
                    progress(&app2, "download", json!({"received": got, "total": total}));
                }
            },
            || {},
        )
        .await
        .map_err(|e| fail(error_key(&e), &e))?;
    app_log(
        &home,
        &format!(
            "update: {} downloaded ({} bytes), signature OK",
            upd.version,
            bytes.len()
        ),
    );
    let app3 = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let home = data_home();
        // never while an episode is building: wait for it (and keep new builds out)
        let _build = match crate::morning::BUILD_LOCK.try_lock() {
            Ok(g) => g,
            Err(_) => {
                progress(&app3, "waiting_build", json!({}));
                app_log(&home, "update: waiting for the episode build to finish");
                crate::morning::BUILD_LOCK
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
            }
        };
        // never while the recorder writes: stop it cleanly (the wish to record is kept)
        progress(&app3, "stopping", json!({}));
        tracking::HOLD.store(true, Ordering::SeqCst);
        let exe = collector_exe();
        tracking::stop_collector(&exe);
        for _ in 0..40 {
            if !tracking::collector_running(&exe) {
                break;
            }
            std::thread::sleep(Duration::from_millis(250));
        }
        if tracking::collector_running(&exe) {
            tracking::HOLD.store(false, Ordering::SeqCst);
            return Err("i18n:ui.updates.err.collector".to_string());
        }
        let page = page
            .filter(|p| valid_page(p))
            .unwrap_or_else(|| "home".into());
        write_keys(&home, &[("resume", json!(page)), ("later", Value::Null)]);
        app_log(
            &home,
            &format!("update: installing {} (then back to {page})", upd.version),
        );
        progress(&app3, "installing", json!({}));
        // passive NSIS with /UPDATE and /R; exits this process when the installer starts
        match upd.install(&bytes) {
            Ok(()) => Ok(json!({"installing": upd.version})),
            Err(e) => {
                let key = error_key(&e);
                app_log(&home, &format!("update install failed ({key}): {e}"));
                write_keys(
                    &home,
                    &[
                        ("resume", Value::Null),
                        ("last_error", json!({"key": key, "detail": e.to_string()})),
                    ],
                );
                Err(format!("i18n:ui.updates.err.{key}"))
            }
        }
    })
    .await
    .map_err(|e| e.to_string())?
}

/// `[notify] toast = false` in pipestory.toml (read only) also silences this one.
fn toasts_on(home: &Path) -> bool {
    let Ok(text) = std::fs::read_to_string(home.join("pipestory.toml")) else {
        return true;
    };
    let mut in_section = false;
    for line in text.lines() {
        let l = line.trim();
        if l.starts_with('[') {
            in_section = l == "[notify]";
        } else if in_section {
            if let Some((k, v)) = l.split_once('=') {
                if k.trim() == "toast" {
                    return v.split('#').next().unwrap_or("").trim() != "false";
                }
            }
        }
    }
    true
}

pub fn toast_xml(title: &str, body: &str) -> String {
    let esc = |s: &str| {
        s.replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;")
            .replace('"', "&quot;")
    };
    format!(
        "<toast activationType=\"protocol\" launch=\"pipestory://update\"><visual><binding template=\"ToastGeneric\"><text>{}</text><text>{}</text></binding></visual><audio silent=\"true\"/></toast>",
        esc(title),
        esc(body)
    )
}

/// A quiet (silent) Windows notification, same mechanism as the episode toast.
fn toast(version: &str) {
    let home = data_home();
    if !toasts_on(&home) || std::env::var_os("PIPESTORY_NO_TOAST").is_some() {
        return;
    }
    let xml = toast_xml(
        &i18n::tr(
            "ui.updates.toast_title",
            &[("version", version.to_string())],
        ),
        &i18n::tr("ui.updates.toast_body", &[]),
    );
    #[cfg(windows)]
    {
        let script = format!(
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;\
             [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null;\
             $x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml('{}');\
             $t = New-Object Windows.UI.Notifications.ToastNotification $x;\
             [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{}').Show($t)",
            xml.replace('\'', "''"),
            crate::morning::AUMID
        );
        let mut c = std::process::Command::new("powershell.exe");
        crate::hidden(&mut c).args(["-NoProfile", "-NonInteractive", "-Command", &script]);
        match c.output() {
            Ok(o) if o.status.success() => {
                app_log(&home, &format!("update: toast shown for {version}"))
            }
            Ok(o) => app_log(
                &home,
                &format!(
                    "update: toast not shown: {}",
                    String::from_utf8_lossy(&o.stderr).trim()
                ),
            ),
            Err(e) => app_log(&home, &format!("update: toast not shown: {e}")),
        }
    }
    #[cfg(not(windows))]
    let _ = xml;
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions_only_go_up() {
        assert!(is_newer("0.10.0", "0.9.1"));
        assert!(is_newer("1.0.0", "0.99.99"));
        assert!(is_newer("v0.10.1", "0.10.0"));
        assert!(!is_newer("0.10.0", "0.10.0"));
        assert!(!is_newer("0.9.9", "0.10.0"), "downgrades are never offered");
        assert!(!is_newer("0.10.0-preview", "0.10.0"));
        assert!(!is_newer("garbage", "0.1.0") && !is_newer("0.2.0", "x"));
    }

    #[test]
    fn feed_per_channel_and_override() {
        assert_eq!(
            feed_url("preview", None),
            "https://github.com/kubade123/pipe-story/releases/download/updates-preview/latest.json"
        );
        assert!(feed_url("stable", Some("  ".into())).contains("updates-stable/latest.json"));
        assert_eq!(
            feed_url(
                "stable",
                Some("http://127.0.0.1:8765/{channel}/latest.json".into())
            ),
            "http://127.0.0.1:8765/stable/latest.json"
        );
        assert!(
            !FEED.contains("{{"),
            "no user data (current version, target) in the request"
        );
    }

    #[test]
    fn prefs_defaults() {
        let v = json!({});
        assert!(auto_on(&v));
        assert_eq!(channel(&v), "preview");
        let v = json!({"auto": false, "channel": "stable"});
        assert!(!auto_on(&v));
        assert_eq!(channel(&v), "stable");
        assert_eq!(channel(&json!({"channel": "nightly"})), "preview");
    }

    #[test]
    fn checks_are_daily() {
        let now = DateTime::parse_from_rfc3339("2026-12-01T12:00:00Z")
            .unwrap()
            .with_timezone(&Utc);
        assert!(due(None, now));
        assert!(due(Some("not a date"), now));
        assert!(!due(Some("2026-12-01T01:00:00Z"), now));
        assert!(due(Some("2026-11-30T11:59:00Z"), now));
        assert!(
            due(Some("2026-12-03T00:00:00Z"), now),
            "a clock that went back checks again"
        );
    }

    #[test]
    fn later_holds_for_that_version() {
        let now = DateTime::parse_from_rfc3339("2026-12-01T12:00:00Z")
            .unwrap()
            .with_timezone(&Utc);
        let v = json!({"later": {"version": "0.10.1", "until": "2026-12-02T12:00:00Z"}});
        assert!(snoozed(&v, "0.10.1", now));
        assert!(!snoozed(&v, "0.10.2", now), "a newer version shows again");
        let then = DateTime::parse_from_rfc3339("2026-12-02T12:00:01Z")
            .unwrap()
            .with_timezone(&Utc);
        assert!(!snoozed(&v, "0.10.1", then));
        assert!(!snoozed(&json!({}), "0.10.1", now));
    }

    #[test]
    fn notes_in_each_language() {
        let raw = json!({"version": "0.10.1", "notes": "Fixes", "notes_id": "Perbaikan", "release_url": "https://github.com/x", "platforms": {}});
        let i = info(&raw, "0.10.1", "0.10.0", None);
        assert_eq!(i["notes"]["en"], "Fixes");
        assert_eq!(i["notes"]["id"], "Perbaikan");
        assert_eq!(i["url"], "https://github.com/x");
        assert_eq!(i["current"], "0.10.0");
    }

    #[test]
    fn resume_pages_are_plain() {
        assert!(
            valid_page("settings:app") && valid_page("episode:2026-11-27") && valid_page("home")
        );
        assert!(!valid_page("../x") && !valid_page("a b") && !valid_page(&"x".repeat(41)));
    }

    #[test]
    fn toast_is_silent_and_escaped() {
        let x = toast_xml("PipeStory 0.10.1 <ready>", "Open & install");
        assert!(x.contains("<audio silent=\"true\"/>"));
        assert!(x.contains("&lt;ready&gt;") && x.contains("Open &amp; install"));
        assert!(x.contains("launch=\"pipestory://update\""));
    }

    #[test]
    fn prefs_file_round_trip() {
        let dir = std::env::temp_dir().join(format!("ps-upd-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        write_keys(&dir, &[("auto", json!(false))]);
        write_keys(&dir, &[("channel", json!("stable"))]);
        let v = read(&dir);
        assert_eq!(v["auto"], json!(false));
        assert_eq!(v["channel"], json!("stable"));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
