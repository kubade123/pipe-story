//! Screenshots (M5, PRD §5.3, FR-12): opt-in, active window only, event-triggered.
//! Everything here is platform-independent and unit-tested; `win.rs` does the
//! capture and the OCR.
//!
//! * [`Planner`] decides *when*: a new file/document title, the start (and middle)
//!   of a browsing rabbit hole, the middle of a long focus and sparse check-ins
//!   during long sessions, the first activity after 23:00. At most `max_per_day`,
//!   never two within 3 minutes.
//! * [`excluded`] decides *never*: password managers, banking, messaging,
//!   incognito/InPrivate windows, the lock screen and UAC, denylisted apps and
//!   titles, and the owner's screenshot exclusions.
//! * [`sensitive_words`] decides what OCR found that must be blurred: emails,
//!   phone numbers, keys and tokens, passwords, IPs, card numbers.

use chrono::{DateTime, Duration, Utc};
use serde::Deserialize;
use std::collections::HashSet;

use crate::patterns::{app_matches, title_matches};

#[derive(Debug, Clone, Deserialize, PartialEq)]
#[serde(default)]
pub struct ShotConfig {
    pub enabled: bool,
    pub max_per_day: u32,
    pub polaroid_filter: bool,
    pub exclude_apps: Vec<String>,
    pub exclude_title_patterns: Vec<String>,
}

impl Default for ShotConfig {
    fn default() -> Self {
        ShotConfig {
            enabled: false,
            max_per_day: 200,
            polaroid_filter: true,
            exclude_apps: vec![],
            exclude_title_patterns: vec![],
        }
    }
}

/// Apps never captured, whatever the settings say.
pub const NEVER_APPS: &[&str] = &[
    // password managers
    "KeePass*.exe",
    "1Password*.exe",
    "Bitwarden*.exe",
    "LastPass*.exe",
    "Dashlane*.exe",
    "Keeper*.exe",
    "NordPass*.exe",
    "RoboForm*.exe",
    "Enpass*.exe",
    "ProtonPass*.exe",
    // messaging
    "WhatsApp*.exe",
    "Telegram*.exe",
    "Signal*.exe",
    "Discord*.exe",
    "Messenger*.exe",
    "LINE*.exe",
    "Viber*.exe",
    "Skype*.exe",
    "slack.exe",
    "ms-teams.exe",
    "Teams.exe",
    "Element*.exe",
    "Thunderbird.exe",
    "OUTLOOK.EXE",
    "olk.exe",
    "HxOutlook.exe",
    // banking and wallets
    "*Bank*.exe",
    "*Wallet*.exe",
    // system: lock screen, UAC, credentials
    "LockApp.exe",
    "consent.exe",
    "CredentialUIBroker.exe",
    "LogonUI.exe",
];

/// Window titles never captured (matched case-insensitively as words/patterns).
pub const NEVER_TITLES: &[&str] = &[
    "*Incognito*",
    "*InPrivate*",
    "*Private Browsing*",
    "*password*",
    "*kata sandi*",
    "*sign in*",
    "*log in*",
    "*login*",
    "*masuk*",
    "*bank*",
    "*BCA*",
    "*Mandiri*",
    "*BRImo*",
    "*BNI Mobile*",
    "*Livin*",
    "*PayPal*",
    "*wise.com*",
    "*Revolut*",
    "*m-banking*",
    "*internet banking*",
    "*klikbca*",
    "*WhatsApp*",
    "*Telegram*",
    "*Messenger*",
    "*Gmail*",
    "*Inbox*",
    "*Kotak Masuk*",
    "*Outlook*",
    "*.env*",
    "*id_rsa*",
    "*credentials*",
    "*secret*",
];

