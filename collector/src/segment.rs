//! Segment builder: turns 5-second polls into change-only segments.
//!
//! Rules (PRD §5.1, DATA_MODEL §6):
//! * A segment is emitted only when app, title or state changes.
//! * A wall-clock gap over `gap_threshold` between polls, or a suspend event,
//!   closes the open segment at the last poll (sleep never inflates a segment).
//! * Segments never cross a story-day boundary: they are split there, so each
//!   segment belongs to exactly one `story_date` and one spool file.
//! * Entering idle is back-dated to when input actually stopped (now minus the
//!   idle time), bounded by the start of the open segment.

use chrono::{DateTime, Duration, NaiveDate, Utc};
use serde::{Deserialize, Serialize};

use crate::config::Settings;
use crate::patterns::{app_matches, title_matches};
use crate::timeutil::{next_boundary, story_date, DayStart, Tz};

pub const REDACTED: &str = "[redacted]";

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum State {
    Active,
    Idle,
    Passive,
    Locked,
    Paused,
}

/// One raw poll from the platform layer.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Sample {
    /// Executable file name of the foreground app (after UWP resolution).
    pub exe: Option<String>,
    pub title: Option<String>,
    /// Full path of the executable (for the app icon on snapshot cards), when known.
    pub exe_path: Option<String>,
    /// Seconds since last keyboard/mouse input.
    pub idle_secs: u64,
    pub locked: bool,
}

/// What a poll means after classification and capture-time privacy.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Observation {
    pub app_key: Option<String>,
    pub window_title: Option<String>,
    pub state: State,
}

/// Classify a sample. Returns `None` when the app is denylisted: such time is
/// never stored.
pub fn classify(sample: &Sample, settings: &Settings, paused: bool) -> Option<Observation> {
    let cfg = &settings.raw;
    if paused {
        return Some(Observation {
            app_key: None,
            window_title: None,
            state: State::Paused,
        });
    }
    if sample.locked {
        return Some(Observation {
            app_key: None,
            window_title: None,
            state: State::Locked,
        });
    }
    let exe = sample.exe.clone();
    if let Some(e) = &exe {
        if app_matches(&cfg.denylist_apps, e) {
            return None;
        }
    }
    let raw_title = sample.title.clone().unwrap_or_default();
    let passive = exe.as_deref().map(|e| app_matches(&cfg.passive_apps, e)).unwrap_or(false)
        || title_matches(&cfg.passive_title_patterns, &raw_title);
    let title = if raw_title.is_empty() {
        None
    } else if title_matches(&cfg.denylist_title_patterns, &raw_title) {
        Some(REDACTED.to_string())
    } else {
        Some(raw_title)
    };
    let state = if passive {
        State::Passive
    } else if sample.idle_secs >= cfg.idle_threshold_seconds {
        State::Idle
    } else {
        State::Active
    };
    Some(Observation {
        app_key: exe,
        window_title: title,
        state,
    })
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EndReason {
    /// App, title or state changed.
    Change,
    /// Poll gap over the threshold (sleep, hang, clock jump).
    Gap,
    /// Suspend notification.
    Suspend,
    /// Split at the story-day boundary.
    DayBoundary,
    /// Collector stopped cleanly.
    Stop,
    /// Recovered from the checkpoint after an unclean exit.
    Recovered,
}

/// A closed segment, exactly one line of the spool.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Segment {
    pub v: u32,
    pub device_id: String,
    pub source: String,
    pub start_utc: String,
    pub end_utc: String,
    pub app_key: Option<String>,
    pub window_title: Option<String>,
    pub state: State,
    pub story_date: String,
    pub end_reason: EndReason,
}

/// The segment still being extended. Checkpointed to disk every flush so a
/// crash loses at most one flush interval.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OpenSegment {
    pub obs: Observation,
    pub start: DateTime<Utc>,
    pub last_poll: DateTime<Utc>,
}

pub struct Builder {
    pub device_id: String,
    pub tz: Tz,
    pub day_start: DayStart,
    pub gap_threshold: Duration,
    pub open: Option<OpenSegment>,
}

impl Builder {
    pub fn new(device_id: &str, settings: &Settings) -> Builder {
        Builder {
            device_id: device_id.to_string(),
            tz: settings.tz,
            day_start: settings.day_start,
            gap_threshold: Duration::seconds(15),
            open: None,
        }
    }

    pub fn story_date(&self, t: DateTime<Utc>) -> NaiveDate {
        story_date(self.tz, self.day_start, t)
    }

