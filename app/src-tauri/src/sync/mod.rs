//! PC side of the Android companion (docs/ANDROID_COMPANION.md): a small HTTPS
//! service on the local network, only while "Phone companion" is on.
//!
//! * TLS 1.3/1.2 (rustls, ring) with a self-signed ECDSA certificate that the phone
//!   pins by SHA-256; no CA, no hostname check.
//! * Binds to the PC's private LAN address (or loopback for tests); peers outside
//!   private ranges are dropped before TLS; per-address rate limit; body caps.
//! * Pairing: a one-time secret in a QR code -> a per-device token (only its hash is kept).
//! * Writes what the phone sends into `inbox/` for the pipeline; never opens DuckDB.
//!
//! This module has no Tauri types: the desktop app runs it in-process
//! (`companion.rs`), and `mobile/pc-sync` builds the same files as the
//! `pipestory-sync` command for CI and headless use.

pub mod api;
pub mod http;
pub mod net;
pub mod store;

use std::io::Read;
use std::net::{IpAddr, SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use rustls::pki_types::{CertificateDer, PrivateKeyDer, PrivatePkcs8KeyDer};
use serde_json::{json, Value};

pub const PAIRING_TTL: Duration = Duration::from_secs(10 * 60);
const MAX_CONNECTIONS: usize = 16;
const IO_TIMEOUT: Duration = Duration::from_secs(15);

pub fn random_hex(bytes: usize) -> String {
    use ring::rand::SecureRandom;
    let mut b = vec![0u8; bytes];
    ring::rand::SystemRandom::new()
        .fill(&mut b)
        .expect("the system random number generator failed");
    b.iter().map(|x| format!("{x:02x}")).collect()
}

pub fn sha256_hex(data: &[u8]) -> String {
    ring::digest::digest(&ring::digest::SHA256, data)
        .as_ref()
        .iter()
        .map(|x| format!("{x:02x}"))
        .collect()
}

/// Constant-time comparison for secrets and token hashes.
pub fn ct_eq(a: &[u8], b: &[u8]) -> bool {
    a.len() == b.len() && a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

/// The certificate pin the phone checks: SHA-256 of the DER certificate, uppercase hex.
pub fn fingerprint(cert_der: &[u8]) -> String {
    sha256_hex(cert_der).to_uppercase()
}

pub fn pc_name() -> String {
    for k in ["PIPESTORY_PC_NAME", "COMPUTERNAME", "HOSTNAME"] {
        if let Ok(v) = std::env::var(k) {
            if !v.trim().is_empty() {
                return v.trim().chars().take(40).collect();
            }
        }
    }
    std::fs::read_to_string("/etc/hostname")
        .ok()
        .map(|s| s.trim().chars().take(40).collect())
        .filter(|s: &String| !s.is_empty())
        .unwrap_or_else(|| "PipeStory PC".into())
}

struct Pending {
    secret: String,
    expires: Instant,
    wrong: u32,
}

/// State shared by the connection threads.
pub struct Shared {
    pub home: PathBuf,
    pub pc_name: String,
    pub pc_id: String,
    pub fingerprint: String,
    pending: Mutex<Option<Pending>>,
    limiter: Mutex<net::RateLimiter>,
    pair_window: Mutex<net::Window>,
    devices_lock: Mutex<()>,
}

#[derive(Clone, Debug, Default)]
pub struct Options {
    pub home: PathBuf,
    /// Address to listen on; default: the PC's LAN address. Must be private or loopback.
    pub bind: Option<IpAddr>,
    /// Port; default: `sync/state.json` or 47823. 0 = any free port.
    pub port: Option<u16>,
    /// Host the phone should dial (QR `h`); default: the bind address.
    /// CI uses 10.0.2.2, the emulator's name for the host's loopback.
    pub advertise: Option<String>,
}

pub struct Service {
    shared: Arc<Shared>,
    stop: Arc<AtomicBool>,
    thread: Option<JoinHandle<()>>,
    addr: SocketAddr,
    advertise: String,
}

/// What Settings shows (and the QR code encodes).
#[derive(Clone, Debug)]
pub struct PairingOffer {
    pub payload: String,
    pub svg: String,
    pub expires_in_sec: u64,
}

fn url_encode(s: &str) -> String {
    s.bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                (b as char).to_string()
            }
            _ => format!("%{b:02X}"),
        })
        .collect()
}

