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

/// Adapters a phone on the home Wi-Fi cannot reach: virtual switches (WSL, Hyper-V,
/// Docker, VirtualBox, VMware), VPN and tunnel adapters, Bluetooth PAN.
const VIRTUAL: &[&str] = &[
    "vethernet",
    "wsl",
    "hyper-v",
    "virtualbox",
    "vbox",
    "vmware",
    "vmnet",
    "docker",
    "br-",
    "virbr",
    "veth",
    "tailscale",
    "zerotier",
    "wireguard",
    "wg",
    "openvpn",
    "nordlynx",
    "tap",
    "tun",
    "vpn",
    "ppp",
    "cisco",
    "fortinet",
    "globalprotect",
    "bluetooth",
    "loopback",
    "npcap",
];

/// One IPv4 address of this PC the phone may dial, best first (`rank_addresses`).
#[derive(Clone, Debug, PartialEq)]
pub struct Candidate {
    pub ip: IpAddr,
    pub interface: String,
    pub score: i32,
}

pub fn looks_virtual(interface: &str) -> bool {
    let n = interface.to_ascii_lowercase();
    VIRTUAL.iter().any(|v| {
        if v.len() <= 3 {
            // short markers only as a word start: "wg0", "tun0", "tap-windows", not "Startech"
            n.split(|c: char| !c.is_ascii_alphanumeric() && c != '-')
                .any(|w| w.starts_with(v))
        } else {
            n.contains(v)
        }
    })
}

/// Rank the PC's addresses for the QR code: private IPv4 only (no loopback/link-local),
/// the default-route address first, real Wi-Fi/Ethernet before virtual adapters,
/// 192.168/16 before 10/8 before 172.16/12 (WSL and Docker live in 172.16/12).
pub fn rank_addresses(
    ifaces: &[(String, IpAddr)],
    default_route: Option<IpAddr>,
) -> Vec<Candidate> {
    let mut out: Vec<Candidate> = Vec::new();
    for (name, ip) in ifaces {
        let IpAddr::V4(v4) = ip else { continue };
        if !v4.is_private() || out.iter().any(|c| c.ip == *ip) {
            continue;
        }
        let o = v4.octets();
        let mut score = match o[0] {
            192 => 30,
            10 => 20,
            _ => 10,
        };
        let low = name.to_ascii_lowercase();
        if low.contains("wi-fi")
            || low.contains("wifi")
            || low.contains("wlan")
            || low.contains("wireless")
            || low.contains("ethernet")
            || low.starts_with("eth")
            || low.starts_with("en")
        {
            score += 15;
        }
        if looks_virtual(name) {
            score -= 150; // below every real adapter, even when a VPN holds the default route
        }
        if Some(*ip) == default_route {
            score += 100;
        }
        out.push(Candidate {
            ip: *ip,
            interface: name.clone(),
            score,
        });
    }
    out.sort_by(|a, b| b.score.cmp(&a.score).then_with(|| a.ip.cmp(&b.ip)));
    out
}

/// This PC's addresses (all adapters), with the adapter's display name.
pub fn interfaces() -> Vec<(String, IpAddr)> {
    if_addrs::get_if_addrs()
        .map(|v| {
            v.into_iter()
                .filter(|i| !i.is_loopback())
                .map(|i| (i.name.clone(), i.ip()))
                .collect()
        })
        .unwrap_or_default()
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

    fn ip(s: &str) -> IpAddr {
        s.parse().unwrap()
    }

    #[test]
    fn real_wifi_beats_virtual_adapters() {
        // a Windows PC with WSL, Hyper-V and a VPN, the Wi-Fi not on the default route
        let ifs = vec![
            (
                "vEthernet (WSL (Hyper-V firewall))".to_string(),
                ip("172.29.144.1"),
            ),
            ("vEthernet (Default Switch)".to_string(), ip("172.17.96.1")),
            ("NordLynx".to_string(), ip("10.5.0.2")),
            ("Wi-Fi".to_string(), ip("192.168.1.75")),
            (
                "Bluetooth Network Connection".to_string(),
                ip("169.254.10.3"),
            ),
            ("Wi-Fi".to_string(), ip("fe80::1")),
            ("Ethernet 2".to_string(), ip("8.8.4.4")),
        ];
        let r = rank_addresses(&ifs, Some(ip("10.5.0.2")));
        let order: Vec<String> = r.iter().map(|c| c.ip.to_string()).collect();
        assert_eq!(order[0], "192.168.1.75", "{r:?}");
        assert!(
            !order.contains(&"169.254.10.3".to_string()) && !order.contains(&"8.8.4.4".to_string())
        );
        assert_eq!(order.len(), 4);
        // plain home PC: the default route wins
        let r = rank_addresses(
            &[
                ("Ethernet".into(), ip("10.0.0.12")),
                ("Wi-Fi".into(), ip("192.168.0.20")),
            ],
            Some(ip("10.0.0.12")),
        );
        assert_eq!(r[0].ip, ip("10.0.0.12"));
        assert!(
            looks_virtual("tap-windows adapter")
                && looks_virtual("wg0")
                && !looks_virtual("Startech USB Ethernet")
                && !looks_virtual("Wi-Fi")
        );
    }
}
