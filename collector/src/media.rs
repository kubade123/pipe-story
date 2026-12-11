//! Music as the episode's soundtrack (0.15): what Windows says is playing ("now
//! playing", the media overlay of the volume keys) turned into plays.
//!
//! Platform-independent and unit-tested on Linux; `nowplaying` (Windows only) reads
//! `GlobalSystemMediaTransportControlsSessionManager` and feeds snapshots here.
//!
//! Rules:
//! * Only time while a session is **playing** becomes a play; a pause, a stop, a new
//!   track, a closed session or PipeStory's own pause closes it.
//! * `[music] pc = false`, a denylisted app (`denylist_apps`, matched on the app's key
//!   such as `chrome.exe` or `Spotify.exe`) or a title/artist matching
//!   `denylist_title_patterns` is never recorded.
//! * A play never crosses a story-day boundary (split there), and a wall-clock gap
//!   over `gap` between observations (sleep) closes plays at the last observation.
//! * Each closed play is one line of `spool/media/YYYY-MM-DD.jsonl` (the bronze event
//!   contract: `v`, `device_id`, `source = "media"`, times, `story_date`).

use std::collections::BTreeMap;
use std::fs::OpenOptions;
use std::io::Write;
use std::path::{Path, PathBuf};

use chrono::{DateTime, Duration, Utc};
use serde::{Deserialize, Serialize};

use crate::patterns::{app_matches, title_matches};
use crate::timeutil::{fmt_utc, next_boundary, story_date, DayStart, Tz};

pub const SOURCE: &str = "media";
const MAX_TEXT: usize = 200;

/// `[music]` in pipestory.toml (only the key the collector needs).
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(default)]
pub struct MusicConfig {
    /// Read what plays on this PC (on by default).
    pub pc: bool,
}

impl Default for MusicConfig {
    fn default() -> Self {
        MusicConfig { pc: true }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    Playing,
    Paused,
    Stopped,
    Other,
}

/// One media session as Windows reports it right now.
#[derive(Debug, Clone, PartialEq)]
pub struct NowPlaying {
    /// AppUserModelID of the player (`Spotify.exe`, `Chrome`, `MSEdge`, `AppleInc.AppleMusicWin_...!App`).
    pub app_id: String,
    pub title: String,
    pub artist: String,
    pub album: String,
    pub status: Status,
    /// What the player says it is playing (`music`, `video`), when it says.
    pub kind: Option<String>,
}

/// One closed play: exactly one line of the media spool.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Play {
    pub v: u32,
    pub device_id: String,
    pub source: String,
    pub start_utc: String,
    pub end_utc: String,
    /// The player as an app key (`chrome.exe`, `Spotify.exe`): what the denylist matches.
    pub app_key: String,
    /// The player's friendly name (`Chrome`, `Spotify`, `Apple Music`).
    pub app: String,
    pub app_id: String,
    pub title: String,
    pub artist: Option<String>,
    pub album: Option<String>,
    pub kind: Option<String>,
    pub story_date: String,
    /// `paused`, `stopped`, `changed`, `closed`, `tracking_paused`, `off`, `gap`, `day_boundary`, `stop`
    pub end_reason: String,
}

#[derive(Debug, Clone, PartialEq)]
struct Open {
    np: NowPlaying,
    start: DateTime<Utc>,
}

