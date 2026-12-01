//! `pipestory-sync`: the PipeStory phone companion service without the desktop app.
//! The code is the desktop app's own sync module (app/src-tauri/src/sync/).
//!
//!   pipestory-sync serve [--home DIR] [--bind IP] [--port N] [--advertise HOST]
//!                        [--pair-file FILE] [--qr-svg FILE] [--for SECONDS] [--no-icons]
//!   pipestory-sync devices [--home DIR]
//!   pipestory-sync unpair DEVICE_ID [--home DIR]

#[path = "../../../app/src-tauri/src/sync/mod.rs"]
pub mod sync;

use std::path::PathBuf;
use std::time::Duration;

fn data_home() -> PathBuf {
    if let Some(h) = std::env::var_os("PIPESTORY_HOME") {
        return PathBuf::from(h);
    }
    if let Some(l) = std::env::var_os("LOCALAPPDATA") {
        return PathBuf::from(l).join("PipeStory");
    }
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_default();
    home.join(".local").join("share").join("PipeStory")
}

fn usage() -> ! {
    eprintln!("usage: pipestory-sync serve [--home DIR] [--bind IP] [--port N] [--advertise HOST] [--pair-file FILE] [--qr-svg FILE] [--for SECONDS]");
    eprintln!("       pipestory-sync devices [--home DIR]");
    eprintln!("       pipestory-sync unpair DEVICE_ID [--home DIR]");
    std::process::exit(2)
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some(cmd) = args.first().cloned() else {
        usage()
    };
    let mut opts = sync::Options {
        home: data_home(),
        ..Default::default()
    };
    let (mut pair_file, mut qr_file, mut run_for, mut positional) = (None, None, None, Vec::new());
    let mut i = 1;
    while i < args.len() {
        let val = || args.get(i + 1).cloned().unwrap_or_else(|| usage());
        match args[i].as_str() {
            "--home" => opts.home = PathBuf::from(val()),
            "--bind" => opts.bind = Some(val().parse().unwrap_or_else(|_| usage())),
            "--port" => opts.port = Some(val().parse().unwrap_or_else(|_| usage())),
            "--advertise" => opts.advertise = Some(val()),
            "--pair-file" => pair_file = Some(PathBuf::from(val())),
            "--qr-svg" => qr_file = Some(PathBuf::from(val())),
            "--no-icons" => {
                opts.no_icons = true;
                i += 1;
                continue;
            }
            "--for" => run_for = Some(val().parse::<u64>().unwrap_or_else(|_| usage())),
            a if !a.starts_with("--") => {
                positional.push(a.to_string());
                i += 1;
                continue;
            }
            _ => usage(),
        }
        i += 2;
    }
    match cmd.as_str() {
        "--version" | "version" => println!("pipestory-sync {}", env!("CARGO_PKG_VERSION")),
        "serve" => {
            let svc = match sync::Service::start(opts.clone()) {
                Ok(s) => s,
                Err(e) => {
                    eprintln!("cannot start: {e}");
                    std::process::exit(1)
                }
            };
            let offer = svc.new_pairing();
            println!(
                "listening on {} (certificate {})",
                svc.addr(),
                svc.fingerprint()
            );
            println!("pair with: {}", offer.payload);
            if let Some(p) = pair_file {
                let _ = sync::store::write_atomic(&p, offer.payload.as_bytes());
            }
            if let Some(p) = qr_file {
                let _ = sync::store::write_atomic(&p, offer.svg.as_bytes());
            }
            match run_for {
                Some(s) => std::thread::sleep(Duration::from_secs(s)),
                None => loop {
                    std::thread::sleep(Duration::from_secs(3600))
                },
            }
            svc.stop();
        }
        "devices" => println!(
            "{}",
            serde_json::to_string_pretty(&sync::devices(&opts.home)).unwrap_or_default()
        ),
        "unpair" => {
            let Some(id) = positional.first() else {
                usage()
            };
            if sync::unpair(&opts.home, id) {
                println!("unpaired {id}");
            } else {
                eprintln!("no paired device {id}");
                std::process::exit(1)
            }
        }
        _ => usage(),
    }
}
