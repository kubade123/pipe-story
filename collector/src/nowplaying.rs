//! Windows "now playing" (0.15 music): `GlobalSystemMediaTransportControlsSessionManager`,
//! the same sessions the volume flyout shows (Spotify, Chrome/Edge tabs with YouTube or
//! YouTube Music, Apple Music, VLC, ...).
//!
//! Event-driven: the manager's `SessionsChanged` and each session's
//! `MediaPropertiesChanged` / `PlaybackInfoChanged` only wake the media thread; the
//! thread then reads every session once (a handful of calls) and hands the snapshot to
//! `media::Tracker`. Between events it wakes every 30 s for the pause switch, the
//! settings file, the day boundary and the sleep guard; it never polls the players.

use std::collections::HashMap;
use std::path::Path;
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender};
use std::time::Duration as StdDuration;

use chrono::{DateTime, SubsecRound, Utc};
use windows::Foundation::{EventRegistrationToken, TypedEventHandler};
use windows::Media::Control::{
    GlobalSystemMediaTransportControlsSession as Session, GlobalSystemMediaTransportControlsSessionManager as Manager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
};
use windows::Media::MediaPlaybackType;

use crate::config::{Config, Settings};
use crate::media::{self, NowPlaying, Privacy, Status, Tracker};
use crate::paths;

/// What wakes the media thread.
pub enum Wake {
    Changed,
    Stop,
}

const HEARTBEAT: StdDuration = StdDuration::from_secs(30);
const SETTLE: StdDuration = StdDuration::from_millis(400);

fn now() -> DateTime<Utc> {
    Utc::now().trunc_subsecs(0)
}

fn status(s: PlaybackStatus) -> Status {
    match s {
        PlaybackStatus::Playing => Status::Playing,
        PlaybackStatus::Paused => Status::Paused,
        PlaybackStatus::Stopped | PlaybackStatus::Closed => Status::Stopped,
        _ => Status::Other,
    }
}

fn read(s: &Session) -> Option<NowPlaying> {
    let app_id = s.SourceAppUserModelId().ok()?.to_string();
    let st = s
        .GetPlaybackInfo()
        .ok()
        .and_then(|i| i.PlaybackStatus().ok())
        .map(status)
        .unwrap_or(Status::Other);
    // properties only matter while something plays (a paused session's title is not read)
    let (mut title, mut artist, mut album, mut kind) = (String::new(), String::new(), String::new(), None);
    if st == Status::Playing {
        if let Some(p) = s.TryGetMediaPropertiesAsync().ok().and_then(|op| op.get().ok()) {
            title = p.Title().map(|h| h.to_string()).unwrap_or_default();
            artist = p.Artist().map(|h| h.to_string()).unwrap_or_default();
            album = p.AlbumTitle().map(|h| h.to_string()).unwrap_or_default();
            kind = p.PlaybackType().ok().and_then(|r| r.Value().ok()).and_then(|t| match t {
                MediaPlaybackType::Music => Some("music".to_string()),
                MediaPlaybackType::Video => Some("video".to_string()),
                _ => None,
            });
        }
    }
    Some(NowPlaying {
        app_id,
        title,
        artist,
        album,
        status: st,
        kind,
    })
}

/// Subscriptions to the sessions open right now (re-done when the list changes).
struct Watched {
    sessions: HashMap<String, (Session, EventRegistrationToken, EventRegistrationToken)>,
}

impl Watched {
    fn sync(&mut self, mgr: &Manager, tx: &Sender<Wake>) -> Vec<Session> {
        let list: Vec<Session> = mgr.GetSessions().map(|v| v.into_iter().collect()).unwrap_or_default();
        let mut seen = HashMap::new();
        for s in &list {
            let Ok(id) = s.SourceAppUserModelId().map(|h| h.to_string()) else {
                continue;
            };
            if let Some(w) = self.sessions.remove(&id) {
                seen.insert(id, w);
                continue;
            }
            let (t1, t2) = (tx.clone(), tx.clone());
            let a = s.MediaPropertiesChanged(&TypedEventHandler::new(move |_, _| {
                let _ = t1.send(Wake::Changed);
                Ok(())
            }));
            let b = s.PlaybackInfoChanged(&TypedEventHandler::new(move |_, _| {
                let _ = t2.send(Wake::Changed);
                Ok(())
            }));
            if let (Ok(a), Ok(b)) = (a, b) {
                seen.insert(id, (s.clone(), a, b));
            }
        }
        for (_, (s, a, b)) in self.sessions.drain() {
            let _ = s.RemoveMediaPropertiesChanged(a);
            let _ = s.RemovePlaybackInfoChanged(b);
        }
        self.sessions = seen;
        list
    }

