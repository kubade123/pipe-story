//! Exercises the real Windows API layer. Runs only on Windows (CI windows-latest).
#![cfg(windows)]

use pipestory_collector::win::{self, Wake, Win};
use std::time::{Duration, Instant};

#[test]
fn windows_layer_end_to_end() {
    assert!(!win::is_running(), "no collector should be running during tests");
    let w = Win::start().expect("start");
    assert!(win::is_running());
    assert!(Win::start().is_err(), "second instance must be refused");

    // A sample never panics; exe/title may be empty on a headless runner.
    let s = w.sample();
    println!(
        "sample: exe={:?} title_len={:?} idle={}s locked={}",
        s.exe,
        s.title.as_ref().map(|t| t.len()),
        s.idle_secs,
        s.locked
    );
    println!("power notifications registered: {}", w.power_registered);

    // Timeout path.
    let t = Instant::now();
    assert!(matches!(w.wait(Duration::from_millis(200)), Wake::Timeout));
    assert!(t.elapsed() >= Duration::from_millis(150));

    // Stop path: the named event set by `pipestory-collector stop` wakes the loop.
    win::signal_stop().expect("signal stop");
    let t = Instant::now();
    assert!(matches!(w.wait(Duration::from_secs(10)), Wake::Stop));
    assert!(t.elapsed() < Duration::from_secs(2));
    assert!(!w.take_power_event());

    drop(w);
    assert!(!win::is_running());
    assert!(win::signal_stop().is_err(), "stop with nothing running is an error");
}
