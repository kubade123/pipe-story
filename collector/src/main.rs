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
            let _ = std::fs::create_dir_all(dir);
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
        use pipestory_collector::config::Settings;
        use pipestory_collector::segment::{classify, Builder, EndReason};
        use pipestory_collector::spool::{to_line, Spool};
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

        fn flush(home: &Path, console: bool, spool: &mut Spool, b: &Builder) {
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
        pub fn collect(home: &Path, console: bool, _settings: Settings, _device_id: &str) -> i32 {
            log(home, console, "ERROR screen collection is only supported on Windows");
            1
        }
    }
}