/// Friendly name and app key of a player from its AppUserModelID. Browsers and the
/// common music apps by name; anything else from the id itself.
pub fn app_name(app_id: &str) -> (String, String) {
    let low = app_id.to_ascii_lowercase();
    let base = low.rsplit(['\\', '/']).next().unwrap_or(&low).to_string();
    // installed web apps (PWAs) of Chrome and Edge: `Chrome._crx_<extension id>`
    if base.contains("_crx_cinhimbnkkaeohfgghhklpknlkffjgod") || base.contains("music.youtube.com") {
        return ("YouTube Music".into(), "youtube-music".into());
    }
    const KNOWN: &[(&str, &str, &str)] = &[
        ("spotify", "Spotify", "Spotify.exe"),
        ("applemusic", "Apple Music", "AppleMusic.exe"),
        ("itunes", "iTunes", "iTunes.exe"),
        ("zunemusic", "Media Player", "Microsoft.Media.Player.exe"),
        ("zunevideo", "Movies & TV", "Video.UI.exe"),
        ("vlc", "VLC", "vlc.exe"),
        ("deezer", "Deezer", "Deezer.exe"),
        ("tidal", "TIDAL", "TIDAL.exe"),
        ("amazonmusic", "Amazon Music", "Amazon Music.exe"),
        ("amazon music", "Amazon Music", "Amazon Music.exe"),
        ("soundcloud", "SoundCloud", "SoundCloud.exe"),
        ("foobar2000", "foobar2000", "foobar2000.exe"),
        ("musicbee", "MusicBee", "MusicBee.exe"),
        ("aimp", "AIMP", "AIMP.exe"),
        ("winamp", "Winamp", "winamp.exe"),
        ("wmplayer", "Windows Media Player", "wmplayer.exe"),
        ("msedge", "Edge", "msedge.exe"),
        ("microsoftedge", "Edge", "msedge.exe"),
        ("chrome", "Chrome", "chrome.exe"),
        ("brave", "Brave", "brave.exe"),
        ("opera", "Opera", "opera.exe"),
        ("vivaldi", "Vivaldi", "vivaldi.exe"),
        ("firefox", "Firefox", "firefox.exe"),
        // Firefox registers with a hash of its install path, the same on every PC
        ("308046b0af4a39cb", "Firefox", "firefox.exe"),
        ("6f193ccc56814779", "Firefox", "firefox.exe"),
        ("discord", "Discord", "Discord.exe"),
    ];
    for (needle, name, key) in KNOWN {
        if base.contains(needle) {
            return (name.to_string(), key.to_string());
        }
    }
    // `Publisher.AppName_hash!App` -> `AppName`; `player.exe` -> `player`
    let name = app_id
        .rsplit(['\\', '/'])
        .next()
        .unwrap_or(app_id)
        .split('!')
        .next()
        .unwrap_or(app_id)
        .split('_')
        .next()
        .unwrap_or(app_id);
    let name = name
        .rsplit('.')
        .find(|p| !p.eq_ignore_ascii_case("exe") && !p.is_empty())
        .unwrap_or(name);
    let key = if app_id.to_ascii_lowercase().ends_with(".exe") {
        app_id.rsplit(['\\', '/']).next().unwrap_or(app_id).to_string()
    } else {
        format!("{name}.exe")
    };
    let mut c = name.chars();
    let pretty = match c.next() {
        Some(f) => f.to_uppercase().collect::<String>() + c.as_str(),
        None => "Media".into(),
    };
    (pretty, key)
}

fn clean(s: &str) -> String {
    let t: String = s.chars().map(|c| if c.is_control() { ' ' } else { c }).collect();
    t.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(MAX_TEXT).collect()
}

/// Rules that decide whether a session may be recorded at all.
#[derive(Debug, Clone, Default)]
pub struct Privacy {
    pub enabled: bool,
    pub denylist_apps: Vec<String>,
    pub denylist_title_patterns: Vec<String>,
}

impl Privacy {
    pub fn allows(&self, np: &NowPlaying) -> bool {
        if !self.enabled || np.title.trim().is_empty() {
            return false;
        }
        let (_, key) = app_name(&np.app_id);
        if app_matches(&self.denylist_apps, &key) || app_matches(&self.denylist_apps, &np.app_id) {
            return false;
        }
        !(title_matches(&self.denylist_title_patterns, &np.title)
            || title_matches(&self.denylist_title_patterns, &np.artist)
            || title_matches(&self.denylist_title_patterns, &np.album))
    }
}

/// Snapshots in, closed plays out. One open play per player (app id).
pub struct Tracker {
    pub device_id: String,
    pub tz: Tz,
    pub day_start: DayStart,
    pub gap: Duration,
    open: BTreeMap<String, Open>,
    last_seen: Option<DateTime<Utc>>,
}

fn same_track(a: &NowPlaying, b: &NowPlaying) -> bool {
    a.title == b.title && a.artist == b.artist && a.album == b.album
}

impl Tracker {
    pub fn new(device_id: &str, tz: Tz, day_start: DayStart) -> Tracker {
        Tracker {
            device_id: device_id.into(),
            tz,
            day_start,
            gap: Duration::seconds(120),
            open: BTreeMap::new(),
            last_seen: None,
        }
    }

    pub fn open_count(&self) -> usize {
        self.open.len()
    }

