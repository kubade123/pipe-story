// GUI subsystem on Windows: no console window when started normally.
#![cfg_attr(windows, windows_subsystem = "windows")]

fn main() {
    std::process::exit(cli::main());
}

mod cli {
    use chrono::{DateTime, Duration, SubsecRound, Utc};
    use pipestory_collector::config::Config;
    use pipestory_collector::paths;
    use std::io::Write;
    use std::path::Path;

    const USAGE: &str = "pipestory-collector — PipeStory screen-activity collector (M1)

USAGE:
  pipestory-collector [run] [--console]   start collecting (default command)
  pipestory-collector stop                 stop a running collector cleanly
  pipestory-collector status               show whether the collector is running
  pipestory-collector pause [--minutes N]  pause tracking (default: until resumed)
  pipestory-collector resume               resume tracking
  pipestory-collector shot [--window T]    screenshot the window in front (or the one whose title has T) now
  pipestory-collector --version

Data folder: %LOCALAPPDATA%\\PipeStory (override with PIPESTORY_HOME).
Config: <data folder>\\pipestory.toml (defaults are used if it is missing).";

    pub fn log(home: &Path, console: bool, msg: &str) {
        let line = format!("{} {}\n", Utc::now().format("%Y-%m-%dT%H:%M:%SZ"), msg);
        if console {
            print!("{line}");
            let _ = std::io::stdout().flush();
        }
        let p = paths::log_path(home);
        if let Some(dir) = p.parent() {
            // never recreate a data folder that is gone (the app shows its "folder not found" screen)
            if paths::create_dir_in_home(home, dir).is_err() {
                return;
            }
        }
        if std::fs::metadata(&p).map(|m| m.len() > 1_000_000).unwrap_or(false) {
            let _ = std::fs::rename(&p, p.with_extension("log.old"));
        }
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&p) {
            let _ = f.write_all(line.as_bytes());
        }
    }

    pub fn main() -> i32 {
        let args: Vec<String> = std::env::args().skip(1).collect();
        let console = args.iter().any(|a| a == "--console");
        let cmd = args.iter().find(|a| !a.starts_with("--")).cloned().unwrap_or_else(|| "run".into());
        if args.iter().any(|a| a == "--version" || a == "-V") {
            platform::attach(false, false);
            println!("pipestory-collector {}", env!("CARGO_PKG_VERSION"));
            return 0;
        }
        if args.iter().any(|a| a == "--help" || a == "-h") {
            platform::attach(false, false);
            println!("{USAGE}");
            return 0;
        }
        let home = paths::data_home();
        if cmd == "run" {
            if let Some(gone) = paths::missing_pointer() {
                eprintln!(
                    "data folder not found ({}); not starting. Plug the drive back in or choose another folder in PipeStory.",
                    gone.display()
                );
                return 2;
            }
        }
        match cmd.as_str() {
            "run" => {
                if console {
                    platform::attach(true, true);
                }
                run(&home, console)
            }
            "stop" => {
                platform::attach(false, false);
                platform::stop()
            }
            "status" => {
                platform::attach(false, false);
                let running = platform::running();
                println!("collector: {}", if running { "running" } else { "not running" });
                println!("data folder: {}", home.display());
                println!("paused: {}", paths::is_paused(&home, Utc::now()));
                if running {
                    0
                } else {
                    1
                }
            }
            "pause" => {
                platform::attach(false, false);
                let minutes = args
                    .iter()
                    .position(|a| a == "--minutes")
                    .and_then(|i| args.get(i + 1))
                    .and_then(|m| m.parse::<i64>().ok());
                let value = match minutes {
                    Some(m) => (Utc::now() + Duration::minutes(m)).to_rfc3339(),
                    None => "forever".to_string(),
                };
                let _ = std::fs::create_dir_all(&home);
                match std::fs::write(paths::pause_path(&home), &value) {
                    Ok(_) => {
                        println!("paused until {value}");
                        0
                    }
                    Err(e) => {
                        eprintln!("cannot write pause file: {e}");
                        2
                    }
                }
            }
            "shot" => {
                platform::attach(false, false);
                let window = args.iter().position(|a| a == "--window").and_then(|i| args.get(i + 1)).cloned();
                platform::shot_now(&home, window.as_deref())
            }
            "resume" => {
                platform::attach(false, false);
                let _ = std::fs::remove_file(paths::pause_path(&home));
                println!("resumed");
                0
            }
            other => {
                platform::attach(false, false);
                eprintln!("unknown command {other:?}\n\n{USAGE}");
                2
            }
        }
    }

    #[cfg_attr(not(windows), allow(dead_code))]
    fn now() -> DateTime<Utc> {
        Utc::now().trunc_subsecs(0)
    }

    fn run(home: &Path, console: bool) -> i32 {
        let _ = std::fs::create_dir_all(home);
        let settings = match Config::load(&paths::config_path(home)).and_then(|c| c.settings()) {
            Ok(s) => s,
            Err(e) => {
                log(home, console, &format!("ERROR {e}; fix pipestory.toml (collector not started)"));
                return 2;
            }
        };
        let device_id = match paths::device_id(home) {
            Ok(d) => d,
            Err(e) => {
                log(home, console, &format!("ERROR cannot write device_id: {e}"));
                return 2;
            }
        };
        platform::collect(home, console, settings, &device_id)
    }

    #[cfg(windows)]
    mod platform {
        use super::*;
        use chrono::Timelike;
        use pipestory_collector::capture;
        use pipestory_collector::config::Settings;
        use pipestory_collector::nowplaying;
        use pipestory_collector::segment::{classify, Builder, EndReason};
        use pipestory_collector::segment::{Observation, Sample, State};
        use pipestory_collector::shots::{self, Planner, ShotConfig, Trigger};
        use pipestory_collector::spool::{to_line, Spool};
        use pipestory_collector::timeutil::story_date;
        use pipestory_collector::win;

        pub fn attach(alloc: bool, ctrl_c: bool) {
            win::attach_console(alloc, ctrl_c);
        }

        pub fn running() -> bool {
            win::is_running()
        }

        pub fn stop() -> i32 {
            if let Err(e) = win::signal_stop() {
                eprintln!("{e}");
                return 1;
            }
            for _ in 0..100 {
                if !win::is_running() {
                    println!("collector stopped");
                    return 0;
                }
                std::thread::sleep(std::time::Duration::from_millis(200));
            }
            eprintln!("stop requested but the collector is still running after 20 s");
            3
        }

        pub fn collect(home: &Path, console: bool, settings: Settings, device_id: &str) -> i32 {
            let w = match win::Win::start() {
                Ok(w) => w,
                Err(e) => {
                    log(home, console, &format!("ERROR {e}"));
                    return 1;
                }
            };
            let mut spool = match Spool::new(&paths::spool_dir(home)) {
                Ok(s) => s,
                Err(e) => {
                    log(home, console, &format!("ERROR cannot create spool folder: {e}"));
                    return 2;
                }
            };
            let mut b = Builder::new(device_id, &settings);
            let mut app_paths = pipestory_collector::apps::AppPaths::load(home);
            let mut shooter = Shooter::new(home, &settings);
            // 0.15 music: what plays on this PC, on its own thread (event-driven)
            let (media_tx, media_rx) = std::sync::mpsc::channel();
            let media = {
                let (home, settings, device_id, tx) = (home.to_path_buf(), settings.clone(), device_id.to_string(), media_tx.clone());
                std::thread::Builder::new()
                    .name("media".into())
                    .spawn(move || {
                        nowplaying::run(&home, &settings, &device_id, tx, media_rx, &|m: &str| log(&home, console, m));
                    })
                    .ok()
            };
            if let Some(cp) = spool.take_checkpoint() {
                let rec = b.recover(&cp);
                log(home, console, &format!("recovered {} segment(s) from an unclean exit", rec.len()));
                spool.push(rec);
            }
            log(
                home,
                console,
                &format!(
                    "started v{} device={} poll={}s idle={}s day_start={} power_notifications={}",
                    env!("CARGO_PKG_VERSION"),
                    device_id,
                    settings.raw.poll_seconds,
                    settings.raw.idle_threshold_seconds,
                    settings.raw.day_start,
                    w.power_registered
                ),
            );
            let poll = std::time::Duration::from_secs(settings.raw.poll_seconds);
            let mut last_flush = now();
            loop {
                let t = now();
                let sample = w.sample();
                let power = w.take_power_event();
                let paused = paths::is_paused(home, t);
                let obs = classify(&sample, &settings, paused);
                if let Some(o) = obs.as_ref() {
                    shooter.poll(home, console, t, &sample, o, &settings, device_id);
                }
                if let (Some(o), Some(p)) = (obs.as_ref(), sample.exe_path.as_deref()) {
                    if let Some(k) = o.app_key.as_deref() {
                        if app_paths.observe(k, p) {
                            let _ = app_paths.save(home);
                        }
                    }
                }
                let segs = b.poll(t, obs, sample.idle_secs, power);
                if power {
                    log(home, console, "suspend/resume event: open segment closed at last poll");
                }
                if console {
                    for s in &segs {
                        println!("{}", to_line(s));
                    }
                    let _ = std::io::stdout().flush();
                }
                spool.push(segs);
                if t - last_flush >= Duration::seconds(60) || t < last_flush {
                    flush(home, console, &mut spool, &b);
                    last_flush = t;
                }
                if let win::Wake::Stop = w.wait(poll) {
                    break;
                }
            }
            let _ = media_tx.send(nowplaying::Wake::Stop);
            if let Some(h) = media {
                let _ = h.join();
            }
            let segs = b.finish(now(), EndReason::Stop);
            if console {
                for s in &segs {
                    println!("{}", to_line(s));
                }
            }
            spool.push(segs);
            flush(home, console, &mut spool, &b);
            log(home, console, &format!("stopped; {} segment(s) written this run", spool.written));
            0
        }

        /// Screenshots (M5): settings reloaded when pipestory.toml changes, the
        /// planner decides when, exclusions decide never, OCR blurs, shots dropped
        /// when unsure.
        pub struct Shooter {
            cfg: ShotConfig,
            planner: Planner,
            mtime: Option<std::time::SystemTime>,
            checked: Option<DateTime<Utc>>,
            winrt: bool,
        }

        fn mtime(home: &Path) -> Option<std::time::SystemTime> {
            std::fs::metadata(paths::config_path(home)).and_then(|m| m.modified()).ok()
        }

        impl Shooter {
            pub fn new(home: &Path, settings: &Settings) -> Shooter {
                Shooter {
                    cfg: settings.raw.screenshots.clone(),
                    planner: Planner::new(),
                    mtime: mtime(home),
                    checked: None,
                    winrt: false,
                }
            }

            #[allow(clippy::too_many_arguments)]
            pub fn poll(
                &mut self,
                home: &Path,
                console: bool,
                t: DateTime<Utc>,
                sample: &Sample,
                o: &Observation,
                settings: &Settings,
                device_id: &str,
            ) {
                if self.checked.map(|c| t - c >= Duration::seconds(30)).unwrap_or(true) {
                    self.checked = Some(t);
                    let m = mtime(home);
                    if m != self.mtime {
                        self.mtime = m;
                        if let Ok(c) = Config::load(&paths::config_path(home)) {
                            if c.screenshots != self.cfg {
                                log(
                                    home,
                                    console,
                                    &format!("screenshots {}", if c.screenshots.enabled { "on" } else { "off" }),
                                );
                                self.cfg = c.screenshots;
                            }
                        }
                    }
                }
                if !self.cfg.enabled || o.state != State::Active {
                    return;
                }
                let Some(app) = o.app_key.as_deref() else { return };
                let title = sample.title.as_deref().unwrap_or("");
                if shots::excluded(
                    Some(app),
                    Some(title),
                    sample.locked,
                    &self.cfg,
                    &settings.raw.denylist_apps,
                    &settings.raw.denylist_title_patterns,
                )
                .is_some()
                {
                    return;
                }
                let day = story_date(settings.tz, settings.day_start, t);
                let hour = settings.tz.to_local(t).hour();
                let Some(trig) = self.planner.poll(t, day, hour, app, title, self.cfg.max_per_day) else {
                    return;
                };
                if !self.winrt {
                    capture::init_winrt();
                    self.winrt = true;
                }
                let saved = match take(home, t, day, app, trig, &self.cfg, device_id, None) {
                    Ok(p) => {
                        log(home, console, &format!("shot saved ({}, {app}): {}", trig.as_str(), p.display()));
                        true
                    }
                    Err(e) => {
                        log(home, console, &format!("shot dropped ({}, {app}): {e}", trig.as_str()));
                        false
                    }
                };
                self.planner.taken(t, trig, app, title, saved);
            }
        }

        #[allow(clippy::too_many_arguments)]
        fn take(
            home: &Path,
            t: DateTime<Utc>,
            day: chrono::NaiveDate,
            app: &str,
            trig: Trigger,
            cfg: &ShotConfig,
            device_id: &str,
            hwnd: Option<windows::Win32::Foundation::HWND>,
        ) -> Result<std::path::PathBuf, String> {
            let hwnd = match hwnd {
                Some(h) => h,
                None => {
                    // the window must still be the one we decided on
                    let now = win::sample_now();
                    if now.exe.as_deref() != Some(app) {
                        return Err("the window changed".into());
                    }
                    capture::foreground()
                }
            };
            let img = capture::capture(hwnd)?;
            let words = capture::ocr(&img)?; // no OCR = not sure what is on it: drop
            let seed = t.timestamp() as u64;
            let p = shots::process(img, &words, cfg.polaroid_filter, seed).map_err(|e| e.to_string())?;
            let rnd = t.timestamp_subsec_nanos() ^ std::process::id().rotate_left(16);
            shots::save(home, day, t, device_id, app, trig, &p, rnd).map_err(|e| e.to_string())
        }

        /// `pipestory-collector shot`: one screenshot of the window in front, with
        /// the same exclusions, OCR blur and drop rules. JSON on stdout.
        pub fn shot_now(home: &Path, window: Option<&str>) -> i32 {
            let settings = match Config::load(&paths::config_path(home)).and_then(|c| c.settings()) {
                Ok(s) => s,
                Err(e) => {
                    println!("{}", serde_json::json!({"ok": false, "reason": e}));
                    return 2;
                }
            };
            let cfg = settings.raw.screenshots.clone();
            if !cfg.enabled {
                println!("{}", serde_json::json!({"ok": false, "reason": "screenshots are off"}));
                return 3;
            }
            let mut s = win::sample_now();
            let mut hwnd = None;
            if let Some(needle) = window {
                match win::find_window(needle) {
                    Some((h, exe, title)) => {
                        hwnd = Some(h);
                        s.exe = exe;
                        s.title = title;
                    }
                    None => {
                        println!("{}", serde_json::json!({"ok": false, "reason": "no such window"}));
                        return 6;
                    }
                }
            }
            let app = s.exe.clone().unwrap_or_default();
            if let Some(why) = shots::excluded(
                s.exe.as_deref(),
                s.title.as_deref(),
                s.locked,
                &cfg,
                &settings.raw.denylist_apps,
                &settings.raw.denylist_title_patterns,
            ) {
                println!("{}", serde_json::json!({"ok": false, "reason": why, "app": app}));
                return 4;
            }
            capture::init_winrt();
            let device_id = paths::device_id(home).unwrap_or_else(|_| "unknown".into());
            let t = Utc::now();
            let day = story_date(settings.tz, settings.day_start, t);
            match take(home, t, day, &app, Trigger::Manual, &cfg, &device_id, hwnd) {
                Ok(p) => {
                    let meta: serde_json::Value = std::fs::read(&p)
                        .ok()
                        .and_then(|b| serde_json::from_slice(&b).ok())
                        .unwrap_or_default();
                    println!(
                        "{}",
                        serde_json::json!({"ok": true, "file": p.display().to_string(), "app": app, "ocr_redactions": meta["ocr_redactions"], "phash": meta["phash"]})
                    );
                    0
                }
                Err(e) => {
                    println!("{}", serde_json::json!({"ok": false, "reason": e, "app": app}));
                    5
                }
            }
        }

        fn flush(home: &Path, console: bool, spool: &mut Spool, b: &Builder) {
            if spool.home_gone() {
                // log once, then keep quiet until the folder is back
                static TOLD: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
                if !TOLD.swap(true, std::sync::atomic::Ordering::Relaxed) {
                    eprintln!("data folder not found ({}); not writing until it is back", home.display());
                }
                return;
            }
            if let Err(e) = spool.flush() {
                log(
                    home,
                    console,
                    &format!("ERROR spool flush failed ({} pending): {e}", spool.pending()),
                );
            }
            if let Err(e) = spool.save_checkpoint(b.open.as_ref()) {
                log(home, console, &format!("ERROR checkpoint failed: {e}"));
            }
        }
    }

    #[cfg(not(windows))]
    mod platform {
        use super::*;
        use pipestory_collector::config::Settings;

        pub fn attach(_alloc: bool, _ctrl_c: bool) {}
        pub fn running() -> bool {
            false
        }
        pub fn stop() -> i32 {
            eprintln!("pipestory-collector is not running (collection is Windows-only)");
            1
        }
        pub fn shot_now(_home: &Path, _window: Option<&str>) -> i32 {
            eprintln!("screenshots are only supported on Windows");
            1
        }

        pub fn collect(home: &Path, console: bool, _settings: Settings, _device_id: &str) -> i32 {
            log(home, console, "ERROR screen collection is only supported on Windows");
            1
        }
    }
}
