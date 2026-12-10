//! PipeStory collector core. Everything in this crate except `win` is
//! platform-independent and unit-tested on Linux; `win` holds the Windows API
//! calls and only builds on Windows.

pub mod apps;
pub mod config;
pub mod imageops;
pub mod media;
pub mod paths;
pub mod patterns;
pub mod segment;
pub mod shots;
pub mod spool;
pub mod timeutil;

#[cfg(windows)]
pub mod capture;
#[cfg(windows)]
pub mod nowplaying;
#[cfg(windows)]
pub mod win;
