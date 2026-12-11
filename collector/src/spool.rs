//! Append-only JSONL spool: `<home>/spool/YYYY-MM-DD.jsonl`, one file per
//! story_date, one closed segment per line. The open segment is checkpointed
//! to `spool/open_segment.json` at every flush so a crash loses at most one
//! flush interval.

use std::collections::BTreeMap;
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};

use crate::segment::{OpenSegment, Segment};

pub const CHECKPOINT: &str = "open_segment.json";

pub struct Spool {
    pub dir: PathBuf,
    pending: Vec<Segment>,
    pub written: u64,
}

pub fn to_line(seg: &Segment) -> String {
    serde_json::to_string(seg).expect("segment serializes")
}

impl Spool {
    pub fn new(dir: &Path) -> std::io::Result<Spool> {
        fs::create_dir_all(dir)?;
        Ok(Spool {
            dir: dir.to_path_buf(),
            pending: Vec::new(),
            written: 0,
        })
    }

    /// The data folder (the spool's parent) is not there any more.
    pub fn home_gone(&self) -> bool {
        self.dir.parent().is_some_and(|h| !h.as_os_str().is_empty() && !h.is_dir())
    }

    pub fn push(&mut self, segs: Vec<Segment>) {
        self.pending.extend(segs);
    }

    pub fn pending(&self) -> usize {
        self.pending.len()
    }

    pub fn file_for(&self, story_date: &str) -> PathBuf {
        self.dir.join(format!("{story_date}.jsonl"))
    }

    /// Append pending segments to their day files. On error the segments stay
    /// pending and are retried at the next flush.
    pub fn flush(&mut self) -> std::io::Result<usize> {
        if self.pending.is_empty() {
            return Ok(0);
        }
        // the data folder is gone: keep the segments in memory, write nothing, create nothing
        if self.home_gone() {
            return Err(std::io::Error::new(std::io::ErrorKind::NotFound, "data folder not found"));
        }
        let mut by_day: BTreeMap<String, String> = BTreeMap::new();
        for s in &self.pending {
            let buf = by_day.entry(s.story_date.clone()).or_default();
            buf.push_str(&to_line(s));
            buf.push('\n');
        }
        for (day, text) in &by_day {
            let mut f = OpenOptions::new().create(true).append(true).open(self.file_for(day))?;
            f.write_all(text.as_bytes())?;
            f.sync_data()?;
        }
        let n = self.pending.len();
        self.written += n as u64;
        self.pending.clear();
        Ok(n)
    }