pub fn tls_config(cert: Vec<u8>, key: Vec<u8>) -> Result<Arc<rustls::ServerConfig>, String> {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let cfg = rustls::ServerConfig::builder_with_provider(provider)
        .with_protocol_versions(&[&rustls::version::TLS13, &rustls::version::TLS12])
        .map_err(|e| e.to_string())?
        .with_no_client_auth()
        .with_single_cert(
            vec![CertificateDer::from(cert)],
            PrivateKeyDer::Pkcs8(PrivatePkcs8KeyDer::from(key)),
        )
        .map_err(|e| format!("bad certificate: {e}"))?;
    Ok(Arc::new(cfg))
}

impl Service {
    pub fn start(opts: Options) -> Result<Service, String> {
        let home = opts.home.clone();
        let bind = match opts.bind {
            Some(ip) => ip,
            None => net::lan_address()?,
        };
        if !net::is_local(&bind) {
            return Err(format!(
                "refusing to listen on {bind}: not a private or loopback address"
            ));
        }
        let (cert, key) = store::load_or_create_cert(&home)?;
        let fp = fingerprint(&cert);
        let tls = tls_config(cert, key)?;
        let port = opts.port.unwrap_or_else(|| store::port(&home));
        let listener = TcpListener::bind((bind, port))
            .or_else(|e| {
                if opts.port.is_none() {
                    TcpListener::bind((bind, 0))
                } else {
                    Err(e)
                }
            })
            .map_err(|e| format!("cannot listen on {bind}:{port}: {e}"))?;
        let addr = listener.local_addr().map_err(|e| e.to_string())?;
        listener.set_nonblocking(true).map_err(|e| e.to_string())?;
        let state = store::load_state(&home);
        let shared = Arc::new(Shared {
            home: home.clone(),
            pc_name: pc_name(),
            pc_id: state["pc_id"].as_str().unwrap_or("pc").to_string(),
            fingerprint: fp,
            pending: Mutex::new(None),
            limiter: Mutex::new(net::RateLimiter::new(10.0, 20.0)),
            pair_window: Mutex::new(net::Window::new(5, Duration::from_secs(60))),
            devices_lock: Mutex::new(()),
        });
        let stop = Arc::new(AtomicBool::new(false));
        let (sh, st) = (shared.clone(), stop.clone());
        let thread = std::thread::Builder::new()
            .name("pipestory-sync".into())
            .spawn(move || accept_loop(listener, tls, sh, st))
            .map_err(|e| e.to_string())?;
        store::log(&home, &format!("service started on {addr}"));
        Ok(Service {
            shared,
            stop,
            thread: Some(thread),
            addr,
            advertise: opts.advertise.unwrap_or_else(|| bind.to_string()),
        })
    }

    pub fn addr(&self) -> SocketAddr {
        self.addr
    }

    pub fn fingerprint(&self) -> &str {
        &self.shared.fingerprint
    }

    /// A new one-time pairing secret (replaces an open one) and its QR code.
    pub fn new_pairing(&self) -> PairingOffer {
        let secret = random_hex(16);
        if let Ok(mut p) = self.shared.pending.lock() {
            *p = Some(Pending {
                secret: secret.clone(),
                expires: Instant::now() + PAIRING_TTL,
                wrong: 0,
            });
        }
        store::log(&self.shared.home, "pairing code shown");
        let host = if self.advertise.contains(':') {
            format!("[{}]", self.advertise)
        } else {
            self.advertise.clone()
        };
        let payload = format!(
            "pipestory-pair:v1?h={}&p={}&s={}&f={}&n={}&i={}",
            url_encode(&host),
            self.addr.port(),
            secret,
            self.shared.fingerprint,
            url_encode(&self.shared.pc_name),
            self.shared.pc_id
        );
        PairingOffer {
            svg: qr_svg(&payload),
            payload,
            expires_in_sec: PAIRING_TTL.as_secs(),
        }
    }

    pub fn stop(mut self) {
        self.shutdown();
    }

    fn shutdown(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
            store::log(&self.shared.home, "service stopped");
        }
    }
}

impl Drop for Service {
    fn drop(&mut self) {
        self.shutdown();
    }
}