/// Why a window must not be captured (None = allowed).
pub fn excluded(
    app: Option<&str>,
    title: Option<&str>,
    locked: bool,
    cfg: &ShotConfig,
    denylist_apps: &[String],
    denylist_titles: &[String],
) -> Option<&'static str> {
    if locked {
        return Some("locked");
    }
    let Some(app) = app else {
        return Some("no app");
    };
    let title = title.unwrap_or("");
    let never: Vec<String> = NEVER_APPS.iter().map(|s| s.to_string()).collect();
    if app_matches(&never, app) {
        return Some("protected app");
    }
    if app_matches(denylist_apps, app) || app_matches(&cfg.exclude_apps, app) {
        return Some("excluded app");
    }
    let never_t: Vec<String> = NEVER_TITLES.iter().map(|s| s.to_string()).collect();
    if title_matches(&never_t, title) {
        return Some("protected title");
    }
    if title_matches(denylist_titles, title) || title_matches(&cfg.exclude_title_patterns, title) {
        return Some("excluded title");
    }
    None
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Trigger {
    NewTitle,
    RabbitHole,
    FocusMid,
    CheckIn,
    LateNight,
    Manual,
}

impl Trigger {
    pub fn as_str(self) -> &'static str {
        match self {
            Trigger::NewTitle => "new_title",
            Trigger::RabbitHole => "rabbit_hole",
            Trigger::FocusMid => "focus_mid",
            Trigger::CheckIn => "check_in",
            Trigger::LateNight => "late_night",
            Trigger::Manual => "manual",
        }
    }
}

const BROWSERS: &[&str] = &[
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
];
const FILE_EXT: &[&str] = &[
    ".sql", ".py", ".rs", ".ts", ".tsx", ".js", ".jsx", ".go", ".java", ".kt", ".cs", ".cpp", ".c", ".h", ".rb", ".php", ".md", ".ipynb",
    ".json", ".yaml", ".yml", ".toml", ".csv", ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".ppt", ".pdf", ".txt", ".html", ".css",
    ".svelte", ".vue", ".scala", ".r", ".swift", ".dart", ".sh", ".ps1",
];

pub fn has_file_name(title: &str) -> bool {
    let t = title.to_lowercase();
    t.split(|c: char| c.is_whitespace() || "|—–-()[]\"'".contains(c))
        .any(|w| FILE_EXT.iter().any(|e| w.len() > e.len() && w.ends_with(e)))
}

/// When to take a screenshot. Feed it every poll of an *allowed, active* window.
pub struct Planner {
    pub day: Option<chrono::NaiveDate>,
    pub taken_today: u32,
    last_shot: Option<DateTime<Utc>>,
    seen_titles: HashSet<String>,
    pending_title: Option<(String, DateTime<Utc>)>,
    focus_app: Option<String>,
    focus_since: Option<DateTime<Utc>>,
    focus_shots: u32,
    hops: Vec<DateTime<Utc>>,
    last_browser_title: Option<String>,
    rabbit_shots: u32,
    late_done: bool,
}

pub const COOLDOWN_MIN: i64 = 3;

impl Default for Planner {
    fn default() -> Self {
        Self::new()
    }
}

impl Planner {
    pub fn new() -> Planner {
        Planner {
            day: None,
            taken_today: 0,
            last_shot: None,
            seen_titles: HashSet::new(),
            pending_title: None,
            focus_app: None,
            focus_since: None,
            focus_shots: 0,
            hops: vec![],
            last_browser_title: None,
            rabbit_shots: 0,
            late_done: false,
        }
    }

