//! Local network only: which addresses the service binds to and accepts, the PC's
//! LAN address, and rate limits.

use std::collections::{HashMap, VecDeque};
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, UdpSocket};
use std::time::{Duration, Instant};

pub fn private_v4(ip: &Ipv4Addr) -> bool {
    ip.is_private() || ip.is_link_local() || ip.is_loopback()
}

pub fn private_v6(ip: &Ipv6Addr) -> bool {
    if let Some(v4) = ip.to_ipv4_mapped() {
        return private_v4(&v4);
    }
    let s = ip.segments()[0];
    ip.is_loopback() || (s & 0xfe00) == 0xfc00 || (s & 0xffc0) == 0xfe80
}

/// Loopback, RFC 1918, link-local, IPv6 ULA/link-local. Nothing public, nothing unspecified.
pub fn is_local(ip: &IpAddr) -> bool {
    match ip {
        IpAddr::V4(v) => private_v4(v),
        IpAddr::V6(v) => private_v6(v),
    }
}

/// The address of the interface that routes to the LAN/default gateway. No packet is
/// sent: connecting a UDP socket only picks the route. Refused when it is public.
pub fn lan_address() -> Result<IpAddr, String> {
    let s = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0)).map_err(|e| e.to_string())?;
    // the default route's interface (a UDP connect sends nothing)
    s.connect((Ipv4Addr::new(8, 8, 8, 8), 53))
        .or_else(|_| s.connect((Ipv4Addr::new(192, 168, 1, 1), 9)))
        .map_err(|e| format!("no network: {e}"))?;
    let ip = s.local_addr().map_err(|e| e.to_string())?.ip();
    if ip.is_unspecified() || ip.is_loopback() {
        return Err("this PC is not on a local network (no Wi-Fi or Ethernet address)".into());
    }
    if !is_local(&ip) {
        return Err(format!(
            "{ip} is a public address; the phone companion only runs on a private home or office network"
        ));
    }
    Ok(ip)
}

/// Token bucket per client address: `rate` requests per second, bursts of `burst`.
pub struct RateLimiter {
    rate: f64,
    burst: f64,
    buckets: HashMap<IpAddr, (f64, Instant)>,
}

impl RateLimiter {
    pub fn new(rate: f64, burst: f64) -> Self {
        Self {
            rate,
            burst,
            buckets: HashMap::new(),
        }
    }

    pub fn allow(&mut self, ip: IpAddr) -> bool {
        let now = Instant::now();
        if self.buckets.len() > 4096 {
            self.buckets
                .retain(|_, (_, t)| now.duration_since(*t) < Duration::from_secs(60));
        }
        let (tokens, last) = self.buckets.entry(ip).or_insert((self.burst, now));
        *tokens = (*tokens + now.duration_since(*last).as_secs_f64() * self.rate).min(self.burst);
        *last = now;
        if *tokens >= 1.0 {
            *tokens -= 1.0;
            true
        } else {
            false
        }
    }
}

/// At most `max` events in a sliding `window` (pairing attempts).
pub struct Window {
    max: usize,
    window: Duration,
    hits: VecDeque<Instant>,
}

impl Window {
    pub fn new(max: usize, window: Duration) -> Self {
        Self {
            max,
            window,
            hits: VecDeque::new(),
        }
    }

    pub fn allow(&mut self) -> bool {
        let now = Instant::now();
        while self
            .hits
            .front()
            .is_some_and(|t| now.duration_since(*t) > self.window)
        {
            self.hits.pop_front();
        }
        if self.hits.len() >= self.max {
            return false;
        }
        self.hits.push_back(now);
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_addresses_only() {
        for ok in [
            "10.1.2.3",
            "172.16.0.9",
            "192.168.1.20",
            "169.254.3.4",
            "127.0.0.1",
            "::1",
            "fd00::5",
            "fe80::1",
            "::ffff:192.168.1.2",
        ] {
            assert!(is_local(&ok.parse().unwrap()), "{ok}");
        }
        for bad in [
            "8.8.8.8",
            "172.32.0.1",
            "100.64.0.1",
            "0.0.0.0",
            "2001:db8::1",
            "::",
            "::ffff:8.8.8.8",
        ] {
            assert!(!is_local(&bad.parse().unwrap()), "{bad}");
        }
    }

    #[test]
    fn limits() {
        let mut r = RateLimiter::new(1.0, 3.0);
        let ip: IpAddr = "192.168.1.2".parse().unwrap();
        assert!(r.allow(ip) && r.allow(ip) && r.allow(ip));
        assert!(!r.allow(ip));
        assert!(r.allow("192.168.1.3".parse().unwrap()));
        let mut w = Window::new(2, Duration::from_secs(60));
        assert!(w.allow() && w.allow() && !w.allow());
    }
}
