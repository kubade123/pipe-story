//! The relay's own thread (docs/RELAY.md §9): a cycle every 2 minutes while the relay is
//! on, at once after "Sync now" / "Back up now" or when an episode build or a stats export
//! changed what phones read, and backoff after errors. Never runs on the UI thread; the
//! app's commands only read the state file and wake this thread.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, SystemTime};

use super::super::store::now_ms;
use super::super::{pause, Hooks, Shared};
use super::backend::{Backend, BackendError, ErrorKind, FolderBackend};
use super::{crypto, cycle, google, settings, BackupWhen, CycleOpts, Report, State};

/// Copies the database files while no build writes to them (see `backup::DbCopy`).
pub type DbCopyFn = dyn Fn(&Path) -> Vec<(String, PathBuf)> + Send + Sync;

/// Told about every cycle's outcome.
pub type OnCycle = dyn Fn(&Path, &Result<Report, BackendError>) + Send + Sync;

/// What the desktop app plugs in.
pub struct Env {
    pub home: Box<dyn Fn() -> PathBuf + Send + Sync>,
    /// `(option_env!("GOOGLE_OAUTH_CLIENT_ID"), option_env!("GOOGLE_OAUTH_CLIENT_SECRET"))`
    pub built_in_client: (Option<&'static str>, Option<&'static str>),
    pub hooks: Option<Arc<Hooks>>,
    pub db_copy: Option<Box<DbCopyFn>>,
    /// Called after every cycle (the app tells the UI: conflicts on the Jobs page).
    pub on_cycle: Box<OnCycle>,
}

#[derive(Default)]
struct Wake {
    now: bool,
    backup: bool,
    /// settings changed: build the backend again
    reset: bool,
}

struct Inner {
    env: Env,
    wake: Mutex<Wake>,
    cv: Condvar,
    stop: AtomicBool,
    busy: AtomicBool,
}

pub struct Service {
    inner: Arc<Inner>,
    thread: Mutex<Option<JoinHandle<()>>>,
}

/// The backend the settings name. Google needs a client and a sign-in.
pub fn make_backend(
    home: &Path,
    built_in: (Option<&str>, Option<&str>),
) -> Result<Box<dyn Backend>, BackendError> {
    let s = settings(home);
    match s["backend"].as_str() {
        Some("folder") => {
            let f = s["folder"].as_str().unwrap_or("").trim();
            if f.is_empty() {
                return Err(BackendError::new(
                    ErrorKind::Other,
                    "Choose a relay folder first",
                ));
            }
            Ok(Box::new(FolderBackend::new(f)))
        }
        _ => {
            let client = google::client(home, built_in).ok_or_else(|| {
                BackendError::new(
                    ErrorKind::Other,
                    "Google sign-in isn't set up in this build",
                )
            })?;
            if !google::has_scope(home, google::SCOPE_DRIVE_APPDATA) {
                return Err(BackendError::new(
                    ErrorKind::Auth,
                    "Not connected to Google",
                ));
            }
            let t = Arc::new(google::Tokens::new(
                home,
                client,
                google::Endpoints::default(),
            ));
            Ok(Box::new(super::gdrive::Drive::new(
                t,
                "https://www.googleapis.com",
            )))
        }
    }
}

fn mtime(p: &Path) -> Option<SystemTime> {
    std::fs::metadata(p).and_then(|m| m.modified()).ok()
}

/// What phones read changed on disk (an episode build, a stats export, a pause from the tray).
fn marks(home: &Path) -> Vec<Option<SystemTime>> {
    [
        home.join("episodes").join("index.json"),
        home.join("stats").join("phone").join("index.json"),
        home.join("todos.json"),
        home.join("bets_view.json"),
        pause::pc_path(home),
        pause::phone_path(home),
    ]
    .iter()
    .map(|p| mtime(p))
    .collect()
}

impl Service {
    pub fn start(env: Env) -> Service {
        let inner = Arc::new(Inner {
            env,
            wake: Mutex::new(Wake::default()),
            cv: Condvar::new(),
            stop: AtomicBool::new(false),
            busy: AtomicBool::new(false),
        });
        let i = inner.clone();
        let thread = std::thread::Builder::new()
            .name("pipestory-relay".into())
            .spawn(move || run(i))
            .ok();
        Service {
            inner,
            thread: Mutex::new(thread),
        }
    }

    fn poke(&self, f: impl FnOnce(&mut Wake)) {
        if let Ok(mut w) = self.inner.wake.lock() {
            f(&mut w);
        }
        self.inner.cv.notify_all();
    }

    pub fn sync_now(&self) {
        self.poke(|w| w.now = true);
    }

    pub fn backup_now(&self) {
        self.poke(|w| {
            w.now = true;
            w.backup = true
        });
    }

    /// Settings changed (relay on/off, backend, sign-in).
    pub fn reset(&self) {
        self.poke(|w| {
            w.now = true;
            w.reset = true
        });
    }

    pub fn busy(&self) -> bool {
        self.inner.busy.load(Ordering::SeqCst)
    }

    pub fn stop(&self) {
        self.inner.stop.store(true, Ordering::SeqCst);
        self.inner.cv.notify_all();
        if let Some(t) = self.thread.lock().ok().and_then(|mut t| t.take()) {
            let _ = t.join();
        }
    }
}