    /// One poll: `day` is the story date, `local_hour` the local wall-clock hour.
    /// Returns the trigger to capture now, if any.
    pub fn poll(
        &mut self,
        t: DateTime<Utc>,
        day: chrono::NaiveDate,
        local_hour: u32,
        app: &str,
        title: &str,
        max_per_day: u32,
    ) -> Option<Trigger> {
        if self.day != Some(day) {
            *self = Planner::new();
            self.day = Some(day);
        }
        let app_l = app.to_lowercase();
        // focus: continuous time in one app
        if self.focus_app.as_deref() != Some(app_l.as_str()) {
            self.focus_app = Some(app_l.clone());
            self.focus_since = Some(t);
            self.focus_shots = 0;
        }
        // browsing hops: browser title changes
        let is_browser = BROWSERS.contains(&app_l.as_str());
        if is_browser {
            if self.last_browser_title.as_deref() != Some(title) {
                self.hops.push(t);
                self.last_browser_title = Some(title.to_string());
            }
        } else {
            self.last_browser_title = None;
        }
        self.hops.retain(|h| t - *h <= Duration::minutes(10));
        if self.hops.is_empty() {
            self.rabbit_shots = 0;
        }
        // a new file/document title, once it has stayed 20 s
        let key = format!("{app_l}|{title}");
        let mut want = None;
        if has_file_name(title) && !self.seen_titles.contains(&key) {
            match &self.pending_title {
                Some((k, since)) if *k == key => {
                    if t - *since >= Duration::seconds(20) {
                        want = Some(Trigger::NewTitle);
                    }
                }
                _ => self.pending_title = Some((key.clone(), t)),
            }
        }
        if want.is_none() && !(4..23).contains(&local_hour) && !self.late_done {
            want = Some(Trigger::LateNight);
        }
        if want.is_none() && is_browser && self.hops.len() >= 5 {
            // start of the rabbit hole, then once in its middle (15 min later)
            if self.rabbit_shots == 0 || (self.rabbit_shots == 1 && self.last_shot.map(|s| t - s >= Duration::minutes(15)).unwrap_or(true))
            {
                want = Some(Trigger::RabbitHole);
            }
        }
        if want.is_none() {
            let focused = t - self.focus_since.unwrap_or(t);
            // middle of a long focus (25 min), then sparse check-ins every 60 min
            if (self.focus_shots == 0 && focused >= Duration::minutes(25))
                || (self.focus_shots >= 1 && focused >= Duration::minutes(25 + 60 * self.focus_shots as i64))
            {
                want = Some(if self.focus_shots == 0 {
                    Trigger::FocusMid
                } else {
                    Trigger::CheckIn
                });
            }
        }
        let want = want?;
        if self.taken_today >= max_per_day {
            return None;
        }
        if let Some(last) = self.last_shot {
            if t - last < Duration::minutes(COOLDOWN_MIN) {
                return None;
            }
        }
        Some(want)
    }

    /// The capture for `trig` was done (or was refused for privacy: then it still
    /// counts as handled, so the planner does not retry every poll).
    pub fn taken(&mut self, t: DateTime<Utc>, trig: Trigger, app: &str, title: &str, saved: bool) {
        if saved {
            self.taken_today += 1;
            self.last_shot = Some(t);
        }
        match trig {
            Trigger::NewTitle => {
                self.seen_titles.insert(format!("{}|{title}", app.to_lowercase()));
                self.pending_title = None;
            }
            Trigger::LateNight => self.late_done = true,
            Trigger::RabbitHole => self.rabbit_shots += 1,
            Trigger::FocusMid | Trigger::CheckIn => self.focus_shots += 1,
            Trigger::Manual => {}
        }
    }
}

// ------------------------------------------------------------ one shot --

use crate::imageops::{Img, Rect};
use std::path::{Path, PathBuf};

/// Max width kept on disk (about 60-120 KB as JPEG).
pub const MAX_W: u32 = 960;
/// More hidden words than this: the window is mostly private, drop the shot.
pub const MAX_REDACTIONS: usize = 15;

pub struct Processed {
    pub jpeg: Vec<u8>,
    pub w: u32,
    pub h: u32,
    pub phash: u64,
    pub redactions: usize,
    /// OCR text, line by line, with every hidden word replaced by [redacted]
    pub ocr_text: String,
}

/// OCR words (text, rectangle in `full` pixels, line number) -> blurred, filtered,
/// downscaled JPEG. Err = drop the shot (blank, or too much private text).
pub fn process(mut full: Img, words: &[(String, Rect, usize)], polaroid: bool, seed: u64) -> Result<Processed, &'static str> {
    if full.is_blank() {
        return Err("blank screen");
    }
    let mut hidden = vec![false; words.len()];
    let lines: std::collections::BTreeMap<usize, Vec<usize>> = words.iter().enumerate().fold(Default::default(), |mut m, (i, w)| {
        m.entry(w.2).or_insert_with(Vec::new).push(i);
        m
    });
    for idx in lines.values() {
        let texts: Vec<&str> = idx.iter().map(|&i| words[i].0.as_str()).collect();
        for k in sensitive_words(&texts) {
            hidden[idx[k]] = true;
        }
    }
    let redactions = hidden.iter().filter(|h| **h).count();
    if redactions > MAX_REDACTIONS {
        return Err("too much private text");
    }
    for (i, w) in words.iter().enumerate() {
        if hidden[i] {
            full.pixelate(w.1, 4);
        }
    }
    let mut img = full.downscale(MAX_W);
    if polaroid {
        img.polaroid(seed);
    }
    let mut jpeg = img.to_jpeg(72).map_err(|_| "jpeg")?;
    if jpeg.len() > 150_000 {
        jpeg = img.to_jpeg(55).map_err(|_| "jpeg")?;
    }
    let ocr_text = lines
        .values()
        .map(|idx| {
            idx.iter()
                .map(|&i| if hidden[i] { "[redacted]" } else { words[i].0.as_str() })
                .collect::<Vec<_>>()
                .join(" ")
        })
        .collect::<Vec<_>>()
        .join("\n");
    Ok(Processed {
        phash: img.dhash(),
        w: img.w,
        h: img.h,
        jpeg,
        redactions,
        ocr_text,
    })
}