    pub fn save_checkpoint(&self, open: Option<&OpenSegment>) -> std::io::Result<()> {
        if self.home_gone() {
            return Err(std::io::Error::new(std::io::ErrorKind::NotFound, "data folder not found"));
        }
        let path = self.dir.join(CHECKPOINT);
        match open {
            None => match fs::remove_file(&path) {
                Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e),
                _ => Ok(()),
            },
            Some(o) => {
                let tmp = self.dir.join(format!("{CHECKPOINT}.tmp"));
                fs::write(&tmp, serde_json::to_vec(o).unwrap())?;
                fs::rename(&tmp, &path)
            }
        }
    }

    pub fn take_checkpoint(&self) -> Option<OpenSegment> {
        let path = self.dir.join(CHECKPOINT);
        let text = fs::read(&path).ok()?;
        let _ = fs::remove_file(&path);
        serde_json::from_slice(&text).ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::segment::{EndReason, Observation, State};
    use chrono::{DateTime, Utc};

    fn tmpdir(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pipestory-test-{}-{}", name, std::process::id()));
        let _ = fs::remove_dir_all(&d);
        d
    }

    #[test]
    fn a_gone_data_folder_is_never_recreated() {
        let home = tmpdir("gone-home");
        let mut sp = Spool::new(&home.join("spool")).unwrap();
        sp.push(vec![seg("2026-11-27", "2026-11-27T01:00:00Z", Some("a.exe"))]);
        let moved = home.with_extension("renamed");
        let _ = fs::remove_dir_all(&moved);
        fs::rename(&home, &moved).unwrap(); // the folder is renamed under the running collector
        assert!(sp.home_gone());
        assert_eq!(sp.flush().unwrap_err().kind(), std::io::ErrorKind::NotFound);
        assert!(sp.save_checkpoint(None).is_err());
        assert_eq!(sp.pending(), 1, "the segment stays in memory");
        assert!(crate::paths::create_dir_in_home(&home, &home.join("spool").join("media")).is_err());
        assert!(!home.exists(), "nothing was created");
        fs::rename(&moved, &home).unwrap(); // the drive is back: it flushes
        assert_eq!(sp.flush().unwrap(), 1);
        let _ = fs::remove_dir_all(&home);
    }

    fn seg(day: &str, start: &str, app: Option<&str>) -> Segment {
        Segment {
            v: 1,
            device_id: "dev1".into(),
            source: "windows".into(),
            start_utc: start.into(),
            end_utc: "2026-11-27T02:01:00Z".into(),
            app_key: app.map(String::from),
            window_title: Some("main.rs — \"quoted\"".into()),
            state: State::Active,
            story_date: day.into(),
            end_reason: EndReason::Change,
        }
    }

    #[test]
    fn jsonl_format_is_stable() {
        let line = to_line(&seg("2026-11-27", "2026-11-27T02:00:00Z", Some("Code.exe")));
        assert_eq!(
            line,
            r#"{"v":1,"device_id":"dev1","source":"windows","start_utc":"2026-11-27T02:00:00Z","end_utc":"2026-11-27T02:01:00Z","app_key":"Code.exe","window_title":"main.rs — \"quoted\"","state":"active","story_date":"2026-11-27","end_reason":"change"}"#
        );
        let none = to_line(&Segment {
            app_key: None,
            window_title: None,
            state: State::Locked,
            ..seg("d", "s", None)
        });
        assert!(none.contains(r#""app_key":null,"window_title":null,"state":"locked""#));
        let back: Segment = serde_json::from_str(&line).unwrap();
        assert_eq!(back.app_key.as_deref(), Some("Code.exe"));
    }

    #[test]
    fn appends_per_day_files() {
        let dir = tmpdir("append");
        let mut sp = Spool::new(&dir).unwrap();
        sp.push(vec![seg("2026-11-27", "a", Some("x")), seg("2026-11-28", "b", Some("y"))]);
        assert_eq!(sp.flush().unwrap(), 2);
        sp.push(vec![seg("2026-11-27", "c", Some("z"))]);
        sp.flush().unwrap();
        let d27 = fs::read_to_string(dir.join("2026-11-27.jsonl")).unwrap();
        assert_eq!(d27.lines().count(), 2);
        assert!(d27.ends_with('\n'));
        let d28 = fs::read_to_string(dir.join("2026-11-28.jsonl")).unwrap();
        assert_eq!(d28.lines().count(), 1);
        assert_eq!(sp.flush().unwrap(), 0);
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn checkpoint_roundtrip() {
        let dir = tmpdir("cp");
        let sp = Spool::new(&dir).unwrap();
        let t: DateTime<Utc> = "2026-11-27T02:00:00Z".parse().unwrap();
        let open = OpenSegment {
            obs: Observation {
                app_key: Some("Code.exe".into()),
                window_title: None,
                state: State::Active,
            },
            start: t,
            last_poll: t,
        };
        sp.save_checkpoint(Some(&open)).unwrap();
        assert_eq!(sp.take_checkpoint(), Some(open));
        assert_eq!(sp.take_checkpoint(), None, "checkpoint is consumed");
        sp.save_checkpoint(None).unwrap();
        fs::remove_dir_all(&dir).unwrap();
    }
}