fn run(inner: Arc<Inner>) {
    let env = &inner.env;
    let mut backend: Option<(PathBuf, Box<dyn Backend>)> = None;
    let mut seen: Vec<Option<SystemTime>> = Vec::new();
    let mut next_at = 0u64;
    loop {
        let (now_asked, backup_asked) = {
            let Ok(mut w) = inner.wake.lock() else { return };
            if !w.now && !inner.stop.load(Ordering::SeqCst) {
                let wait = next_at.saturating_sub(now_ms()).clamp(1, 10_000);
                w = match inner.cv.wait_timeout(w, Duration::from_millis(wait)) {
                    Ok((w, _)) => w,
                    Err(_) => return,
                };
            }
            if w.reset {
                backend = None;
                w.reset = false;
            }
            let r = (w.now, w.backup);
            w.now = false;
            w.backup = false;
            r
        };
        if inner.stop.load(Ordering::SeqCst) {
            return;
        }
        let home = (env.home)();
        if !super::enabled(&home) {
            next_at = now_ms() + 60_000;
            continue;
        }
        let m = marks(&home);
        let changed = !seen.is_empty() && m != seen;
        if !(now_asked || changed || now_ms() >= next_at) {
            continue;
        }
        seen = m;
        if backend.as_ref().is_none_or(|(h, _)| *h != home) {
            match make_backend(&home, env.built_in_client) {
                Ok(b) => backend = Some((home.clone(), b)),
                Err(e) => {
                    let mut st = State::load(&home);
                    st.failures = st.failures.saturating_add(1);
                    st.last_error = serde_json::json!({"kind": super::error_key(&e.kind), "message": e.msg, "at_ms": now_ms()});
                    let _ = st.save(&home);
                    (env.on_cycle)(&home, &Err(e));
                    next_at = now_ms() + st.wait_ms();
                    continue;
                }
            }
        }
        let Some((_, b)) = backend.as_ref() else {
            continue;
        };
        let key = match crypto::load_or_create(&home) {
            Ok(k) => k,
            Err(e) => {
                (env.on_cycle)(&home, &Err(BackendError::new(ErrorKind::Other, e)));
                next_at = now_ms() + 30 * 60_000;
                continue;
            }
        };
        inner.busy.store(true, Ordering::SeqCst);
        let sh = Shared::local(home.clone(), env.hooks.clone());
        let opts = CycleOpts {
            paused: pause::pc(&home, now_ms()).is_some(),
            backup: if backup_asked {
                BackupWhen::Now
            } else {
                BackupWhen::IfDue
            },
            db_copy: env.db_copy.as_deref().map(|f| f as &super::backup::DbCopy),
        };
        let r = cycle(&sh, b.as_ref(), &key, &opts);
        inner.busy.store(false, Ordering::SeqCst);
        if matches!(&r, Err(e) if e.kind == ErrorKind::Auth) {
            backend = None; // a new sign-in builds it again
        }
        (env.on_cycle)(&home, &r);
        next_at = now_ms() + State::load(&home).wait_ms();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn the_thread_syncs_when_asked_and_backs_off_on_errors() {
        let h = std::env::temp_dir().join(format!("ps-relay-svc-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&h);
        let relay = h.join("the-relay");
        std::fs::create_dir_all(&relay).unwrap();
        super::super::save_settings(
            &h,
            &json!({"enabled": true, "backend": "folder", "folder": relay.join("missing").to_string_lossy()}),
        )
        .unwrap();
        let cycles = Arc::new(Mutex::new(Vec::<bool>::new()));
        let c = cycles.clone();
        let hh = h.clone();
        let svc = Service::start(Env {
            home: Box::new(move || hh.clone()),
            built_in_client: (None, None),
            hooks: None,
            db_copy: None,
            on_cycle: Box::new(move |_, r| c.lock().unwrap().push(r.is_ok())),
        });
        let wait_for = |n: usize| {
            for _ in 0..100 {
                if cycles.lock().unwrap().len() >= n {
                    return;
                }
                std::thread::sleep(Duration::from_millis(50));
            }
            panic!("no cycle");
        };
        wait_for(1);
        assert!(!cycles.lock().unwrap()[0], "the folder is missing");
        let st = State::load(&h);
        assert_eq!(st.failures, 1);
        assert_eq!(st.wait_ms(), 2 * 60_000);
        assert_eq!(st.last_error["kind"], "offline");
        // the folder is there now
        super::super::save_settings(
            &h,
            &json!({"enabled": true, "backend": "folder", "folder": relay.to_string_lossy()}),
        )
        .unwrap();
        svc.reset();
        wait_for(2);
        assert!(cycles.lock().unwrap()[1]);
        let st = State::load(&h);
        assert!(st.last_sync_ms > 0 && st.failures == 0);
        svc.backup_now();
        wait_for(3);
        assert!(State::load(&h).last_backup_ms > 0);
        assert!(!svc.busy());
        svc.stop();
    }

    #[test]
    fn google_backend_needs_a_client_and_a_sign_in() {
        let h = std::env::temp_dir().join(format!("ps-relay-mk-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&h);
        let e = make_backend(&h, (None, None)).err().unwrap();
        assert!(e.msg.contains("isn't set up"));
        let e = make_backend(&h, (Some("x.apps.googleusercontent.com"), None))
            .err()
            .unwrap();
        assert_eq!(e.kind, ErrorKind::Auth);
    }
}