    fn clear(&mut self) {
        for (_, (s, a, b)) in self.sessions.drain() {
            let _ = s.RemoveMediaPropertiesChanged(a);
            let _ = s.RemovePlaybackInfoChanged(b);
        }
    }
}

fn privacy(cfg: &Config) -> Privacy {
    Privacy {
        enabled: cfg.music.pc,
        denylist_apps: cfg.denylist_apps.clone(),
        denylist_title_patterns: cfg.denylist_title_patterns.clone(),
    }
}

/// The media thread. `log` writes a line to collector.log.
pub fn run(home: &Path, settings: &Settings, device_id: &str, tx: Sender<Wake>, rx: Receiver<Wake>, log: &dyn Fn(&str)) {
    crate::capture::init_winrt();
    let spool = paths::spool_dir(home);
    let mut tracker = Tracker::new(device_id, settings.tz, settings.day_start);
    let mut cfg = settings.raw.clone();
    let mut mtime = std::fs::metadata(paths::config_path(home)).and_then(|m| m.modified()).ok();
    let mgr = match Manager::RequestAsync().and_then(|op| op.get()) {
        Ok(m) => Some(m),
        Err(e) => {
            log(&format!(
                "music: Windows media sessions not available ({e}); no soundtrack from this PC"
            ));
            None
        }
    };
    let mut watched = Watched { sessions: HashMap::new() };
    let mgr_token = mgr.as_ref().and_then(|m| {
        let t = tx.clone();
        m.SessionsChanged(&TypedEventHandler::new(move |_, _| {
            let _ = t.send(Wake::Changed);
            Ok(())
        }))
        .ok()
    });
    let write = |plays: Vec<media::Play>| {
        if let Err(e) = media::write(&spool, &plays) {
            log(&format!("ERROR music: cannot write the media spool: {e}"));
        }
    };
    let snapshot = |watched: &mut Watched, cfg: &Config| -> Vec<NowPlaying> {
        match (&mgr, cfg.music.pc) {
            (Some(m), true) => watched.sync(m, &tx).iter().filter_map(read).collect(),
            _ => {
                watched.clear();
                Vec::new()
            }
        }
    };
    if cfg.music.pc {
        log("music: reading what plays on this PC");
    }
    let mut dirty = true;
    let mut was_paused = paths::is_paused(home, Utc::now());
    loop {
        if dirty {
            dirty = false;
            let s = snapshot(&mut watched, &cfg);
            write(tracker.observe(now(), &s, &privacy(&cfg), paths::is_paused(home, Utc::now())));
        }
        match rx.recv_timeout(HEARTBEAT) {
            Ok(Wake::Stop) | Err(RecvTimeoutError::Disconnected) => break,
            Ok(Wake::Changed) => {
                // a track change fires several events at once: read once they settle
                std::thread::sleep(SETTLE);
                while let Ok(w) = rx.try_recv() {
                    if let Wake::Stop = w {
                        write(tracker.finish(now()));
                        watched.clear();
                        return;
                    }
                }
                dirty = true;
            }
            Err(RecvTimeoutError::Timeout) => {
                write(tracker.tick(now()));
                // pause switch or settings changed: read again (closes or opens plays)
                let m = std::fs::metadata(paths::config_path(home)).and_then(|m| m.modified()).ok();
                if m != mtime {
                    mtime = m;
                    if let Ok(c) = Config::load(&paths::config_path(home)) {
                        if c.music.pc != cfg.music.pc {
                            log(&format!("music {}", if c.music.pc { "on" } else { "off" }));
                        }
                        cfg = c;
                        dirty = true;
                    }
                }
                let paused = paths::is_paused(home, Utc::now());
                if paused != was_paused {
                    was_paused = paused;
                    dirty = true;
                }
            }
        }
    }
    write(tracker.finish(now()));
    watched.clear();
    if let (Some(m), Some(t)) = (&mgr, mgr_token) {
        let _ = m.RemoveSessionsChanged(t);
    }
}
