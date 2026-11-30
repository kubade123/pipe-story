// Desktop entry (development only); the companion ships as an Android app.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    pipestory_companion_lib::run()
}