    fn close(&self, open: &OpenSegment, end: DateTime<Utc>, reason: EndReason, out: &mut Vec<Segment>) {
        if end <= open.start {
            return; // zero-length: nothing to record
        }
        out.push(Segment {
            v: 1,
            device_id: self.device_id.clone(),
            source: "windows".into(),
            start_utc: crate::timeutil::fmt_utc(open.start),
            end_utc: crate::timeutil::fmt_utc(end),
            app_key: open.obs.app_key.clone(),
            window_title: open.obs.window_title.clone(),
            state: open.obs.state,
            story_date: self.story_date(open.start).format("%Y-%m-%d").to_string(),
            end_reason: reason,
        });
    }

    /// Feed one poll taken at `now`. `obs` is `None` for denylisted apps.
    /// `idle_secs` is used to back-date the start of idle. `suspended` is true if
    /// a suspend event was seen since the previous poll.
    pub fn poll(&mut self, now: DateTime<Utc>, obs: Option<Observation>, idle_secs: u64, suspended: bool) -> Vec<Segment> {
        let mut out = Vec::new();

        // 1. Sleep/wake guard.
        if let Some(open) = self.open.take() {
            let gap = now - open.last_poll;
            if suspended || gap > self.gap_threshold || gap < Duration::zero() {
                let reason = if suspended { EndReason::Suspend } else { EndReason::Gap };
                self.close(&open, open.last_poll, reason, &mut out);
            } else {
                self.open = Some(open);
            }
        }

        // 2. Day boundary split.
        if let Some(open) = self.open.take() {
            let boundary = next_boundary(self.tz, self.day_start, open.start);
            if now >= boundary {
                self.close(&open, boundary, EndReason::DayBoundary, &mut out);
                self.open = Some(OpenSegment {
                    obs: open.obs,
                    start: boundary,
                    last_poll: boundary,
                });
            } else {
                self.open = Some(open);
            }
        }

        // 3. Change detection.
        match (self.open.take(), obs) {
            (Some(mut open), Some(obs)) if open.obs == obs => {
                open.last_poll = now;
                self.open = Some(open);
            }
            (Some(open), Some(obs)) => {
                let mut at = now;
                if obs.state == State::Idle && open.obs.state != State::Idle {
                    let idle_from = now - Duration::seconds(idle_secs as i64);
                    at = idle_from.max(open.start).min(now);
                }
                self.close(&open, at, EndReason::Change, &mut out);
                self.open = Some(OpenSegment {
                    obs,
                    start: at,
                    last_poll: now,
                });
            }
            (Some(open), None) => {
                self.close(&open, now, EndReason::Change, &mut out);
            }
            (None, Some(obs)) => {
                self.open = Some(OpenSegment {
                    obs,
                    start: now,
                    last_poll: now,
                });
            }
            (None, None) => {}
        }
        out
    }

    /// Close the open segment because the collector is stopping. If the last poll
    /// is stale (e.g. stop right after waking), close at the last poll instead.
    pub fn finish(&mut self, now: DateTime<Utc>, reason: EndReason) -> Vec<Segment> {
        let mut out = Vec::new();
        if let Some(open) = self.open.take() {
            let end = if now - open.last_poll > self.gap_threshold || now < open.last_poll {
                open.last_poll
            } else {
                now
            };
            let boundary = next_boundary(self.tz, self.day_start, open.start);
            if end > boundary {
                self.close(&open, boundary, EndReason::DayBoundary, &mut out);
                let rest = OpenSegment {
                    obs: open.obs.clone(),
                    start: boundary,
                    last_poll: end,
                };
                self.close(&rest, end, reason, &mut out);
            } else {
                self.close(&open, end, reason, &mut out);
            }
        }
        out
    }