    fn close(&self, o: &Open, end: DateTime<Utc>, reason: &str, out: &mut Vec<Play>) {
        let mut start = o.start;
        while end > start {
            let b = next_boundary(self.tz, self.day_start, start);
            let (e, why) = if b < end { (b, "day_boundary") } else { (end, reason) };
            let (app, app_key) = app_name(&o.np.app_id);
            let opt = |s: &str| {
                let c = clean(s);
                (!c.is_empty()).then_some(c)
            };
            out.push(Play {
                v: 1,
                device_id: self.device_id.clone(),
                source: SOURCE.into(),
                start_utc: fmt_utc(start),
                end_utc: fmt_utc(e),
                app_key,
                app,
                app_id: clean(&o.np.app_id),
                title: clean(&o.np.title),
                artist: opt(&o.np.artist),
                album: opt(&o.np.album),
                kind: o.np.kind.clone(),
                story_date: story_date(self.tz, self.day_start, start).format("%Y-%m-%d").to_string(),
                end_reason: why.into(),
            });
            start = e;
        }
    }

    /// Feed what is playing at `now`. `tracking_paused` is PipeStory's pause switch.
    /// Returns the plays this closed.
    pub fn observe(&mut self, now: DateTime<Utc>, sessions: &[NowPlaying], privacy: &Privacy, tracking_paused: bool) -> Vec<Play> {
        let mut out = Vec::new();
        // sleep/wake guard: nothing was observed for a while, end everything back then
        if let Some(seen) = self.last_seen {
            if now - seen > self.gap || now < seen {
                for o in std::mem::take(&mut self.open).values() {
                    self.close(o, seen, "gap", &mut out);
                }
            }
        }
        self.last_seen = Some(now);
        let playing: BTreeMap<&str, &NowPlaying> = if tracking_paused {
            BTreeMap::new()
        } else {
            sessions
                .iter()
                .filter(|s| s.status == Status::Playing && privacy.allows(s))
                .map(|s| (s.app_id.as_str(), s))
                .collect()
        };
        let ids: Vec<String> = self.open.keys().cloned().collect();
        for id in ids {
            let keep = playing.get(id.as_str()).is_some_and(|np| same_track(np, &self.open[&id].np));
            if keep {
                continue;
            }
            let o = self.open.remove(&id).expect("open play");
            let reason = if tracking_paused {
                "tracking_paused"
            } else if !privacy.enabled {
                "off"
            } else {
                match sessions.iter().find(|s| s.app_id == id) {
                    None => "closed",
                    Some(s) if s.status == Status::Paused => "paused",
                    Some(s) if s.status == Status::Playing && !same_track(s, &o.np) => "changed",
                    Some(s) if s.status == Status::Playing => "denylisted",
                    Some(_) => "stopped",
                }
            };
            self.close(&o, now, reason, &mut out);
        }
        for (id, np) in playing {
            self.open.entry(id.to_string()).or_insert_with(|| Open {
                np: np.clone(),
                start: now,
            });
        }
        out
    }

    /// The heartbeat between events: only the sleep guard and the day boundary.
    pub fn tick(&mut self, now: DateTime<Utc>) -> Vec<Play> {
        let mut out = Vec::new();
        if let Some(seen) = self.last_seen {
            if now - seen > self.gap || now < seen {
                for o in std::mem::take(&mut self.open).values() {
                    self.close(o, seen, "gap", &mut out);
                }
            }
        }
        self.last_seen = Some(now);
        // a play still running at a day boundary: write the finished day now
        let keys: Vec<String> = self.open.keys().cloned().collect();
        for k in keys {
            let o = self.open[&k].clone();
            let b = next_boundary(self.tz, self.day_start, o.start);
            if b <= now {
                self.close(&o, b, "day_boundary", &mut out);
                self.open.get_mut(&k).expect("open").start = b;
            }
        }
        out
    }

    /// Collector stopping: close everything at `now`.
    pub fn finish(&mut self, now: DateTime<Utc>) -> Vec<Play> {
        let mut out = Vec::new();
        for o in std::mem::take(&mut self.open).values() {
            self.close(o, now, "stop", &mut out);
        }
        out
    }
}

pub fn media_dir(spool: &Path) -> PathBuf {
    spool.join("media")
}