pub fn shots_dir(home: &Path, day: chrono::NaiveDate) -> PathBuf {
    home.join("media").join(day.format("%Y-%m-%d").to_string()).join("shots")
}

/// Write `shot-<ts>-<hex>.jpg` and its `.json` (JPEG first, JSON last via rename).
#[allow(clippy::too_many_arguments)]
pub fn save(
    home: &Path,
    day: chrono::NaiveDate,
    t: DateTime<Utc>,
    device_id: &str,
    app_key: &str,
    trigger: Trigger,
    p: &Processed,
    rnd: u32,
) -> std::io::Result<PathBuf> {
    let dir = shots_dir(home, day);
    crate::paths::create_dir_in_home(home, &dir)?;
    let stem = format!("shot-{}-{:08x}", t.format("%Y%m%dT%H%M%SZ"), rnd);
    std::fs::write(dir.join(format!("{stem}.jpg")), &p.jpeg)?;
    let meta = serde_json::json!({
        "v": 1,
        "shot_id": format!("{device_id}-{}", &stem[5..]),
        "device_id": device_id,
        "captured_utc": t.format("%Y-%m-%dT%H:%M:%SZ").to_string(),
        "story_date": day.format("%Y-%m-%d").to_string(),
        "app_key": app_key,
        "trigger": trigger.as_str(),
        "image": format!("{stem}.jpg"),
        "width": p.w,
        "height": p.h,
        "phash": format!("{:016x}", p.phash),
        "ocr_redactions": p.redactions,
        "ocr_text": p.ocr_text,
    });
    let tmp = dir.join(format!("{stem}.json.tmp"));
    std::fs::write(&tmp, serde_json::to_vec_pretty(&meta).unwrap_or_default())?;
    let out = dir.join(format!("{stem}.json"));
    std::fs::rename(&tmp, &out)?;
    Ok(out)
}

// ------------------------------------------------------ sensitive words --

fn is_email(w: &str) -> bool {
    let w = w.trim_matches(|c: char| "<>()[],;:\"'".contains(c));
    match w.split_once('@') {
        Some((a, b)) => !a.is_empty() && b.contains('.') && !b.starts_with('.') && !b.ends_with('.'),
        None => false,
    }
}

fn digits(w: &str) -> usize {
    w.chars().filter(|c| c.is_ascii_digit()).count()
}

fn is_ipv4(w: &str) -> bool {
    let w = w.trim_matches(|c: char| !c.is_ascii_digit() && c != '.');
    let parts: Vec<&str> = w.split('.').collect();
    parts.len() == 4
        && parts
            .iter()
            .all(|p| !p.is_empty() && p.len() <= 3 && p.parse::<u16>().map(|n| n <= 255).unwrap_or(false))
}

fn is_tokenish(w: &str) -> bool {
    let w = w.trim_matches(|c: char| "<>()[],;:\"'.".contains(c));
    if w.starts_with("eyJ") && w.len() > 20 {
        return true; // JWT
    }
    if (w.starts_with("AKIA") || w.starts_with("ASIA")) && w.len() >= 20 {
        return true;
    }
    if w.starts_with("sk-") || w.starts_with("ghp_") || w.starts_with("xox") || w.starts_with("AIza") {
        return w.len() >= 16;
    }
    let alnum = w.chars().filter(|c| c.is_ascii_alphanumeric()).count();
    let has_digit = w.chars().any(|c| c.is_ascii_digit());
    let has_alpha = w.chars().any(|c| c.is_ascii_alphabetic());
    // long random-looking strings: hex/base64 keys, session ids
    w.len() >= 24 && alnum * 10 >= w.len() * 8 && has_digit && has_alpha && !w.contains('/')
}