    /// Turn a checkpoint left by a crashed run into a closed segment ending at
    /// its last poll.
    pub fn recover(&self, cp: &OpenSegment) -> Vec<Segment> {
        let mut out = Vec::new();
        let boundary = next_boundary(self.tz, self.day_start, cp.start);
        if cp.last_poll > boundary {
            self.close(cp, boundary, EndReason::DayBoundary, &mut out);
            let rest = OpenSegment {
                obs: cp.obs.clone(),
                start: boundary,
                last_poll: cp.last_poll,
            };
            self.close(&rest, cp.last_poll, EndReason::Recovered, &mut out);
        } else {
            self.close(cp, cp.last_poll, EndReason::Recovered, &mut out);
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;

    fn settings(extra: &str) -> Settings {
        Config::parse(&format!("timezone = \"+07:00\"\n{extra}"))
            .unwrap()
            .settings()
            .unwrap()
    }
    fn t0() -> DateTime<Utc> {
        // 09:00 Jakarta, story day 2026-11-27
        DateTime::parse_from_rfc3339("2026-11-27T02:00:00Z").unwrap().with_timezone(&Utc)
    }
    fn s(n: i64) -> Duration {
        Duration::seconds(n)
    }
    fn active(app: &str, title: &str) -> Option<Observation> {
        Some(Observation {
            app_key: Some(app.into()),
            window_title: Some(title.into()),
            state: State::Active,
        })
    }
    fn sample(exe: &str, title: &str, idle: u64) -> Sample {
        Sample {
            exe: Some(exe.into()),
            title: Some(title.into()),
            exe_path: None,
            idle_secs: idle,
            locked: false,
        }
    }

    #[test]
    fn emits_only_on_change() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        let mut all = vec![];
        for i in 0..12 {
            all.extend(b.poll(t0() + s(5 * i), active("Code.exe", "main.rs"), 0, false));
        }
        assert!(all.is_empty(), "no change, nothing emitted");
        all.extend(b.poll(t0() + s(60), active("chrome.exe", "Docs"), 0, false));
        assert_eq!(all.len(), 1);
        assert_eq!(all[0].start_utc, "2026-11-27T02:00:00Z");
        assert_eq!(all[0].end_utc, "2026-11-27T02:01:00Z");
        assert_eq!(all[0].app_key.as_deref(), Some("Code.exe"));
        assert_eq!(all[0].end_reason, EndReason::Change);
        assert_eq!(all[0].story_date, "2026-11-27");
        assert_eq!(all[0].source, "windows");
        // title change is a change too
        let out = b.poll(t0() + s(65), active("chrome.exe", "Mail"), 0, false);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].window_title.as_deref(), Some("Docs"));
    }

    #[test]
    fn gap_closes_at_last_poll() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        b.poll(t0(), active("Code.exe", "a"), 0, false);
        b.poll(t0() + s(5), active("Code.exe", "a"), 0, false);
        b.poll(t0() + s(10), active("Code.exe", "a"), 0, false);
        // 7 hours of sleep, same window after wake
        let wake = t0() + s(10) + Duration::hours(7);
        let out = b.poll(wake, active("Code.exe", "a"), 0, false);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].end_utc, "2026-11-27T02:00:10Z");
        assert_eq!(out[0].end_reason, EndReason::Gap);
        // the new segment starts at wake, not before
        let out = b.finish(wake + s(5), EndReason::Stop);
        assert_eq!(out[0].start_utc, crate::timeutil::fmt_utc(wake));
    }

    #[test]
    fn small_jitter_is_not_a_gap() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        b.poll(t0(), active("Code.exe", "a"), 0, false);
        assert!(b.poll(t0() + s(15), active("Code.exe", "a"), 0, false).is_empty());
        assert!(!b.poll(t0() + s(31), active("Code.exe", "a"), 0, false).is_empty());
    }

    #[test]
    fn suspend_event_closes_even_without_gap() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        b.poll(t0(), active("Code.exe", "a"), 0, false);
        b.poll(t0() + s(5), active("Code.exe", "a"), 0, false);
        let out = b.poll(t0() + s(10), active("Code.exe", "a"), 0, true);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].end_reason, EndReason::Suspend);
        assert_eq!(out[0].end_utc, "2026-11-27T02:00:05Z");
    }

    #[test]
    fn backwards_clock_is_treated_as_gap() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        b.poll(t0(), active("Code.exe", "a"), 0, false);
        b.poll(t0() + s(5), active("Code.exe", "a"), 0, false);
        let out = b.poll(t0() - s(100), active("Code.exe", "a"), 0, false);
        assert_eq!(out[0].end_reason, EndReason::Gap);
    }

    #[test]
    fn splits_at_day_boundary() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        // 03:59:50 Jakarta on the 28th = 20:59:50 UTC on the 27th
        let start = DateTime::parse_from_rfc3339("2026-11-27T20:59:50Z").unwrap().with_timezone(&Utc);
        b.poll(start, active("Code.exe", "a"), 0, false);
        b.poll(start + s(5), active("Code.exe", "a"), 0, false);
        let out = b.poll(start + s(10), active("Code.exe", "a"), 0, false);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].end_utc, "2026-11-27T21:00:00Z");
        assert_eq!(out[0].story_date, "2026-11-27");
        assert_eq!(out[0].end_reason, EndReason::DayBoundary);
        let out = b.finish(start + s(20), EndReason::Stop);
        assert_eq!(out[0].start_utc, "2026-11-27T21:00:00Z");
        assert_eq!(out[0].end_utc, "2026-11-27T21:00:10Z");
        assert_eq!(out[0].story_date, "2026-11-28");
    }

    #[test]
    fn idle_is_backdated() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        b.poll(t0(), active("Code.exe", "a"), 0, false);
        for i in 1..=80 {
            b.poll(t0() + s(5 * i), active("Code.exe", "a"), (5 * i - 100).max(0) as u64, false);
        }
        // at t0+405 input has been idle for 305 s: idle since t0+100
        let idle = classify(&sample("Code.exe", "a", 305), &st, false);
        assert_eq!(idle.as_ref().unwrap().state, State::Idle);
        let out = b.poll(t0() + s(405), idle, 305, false);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].end_utc, "2026-11-27T02:01:40Z");
        let out = b.poll(t0() + s(410), active("Code.exe", "a"), 0, false);
        assert_eq!(out[0].state, State::Idle);
        assert_eq!(out[0].start_utc, "2026-11-27T02:01:40Z");
    }

    #[test]
    fn classify_states_and_privacy() {
        let st = settings(
            r#"denylist_apps = ["KeePass*.exe"]
denylist_title_patterns = ["bank"]
passive_apps = ["vlc.exe"]
passive_title_patterns = ["YouTube"]"#,
        );
        assert_eq!(classify(&sample("KeePassXC.exe", "db", 0), &st, false), None);
        let o = classify(&sample("chrome.exe", "My Bank - Google Chrome", 0), &st, false).unwrap();
        assert_eq!(o.window_title.as_deref(), Some(REDACTED));
        assert_eq!(o.state, State::Active);
        assert_eq!(
            classify(&sample("vlc.exe", "movie", 900), &st, false).unwrap().state,
            State::Passive
        );
        assert_eq!(
            classify(&sample("chrome.exe", "lofi - YouTube", 0), &st, false).unwrap().state,
            State::Passive
        );
        assert_eq!(classify(&sample("Code.exe", "x", 300), &st, false).unwrap().state, State::Idle);
        assert_eq!(classify(&sample("Code.exe", "x", 299), &st, false).unwrap().state, State::Active);
        let locked = Sample {
            locked: true,
            ..sample("LockApp.exe", "", 0)
        };
        let o = classify(&locked, &st, false).unwrap();
        assert_eq!(o.state, State::Locked);
        assert_eq!(o.app_key, None);
        let o = classify(&sample("Code.exe", "x", 0), &st, true).unwrap();
        assert_eq!(o.state, State::Paused);
        assert_eq!(o.window_title, None);
        // denylisted app is dropped even if a passive title matches
        assert_eq!(classify(&sample("KeePassXC.exe", "YouTube", 0), &st, false), None);
    }

    #[test]
    fn denylisted_app_drops_time() {
        let st = settings(r#"denylist_apps = ["secret.exe"]"#);
        let mut b = Builder::new("dev1", &st);
        let poll = |b: &mut Builder, t: i64, exe: &str| {
            let o = classify(&sample(exe, "t", 0), &st, false);
            b.poll(t0() + s(t), o, 0, false)
        };
        poll(&mut b, 0, "Code.exe");
        let out = poll(&mut b, 5, "secret.exe");
        assert_eq!(out.len(), 1);
        assert!(poll(&mut b, 10, "secret.exe").is_empty());
        assert!(poll(&mut b, 15, "Code.exe").is_empty());
        let out = b.finish(t0() + s(20), EndReason::Stop);
        assert_eq!(out[0].start_utc, "2026-11-27T02:00:15Z");
    }

    #[test]
    fn finish_and_recover() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        b.poll(t0(), active("Code.exe", "a"), 0, false);
        b.poll(t0() + s(5), active("Code.exe", "a"), 0, false);
        let cp = b.open.clone().unwrap();
        let rec = b.recover(&cp);
        assert_eq!(rec.len(), 1);
        assert_eq!(rec[0].end_utc, "2026-11-27T02:00:05Z");
        assert_eq!(rec[0].end_reason, EndReason::Recovered);
        // stale finish closes at last poll
        let out = b.finish(t0() + s(500), EndReason::Stop);
        assert_eq!(out[0].end_utc, "2026-11-27T02:00:05Z");
    }

    #[test]
    fn single_poll_then_gap_emits_nothing() {
        let st = settings("");
        let mut b = Builder::new("dev1", &st);
        b.poll(t0(), active("Code.exe", "a"), 0, false);
        assert!(b.poll(t0() + s(100), active("Code.exe", "a"), 0, false).is_empty());
    }
}