/// Append plays to `spool/media/<story_date>.jsonl`.
pub fn write(spool: &Path, plays: &[Play]) -> std::io::Result<usize> {
    if plays.is_empty() {
        return Ok(0);
    }
    let dir = media_dir(spool);
    crate::paths::create_dir_in_home(spool.parent().unwrap_or(spool), &dir)?;
    let mut by_day: BTreeMap<&str, String> = BTreeMap::new();
    for p in plays {
        let buf = by_day.entry(p.story_date.as_str()).or_default();
        buf.push_str(&serde_json::to_string(p).expect("play serializes"));
        buf.push('\n');
    }
    for (day, text) in by_day {
        let mut f = OpenOptions::new()
            .create(true)
            .append(true)
            .open(dir.join(format!("{day}.jsonl")))?;
        f.write_all(text.as_bytes())?;
        f.sync_data()?;
    }
    Ok(plays.len())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn t(s: &str) -> DateTime<Utc> {
        s.parse().unwrap()
    }

    fn np(app: &str, title: &str, artist: &str, st: Status) -> NowPlaying {
        NowPlaying {
            app_id: app.into(),
            title: title.into(),
            artist: artist.into(),
            album: String::new(),
            status: st,
            kind: Some("music".into()),
        }
    }

    fn tracker() -> Tracker {
        let mut tr = Tracker::new("win-1", Tz::parse("+07:00").unwrap(), DayStart::parse("04:00").unwrap());
        tr.gap = Duration::minutes(10); // the tests skip most heartbeats
        tr
    }

    fn on() -> Privacy {
        Privacy {
            enabled: true,
            ..Default::default()
        }
    }

    #[test]
    fn friendly_names() {
        assert_eq!(app_name("Spotify.exe"), ("Spotify".into(), "Spotify.exe".into()));
        assert_eq!(app_name("Chrome"), ("Chrome".into(), "chrome.exe".into()));
        assert_eq!(app_name("MSEdge"), ("Edge".into(), "msedge.exe".into()));
        assert_eq!(app_name("308046B0AF4A39CB").0, "Firefox");
        assert_eq!(app_name("AppleInc.AppleMusicWin_nzyj5cx40ttqa!App").0, "Apple Music");
        assert_eq!(app_name("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic").0, "Media Player");
        assert_eq!(app_name("Chrome._crx_cinhimbnkkaeohfgghhklpknlkffjgod").0, "YouTube Music");
        assert_eq!(app_name("VideoLAN.VLC").0, "VLC");
        assert_eq!(app_name("C:\\Tools\\mpv.exe"), ("Mpv".into(), "mpv.exe".into()));
        assert_eq!(app_name("Contoso.Player_abc!App"), ("Player".into(), "Player.exe".into()));
    }

    #[test]
    fn play_pause_change_close() {
        let mut tr = tracker();
        let p = on();
        let a = np("Spotify.exe", "Song A", "Band", Status::Playing);
        assert!(tr
            .observe(t("2026-11-27T02:00:00Z"), std::slice::from_ref(&a), &p, false)
            .is_empty());
        // paused: one play of 3 minutes
        let mut paused = a.clone();
        paused.status = Status::Paused;
        let out = tr.observe(t("2026-11-27T02:03:00Z"), &[paused], &p, false);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].end_reason, "paused");
        assert_eq!(out[0].start_utc, "2026-11-27T02:00:00Z");
        assert_eq!(out[0].end_utc, "2026-11-27T02:03:00Z");
        assert_eq!(out[0].app, "Spotify");
        assert_eq!(out[0].source, "media");
        assert_eq!(out[0].story_date, "2026-11-27");
        // resumed, then the next track
        tr.observe(t("2026-11-27T02:04:00Z"), std::slice::from_ref(&a), &p, false);
        let b = np("Spotify.exe", "Song B", "Band", Status::Playing);
        let out = tr.observe(t("2026-11-27T02:05:00Z"), &[b], &p, false);
        assert_eq!(out[0].end_reason, "changed");
        assert_eq!(out[0].title, "Song A");
        // the session disappears
        let out = tr.observe(t("2026-11-27T02:06:00Z"), &[], &p, false);
        assert_eq!((out[0].title.as_str(), out[0].end_reason.as_str()), ("Song B", "closed"));
        assert_eq!(tr.open_count(), 0);
    }

    #[test]
    fn two_players_at_once_and_stop() {
        let mut tr = tracker();
        let p = on();
        let a = np("Spotify.exe", "Song A", "Band", Status::Playing);
        let v = np("Chrome", "Talk", "Channel", Status::Playing);
        tr.observe(t("2026-11-27T02:00:00Z"), &[a.clone(), v.clone()], &p, false);
        assert_eq!(tr.open_count(), 2);
        let out = tr.finish(t("2026-11-27T02:10:00Z"));
        assert_eq!(out.len(), 2);
        assert!(out.iter().all(|x| x.end_reason == "stop"));
    }

    #[test]
    fn privacy_pause_off_and_denylist() {
        let mut tr = tracker();
        let a = np("Chrome", "Secret project demo", "Me", Status::Playing);
        let deny = Privacy {
            enabled: true,
            denylist_apps: vec!["chrome.exe".into()],
            denylist_title_patterns: vec![],
        };
        tr.observe(t("2026-11-27T02:00:00Z"), std::slice::from_ref(&a), &deny, false);
        assert_eq!(tr.open_count(), 0, "denylisted app is never recorded");
        let titles = Privacy {
            enabled: true,
            denylist_apps: vec![],
            denylist_title_patterns: vec!["*secret*".into()],
        };
        tr.observe(t("2026-11-27T02:00:10Z"), std::slice::from_ref(&a), &titles, false);
        assert_eq!(tr.open_count(), 0, "denylisted title is never recorded");
        let off = Privacy::default();
        tr.observe(t("2026-11-27T02:00:20Z"), std::slice::from_ref(&a), &off, false);
        assert_eq!(tr.open_count(), 0, "[music] pc = false records nothing");
        // PipeStory paused while playing: the play ends at the pause
        let p = on();
        tr.observe(t("2026-11-27T02:01:00Z"), std::slice::from_ref(&a), &p, false);
        let out = tr.observe(t("2026-11-27T02:02:00Z"), std::slice::from_ref(&a), &p, true);
        assert_eq!(out[0].end_reason, "tracking_paused");
        assert_eq!(tr.open_count(), 0);
        // empty title (an ad, a loading page): nothing
        tr.observe(t("2026-11-27T02:03:00Z"), &[np("Chrome", "  ", "", Status::Playing)], &p, false);
        assert_eq!(tr.open_count(), 0);
    }

    #[test]
    fn sleep_gap_and_day_boundary() {
        let mut tr = tracker();
        let p = on();
        let a = np("Spotify.exe", "Night", "Band", Status::Playing);
        // 03:50 local (+07:00) = 20:50Z the day before; day starts 04:00 local = 21:00Z
        tr.observe(t("2026-11-26T20:59:00Z"), std::slice::from_ref(&a), &p, false);
        assert!(tr.tick(t("2026-11-26T20:59:30Z")).is_empty());
        let out = tr.tick(t("2026-11-26T21:00:30Z"));
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].story_date, "2026-11-26");
        assert_eq!(out[0].end_utc, "2026-11-26T21:00:00Z");
        assert_eq!(out[0].end_reason, "day_boundary");
        let out = tr.finish(t("2026-11-26T21:01:00Z"));
        assert_eq!(out[0].story_date, "2026-11-27");
        // sleep: no heartbeat for an hour
        tr.observe(t("2026-11-27T02:00:00Z"), std::slice::from_ref(&a), &p, false);
        tr.tick(t("2026-11-27T02:00:30Z"));
        let out = tr.tick(t("2026-11-27T03:00:00Z"));
        assert_eq!(out[0].end_utc, "2026-11-27T02:00:30Z");
        assert_eq!(out[0].end_reason, "gap");
    }

    #[test]
    fn spool_lines() {
        let dir = std::env::temp_dir().join(format!("pipestory-media-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut tr = tracker();
        let p = on();
        let mut a = np("Spotify.exe", "Song\u{0007} \"A\"", "Band", Status::Playing);
        a.album = "LP".into();
        tr.observe(t("2026-11-27T02:00:00Z"), &[a], &p, false);
        let plays = tr.finish(t("2026-11-27T02:04:00Z"));
        assert_eq!(write(&dir, &plays).unwrap(), 1);
        let text = fs::read_to_string(dir.join("media").join("2026-11-27.jsonl")).unwrap();
        let back: Play = serde_json::from_str(text.trim()).unwrap();
        assert_eq!(back.title, "Song \"A\"");
        assert_eq!(back.album.as_deref(), Some("LP"));
        assert_eq!(back.device_id, "win-1");
        fs::remove_dir_all(&dir).unwrap();
    }
}