fn is_phone(w: &str) -> bool {
    let d = digits(w);
    (9..=15).contains(&d) && w.chars().all(|c| c.is_ascii_digit() || "+-().".contains(c))
}

fn is_card(w: &str) -> bool {
    let ds: Vec<u32> = w.chars().filter_map(|c| c.to_digit(10)).collect();
    if ds.len() < 13 || ds.len() > 19 || !w.chars().all(|c| c.is_ascii_digit() || c == '-' || c == ' ') {
        return false;
    }
    let sum: u32 = ds
        .iter()
        .rev()
        .enumerate()
        .map(|(i, d)| {
            if i % 2 == 1 {
                let x = d * 2;
                if x > 9 {
                    x - 9
                } else {
                    x
                }
            } else {
                *d
            }
        })
        .sum();
    sum.is_multiple_of(10)
}

const SECRET_KEYS: &[&str] = &[
    "password", "passwd", "pwd", "passcode", "pin", "otp", "token", "secret", "apikey", "api_key", "sandi", "key:",
];

/// Indices of OCR words (in reading order, one line at a time) to blur. A phone
/// number split over several words ("0812 5550 1234") is caught by joining
/// neighbours; after a secret keyword the next word is blurred too.
pub fn sensitive_words(words: &[&str]) -> Vec<usize> {
    let mut out = vec![];
    for (i, w) in words.iter().enumerate() {
        let lw = w.to_lowercase();
        if is_email(w)
            || is_ipv4(w)
            || is_tokenish(w)
            || is_phone(w)
            || w.contains("token=")
            || w.contains("key=")
            || w.contains("password=")
        {
            out.push(i);
            continue;
        }
        if SECRET_KEYS
            .iter()
            .any(|k| lw.trim_end_matches(':').trim_end_matches('=') == k.trim_end_matches(':') || lw.starts_with(&format!("{k}=")))
            && i + 1 < words.len()
        {
            out.push(i + 1);
            if i + 2 < words.len() && matches!(words[i + 1].to_lowercase().as_str(), "is" | ":" | "=" | "itu" | "adalah") {
                out.push(i + 2);
            }
        }
        // numbers split by spaces: phone or card over up to 4 words
        for n in 2..=4 {
            if i + n <= words.len() {
                let joined = words[i..i + n].join(" ");
                if words[i..i + n]
                    .iter()
                    .all(|x| x.chars().all(|c| c.is_ascii_digit() || "+-().".contains(c)))
                    && (is_phone(&joined.replace(' ', "")) || is_card(&joined))
                {
                    out.extend(i..i + n);
                }
            }
        }
    }
    out.sort_unstable();
    out.dedup();
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::NaiveDate;

    fn at(s: &str) -> DateTime<Utc> {
        s.parse().unwrap()
    }

    #[test]
    fn protected_windows_are_never_captured() {
        let c = ShotConfig {
            exclude_apps: vec!["notepad.exe".into()],
            exclude_title_patterns: vec!["*salary*".into()],
            ..Default::default()
        };
        let ok = |app: &str, title: &str| excluded(Some(app), Some(title), false, &c, &[], &[]);
        assert_eq!(ok("Code.exe", "main.rs - pipe-story - Visual Studio Code"), None);
        assert_eq!(ok("KeePassXC.exe", "Passwords.kdbx"), Some("protected app"));
        assert_eq!(ok("WhatsApp.exe", "WhatsApp"), Some("protected app"));
        assert_eq!(ok("chrome.exe", "New Incognito tab - Google Chrome"), Some("protected title"));
        assert_eq!(ok("msedge.exe", "InPrivate - Microsoft Edge"), Some("protected title"));
        assert_eq!(ok("chrome.exe", "KlikBCA Individual - Google Chrome"), Some("protected title"));
        assert_eq!(ok("chrome.exe", "Sign in - Google Accounts"), Some("protected title"));
        assert_eq!(ok("notepad.exe", "notes.txt"), Some("excluded app"));
        assert_eq!(ok("Code.exe", "salary-2026.xlsx"), Some("excluded title"));
        assert_eq!(excluded(Some("Code.exe"), Some("x"), true, &c, &[], &[]), Some("locked"));
        assert_eq!(
            excluded(Some("x.exe"), Some("x"), false, &c, &["x.exe".into()], &[]),
            Some("excluded app")
        );
        assert_eq!(excluded(None, None, false, &c, &[], &[]), Some("no app"));
    }

    #[test]
    fn planner_new_title_after_20s_once() {
        let d = NaiveDate::from_ymd_opt(2026, 11, 27).unwrap();
        let mut p = Planner::new();
        let t0 = at("2026-11-27T02:00:00Z");
        assert_eq!(
            p.poll(t0, d, 9, "Code.exe", "partition_v4.sql - etl - Visual Studio Code", 200),
            None
        );
        let t1 = t0 + Duration::seconds(25);
        assert_eq!(
            p.poll(t1, d, 9, "Code.exe", "partition_v4.sql - etl - Visual Studio Code", 200),
            Some(Trigger::NewTitle)
        );
        p.taken(
            t1,
            Trigger::NewTitle,
            "Code.exe",
            "partition_v4.sql - etl - Visual Studio Code",
            true,
        );
        let t2 = t1 + Duration::minutes(5);
        assert_eq!(
            p.poll(t2, d, 9, "Code.exe", "partition_v4.sql - etl - Visual Studio Code", 200),
            None
        );
        assert!(!has_file_name("Settings") && has_file_name("Q3 report.xlsx - Excel"));
    }

    #[test]
    fn planner_focus_rabbit_hole_late_night_cooldown_and_cap() {
        let d = NaiveDate::from_ymd_opt(2026, 11, 27).unwrap();
        let mut p = Planner::new();
        let t0 = at("2026-11-27T02:00:00Z");
        // 24 min of focus: nothing; 25 min: the middle of the focus
        assert_eq!(p.poll(t0, d, 9, "dbeaver.exe", "DBeaver", 200), None);
        assert_eq!(p.poll(t0 + Duration::minutes(24), d, 9, "dbeaver.exe", "DBeaver", 200), None);
        let t = t0 + Duration::minutes(25);
        assert_eq!(p.poll(t, d, 9, "dbeaver.exe", "DBeaver", 200), Some(Trigger::FocusMid));
        p.taken(t, Trigger::FocusMid, "dbeaver.exe", "DBeaver", true);
        assert_eq!(p.poll(t0 + Duration::minutes(84), d, 9, "dbeaver.exe", "DBeaver", 200), None);
        assert_eq!(
            p.poll(t0 + Duration::minutes(85), d, 10, "dbeaver.exe", "DBeaver", 200),
            Some(Trigger::CheckIn)
        );
        // five browser title changes in 10 min: the start of a rabbit hole (after the cooldown)
        let mut p = Planner::new();
        let b = at("2026-11-27T03:00:00Z");
        let mut got = None;
        for i in 0..5 {
            got = p.poll(
                b + Duration::minutes(i),
                d,
                10,
                "chrome.exe",
                &format!("page {i} - Google Chrome"),
                200,
            );
        }
        assert_eq!(got, Some(Trigger::RabbitHole));
        p.taken(b + Duration::minutes(4), Trigger::RabbitHole, "chrome.exe", "page 4", true);
        assert_eq!(
            p.poll(b + Duration::minutes(5), d, 10, "chrome.exe", "page 5 - Google Chrome", 200),
            None
        );
        // late night once, then the cap
        let mut p = Planner::new();
        let n = at("2026-11-27T16:05:00Z");
        assert_eq!(p.poll(n, d, 23, "Code.exe", "x", 200), Some(Trigger::LateNight));
        p.taken(n, Trigger::LateNight, "Code.exe", "x", true);
        assert_eq!(p.poll(n + Duration::minutes(10), d, 23, "Code.exe", "x", 200), None);
        let mut p = Planner::new();
        assert_eq!(p.poll(n, d, 23, "Code.exe", "x", 0), None);
        // a new story day resets the counters
        p.taken(n, Trigger::Manual, "Code.exe", "x", true);
        p.poll(n + Duration::days(1), d.succ_opt().unwrap(), 9, "Code.exe", "x", 200);
        assert_eq!(p.taken_today, 0);
    }

    fn page() -> Img {
        let (w, h) = (1200u32, 700u32);
        let mut px = vec![];
        for y in 0..h {
            for x in 0..w {
                let v = if (x / 7 + y / 11) % 3 == 0 { 40 } else { 230 };
                px.extend_from_slice(&[v, v, v, 255]);
            }
        }
        Img::new(w, h, px)
    }

    #[test]
    fn a_shot_is_blurred_where_ocr_found_secrets() {
        let r = |x: u32| Rect { x, y: 100, w: 90, h: 20 };
        let words = vec![
            ("Contact".to_string(), r(10), 0),
            ("budi@example.com".to_string(), r(110), 0),
            (
                "SELECT".to_string(),
                Rect {
                    x: 10,
                    y: 200,
                    w: 80,
                    h: 20,
                },
                1,
            ),
            (
                "count()".to_string(),
                Rect {
                    x: 100,
                    y: 200,
                    w: 80,
                    h: 20,
                },
                1,
            ),
        ];
        let p = process(page(), &words, true, 7).unwrap();
        assert_eq!(p.redactions, 1);
        assert_eq!(p.ocr_text, "Contact [redacted]\nSELECT count()");
        assert_eq!((p.w, p.h), (960, 560));
        assert!(p.jpeg.len() > 1000 && p.jpeg.len() < 200_000);
        // too much private text: dropped; blank: dropped
        let many: Vec<(String, Rect, usize)> = (0..16).map(|i| (format!("a{i}@example.com"), r(i * 60), 0)).collect();
        assert_eq!(process(page(), &many, false, 1).err(), Some("too much private text"));
        assert_eq!(
            process(Img::new(64, 64, vec![255; 64 * 64 * 4]), &[], false, 1).err(),
            Some("blank screen")
        );
        // saved as JPEG + JSON
        let home = std::env::temp_dir().join(format!("pipestory-shots-{}", std::process::id()));
        std::fs::create_dir_all(&home).unwrap();
        let d = chrono::NaiveDate::from_ymd_opt(2026, 11, 27).unwrap();
        let j = save(
            &home,
            d,
            at("2026-11-27T02:00:00Z"),
            "win-x",
            "Code.exe",
            Trigger::NewTitle,
            &p,
            0xabc,
        )
        .unwrap();
        let meta: serde_json::Value = serde_json::from_slice(&std::fs::read(&j).unwrap()).unwrap();
        assert_eq!(meta["shot_id"], "win-x-20261127T020000Z-00000abc");
        assert_eq!(meta["trigger"], "new_title");
        assert!(j.with_extension("jpg").exists());
        std::fs::remove_dir_all(&home).unwrap();
    }

    #[test]
    fn sensitive_words_are_found() {
        let w = |s: &str| sensitive_words(&s.split_whitespace().collect::<Vec<_>>());
        assert_eq!(w("mail budi.s@example.co.id today"), vec![1]);
        assert_eq!(w("call 0812 5550 1234 now"), vec![1, 2, 3]);
        assert_eq!(w("call +62-812-5550-1234"), vec![1]);
        assert_eq!(w("ssh 10.20.30.40 ok"), vec![1]);
        assert_eq!(w("key AKIAIOSFODNN7EXAMPLE"), vec![1]);
        assert_eq!(w("Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc"), vec![1]);
        assert_eq!(w("password: Hunter2SimPw!"), vec![1]);
        assert_eq!(w("the PIN is 4821"), vec![2, 3]);
        assert_eq!(w("card 4111 1111 1111 1111"), vec![1, 2, 3, 4]);
        assert_eq!(w("session 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b"), vec![1]);
        assert_eq!(w("SELECT count() FROM events WHERE day = 2026"), Vec::<usize>::new());
        assert_eq!(w("partition_v4.sql line 48"), Vec::<usize>::new());
    }
}