pub fn qr_svg(payload: &str) -> String {
    match qrcode::QrCode::with_error_correction_level(payload.as_bytes(), qrcode::EcLevel::M) {
        Ok(code) => code
            .render::<qrcode::render::svg::Color>()
            .min_dimensions(240, 240)
            .quiet_zone(true)
            .dark_color(qrcode::render::svg::Color("#000000"))
            .light_color(qrcode::render::svg::Color("#ffffff"))
            .build(),
        Err(_) => String::new(),
    }
}

fn accept_loop(
    listener: TcpListener,
    tls: Arc<rustls::ServerConfig>,
    sh: Arc<Shared>,
    stop: Arc<AtomicBool>,
) {
    let active = Arc::new(AtomicUsize::new(0));
    while !stop.load(Ordering::SeqCst) {
        match listener.accept() {
            Ok((stream, peer)) => {
                let ip = peer.ip();
                if !net::is_local(&ip) {
                    store::log(
                        &sh.home,
                        &format!("dropped a connection from {ip}: not a local address"),
                    );
                    continue;
                }
                if !sh.limiter.lock().map(|mut l| l.allow(ip)).unwrap_or(false)
                    || active.load(Ordering::SeqCst) >= MAX_CONNECTIONS
                {
                    continue; // dropped: rate limit
                }
                active.fetch_add(1, Ordering::SeqCst);
                let (tls, sh, active) = (tls.clone(), sh.clone(), active.clone());
                let _ = std::thread::Builder::new()
                    .name("pipestory-sync-conn".into())
                    .spawn(move || {
                        serve(stream, ip, tls, &sh);
                        active.fetch_sub(1, Ordering::SeqCst);
                    });
            }
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                std::thread::sleep(Duration::from_millis(40))
            }
            Err(e) => {
                store::log(&sh.home, &format!("accept failed: {e}"));
                std::thread::sleep(Duration::from_millis(200));
            }
        }
    }
}

fn serve(stream: TcpStream, ip: IpAddr, tls: Arc<rustls::ServerConfig>, sh: &Shared) {
    let _ = stream.set_nonblocking(false);
    let _ = stream.set_read_timeout(Some(IO_TIMEOUT));
    let _ = stream.set_write_timeout(Some(IO_TIMEOUT));
    let Ok(conn) = rustls::ServerConnection::new(tls) else {
        return;
    };
    let mut s = rustls::StreamOwned::new(conn, stream);
    let (code, body) = match http::read_request(&mut s, api::max_body) {
        Ok(req) => api::handle(sh, ip, &req),
        Err(http::ReadError::Closed) => return,
        Err(http::ReadError::TooLarge) => (413, json!({ "error": "request too large" })),
        Err(http::ReadError::Bad(m)) => (400, json!({ "error": m })),
    };
    let _ = http::write_response(&mut s, code, body.to_string().as_bytes());
    s.conn.send_close_notify();
    let _ = std::io::Write::flush(&mut s);
    let mut sink = [0u8; 64];
    let _ = s.sock.read(&mut sink);
}

// ------------------------------------------------------- device management --

/// Paired phones as the UI may show them.
pub fn devices(home: &Path) -> Vec<Value> {
    store::load_devices(home)
        .iter()
        .map(store::public_device)
        .collect()
}

/// Forget a phone: its token stops working at once.
pub fn unpair(home: &Path, device_id: &str) -> bool {
    let mut devs = store::load_devices(home);
    let n = devs.len();
    devs.retain(|d| d.get("device_id").and_then(Value::as_str) != Some(device_id));
    let removed = devs.len() != n;
    if removed {
        let _ = store::save_devices(home, &devs);
        store::log(home, &format!("unpaired {device_id}"));
    }
    removed
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn helpers() {
        assert_eq!(random_hex(16).len(), 32);
        assert_ne!(random_hex(16), random_hex(16));
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        assert!(ct_eq(b"abc", b"abc") && !ct_eq(b"abc", b"abd") && !ct_eq(b"ab", b"abc"));
        assert_eq!(url_encode("My PC (2)"), "My%20PC%20%282%29");
        assert!(qr_svg("pipestory-pair:v1?h=192.168.1.2").starts_with("<?xml"));
    }
}
