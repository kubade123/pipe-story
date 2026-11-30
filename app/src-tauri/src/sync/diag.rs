//! "Phone reachability" (Settings → Phone companion): can a phone on the home Wi-Fi
//! reach this PC? Pure assessment of what the app knows (listener, addresses, the last
//! connection a phone made) and, on Windows, of the firewall rules for the app and the
//! network profile of each adapter (a probe the app runs; see `companion.rs`).
//!
//! A phone that says "timed out" means its packets never arrived: almost always Windows
//! Firewall (no rule, a block rule left by a dismissed prompt, or a network marked Public).

use serde_json::{json, Value};

/// The rule the installer adds (and the Repair button re-adds).
pub const RULE_NAME: &str = "PipeStory phone companion";

/// What the Windows probe returns: inbound firewall rules for the app's exe and the
/// connection profile of each network, as PowerShell's ConvertTo-Json writes them.
#[derive(Clone, Debug, Default)]
pub struct Probe {
    pub rules: Vec<Value>,
    pub profiles: Vec<Value>,
}

fn list(v: Option<&Value>) -> Vec<Value> {
    match v {
        Some(Value::Array(a)) => a.clone(),
        Some(o @ Value::Object(_)) => vec![o.clone()], // ConvertTo-Json writes one item as an object
        _ => vec![],
    }
}

pub fn parse_probe(text: &str) -> Option<Probe> {
    let v: Value = serde_json::from_str(text.trim().trim_start_matches('\u{feff}')).ok()?;
    Some(Probe {
        rules: list(v.get("rules")),
        profiles: list(v.get("profiles")),
    })
}

fn s<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

/// Windows NetworkCategory -> firewall profile name.
fn firewall_profile(category: &str) -> &'static str {
    match category {
        "Public" => "Public",
        "DomainAuthenticated" => "Domain",
        _ => "Private",
    }
}

/// The network (alias, category) an address belongs to.
pub fn network_of<'a>(p: &'a Probe, ip: &str) -> Option<(&'a str, &'a str)> {
    p.profiles.iter().find_map(|n| {
        let ips = list(n.get("ips"));
        let has = ips.iter().any(|x| x.as_str() == Some(ip)) || s(n, "ips") == ip;
        has.then(|| (s(n, "alias"), s(n, "category")))
    })
}

fn covers(rule: &Value, profile: &str, port: u16) -> bool {
    let enabled = s(rule, "enabled").eq_ignore_ascii_case("true");
    let prof = s(rule, "profile");
    let prof_ok = prof.eq_ignore_ascii_case("any")
        || prof
            .split(',')
            .any(|p| p.trim().eq_ignore_ascii_case(profile));
    let proto = s(rule, "protocol");
    let proto_ok =
        proto.is_empty() || proto.eq_ignore_ascii_case("any") || proto.eq_ignore_ascii_case("tcp");
    let ports = s(rule, "port");
    let port_ok = ports.is_empty()
        || ports.eq_ignore_ascii_case("any")
        || ports.split(',').any(|p| {
            let p = p.trim();
            match p.split_once('-') {
                Some((a, b)) => a
                    .parse::<u16>()
                    .ok()
                    .zip(b.parse::<u16>().ok())
                    .is_some_and(|(a, b)| (a..=b).contains(&port)),
                None => p.parse::<u16>().ok() == Some(port),
            }
        });
    enabled && prof_ok && proto_ok && port_ok
}

/// One check: English `title`/`detail` (logs, older UIs) plus a message `key` under
/// `ui.reach.` and its `params`, which the app shows in its own language (docs/I18N.md).
fn check(
    id: &str,
    status: &str,
    key: &str,
    params: Value,
    title: &str,
    detail: String,
    fix: Option<&str>,
) -> Value {
    json!({ "id": id, "status": status, "key": key, "params": params, "title": title, "detail": detail, "fix": fix })
}

/// The checks Settings shows, worst first decides the headline.
/// `probe` is None off Windows (no firewall/profile information).
pub fn assess(
    listening: Option<&str>,
    advertised: &[String],
    interfaces: &[(String, String)],
    probe: Option<&Probe>,
    last_seen: Option<&Value>,
    connections: usize,
    port: u16,
) -> Value {
    let mut checks = Vec::new();
    match listening {
        Some(a) => checks.push(check(
            "listener",
            "ok",
            "listener_ok",
            json!({ "addr": a }),
            "PipeStory is listening",
            format!("on {a} (all networks of this PC)"),
            None,
        )),
        None => checks.push(check(
            "listener",
            "fail",
            "listener_off",
            json!({}),
            "Phone companion is not running",
            "Turn it on above.".into(),
            None,
        )),
    }
    let best = advertised.first().cloned().unwrap_or_default();
    if !advertised.is_empty() {
        let named: Vec<String> = advertised
            .iter()
            .map(|ip| match interfaces.iter().find(|(_, i)| i == ip) {
                Some((n, _)) => format!("{ip} ({n})"),
                None => ip.clone(),
            })
            .collect();
        checks.push(check(
            "address",
            "ok",
            "address",
            json!({ "list": named.join(" → ") }),
            "Address in the QR code",
            format!("the phone tries {}", named.join(", then ")),
            None,
        ));
    }
    let mut profile = "Private";
    if let Some(p) = probe {
        match network_of(p, &best) {
            Some((alias, "Public")) => {
                profile = "Public";
                checks.push(check("network", "fail", "network_public", json!({ "alias": alias }), "Windows treats this network as Public",
                    format!("\"{alias}\" is set to Public, so Windows blocks phones from reaching PipeStory. If this is your home network, set it to Private: Network settings → {alias} → Network profile type → Private network."),
                    Some("network_settings")));
            }
            Some((alias, "DomainAuthenticated")) => {
                profile = "Domain";
                checks.push(check("network", "warn", "network_domain", json!({ "alias": alias }), "This is a work (domain) network",
                    format!("\"{alias}\" is a managed work network; PipeStory accepts phones only on private (home) networks."), None));
            }
            Some((alias, cat)) => checks.push(check(
                "network",
                "ok",
                "network_private",
                json!({ "alias": alias, "category": cat }),
                "Network is Private",
                format!("\"{alias}\" ({cat})"),
                None,
            )),
            None => checks.push(check(
                "network",
                "warn",
                "network_unknown",
                json!({ "ip": best }),
                "Network profile unknown",
                format!("no Windows network found for {best}"),
                None,
            )),
        }
        let fp = firewall_profile(match profile {
            "Public" => "Public",
            "Domain" => "DomainAuthenticated",
            _ => "Private",
        });
        let blocks: Vec<&Value> = p
            .rules
            .iter()
            .filter(|r| s(r, "action").eq_ignore_ascii_case("block") && covers(r, fp, port))
            .collect();
        let allows = p
            .rules
            .iter()
            .any(|r| s(r, "action").eq_ignore_ascii_case("allow") && covers(r, fp, port));
        // the installer's rule covers home (Private) networks; on a Public network that
        // rule is fine and the network profile is the only thing to fix
        let home_ok =
            p.rules.iter().any(|r| {
                s(r, "action").eq_ignore_ascii_case("allow") && covers(r, "Private", port)
            }) && !p.rules.iter().any(|r| {
                s(r, "action").eq_ignore_ascii_case("block") && covers(r, "Private", port)
            });
        if let Some(b) = blocks.first() {
            checks.push(check("firewall", "fail", "firewall_block", json!({ "rule": s(b, "name") }), "Windows Firewall blocks PipeStory",
                format!("the rule \"{}\" blocks phones (Windows creates it when its firewall question is dismissed). Repair replaces it with the PipeStory rule.", s(b, "name")),
                Some("repair_firewall")));
        } else if allows {
            checks.push(check(
                "firewall",
                "ok",
                "firewall_ok",
                json!({ "port": port, "profile": fp }),
                "Windows Firewall lets phones in",
                format!("TCP {port} on {fp} networks"),
                None,
            ));
        } else if profile == "Public" && home_ok {
            checks.push(check(
                "firewall",
                "ok",
                "firewall_home_ok",
                json!({ "port": port }),
                "Windows Firewall is ready for home networks",
                format!("The PipeStory rule lets phones in on Private networks (TCP {port}). The only problem is that this network is set to Public: use Open network settings above to make it Private."),
                None,
            ));
        } else {
            checks.push(check("firewall", if profile == "Public" { "warn" } else { "fail" }, "firewall_missing", json!({ "profile": fp, "rule": RULE_NAME, "port": port }), "No Windows Firewall rule for PipeStory",
                format!("phones are blocked on {fp} networks. Repair adds the rule \"{RULE_NAME}\" (TCP {port}, Private networks; Windows asks for permission)."),
                Some("repair_firewall")));
        }
    }
    match last_seen {
        Some(l) if connections > 0 => checks.push(check("seen", "ok", "seen_ok", json!({ "from": s(l, "from"), "utc": s(l, "utc"), "outcome": s(l, "outcome"), "count": connections }), "A phone reached this PC",
            format!("last from {} at {}: {} ({connections} connection(s) since PipeStory started)", s(l, "from"), s(l, "utc"), s(l, "outcome")), None)),
        _ => checks.push(check("seen", "warn", "seen_none", json!({}), "No phone has reached this PC yet",
            "since Phone companion started, nothing arrived from a phone. If the phone says \"timed out\", its connection is stopped before it gets here: fix anything red above, make sure the phone is on the same Wi-Fi (not a guest network), with VPN off.".into(), None)),
    }
    let worst = if checks.iter().any(|c| c["status"] == "fail") {
        "fail"
    } else if checks.iter().any(|c| c["status"] == "warn") {
        "warn"
    } else {
        "ok"
    };
    json!({ "status": worst, "checks": checks, "profile": profile })
}

/// The Windows probe (PowerShell, language-neutral JSON). `exe` is the program the
/// firewall rules are for: the app itself, which hosts the sync service.
pub fn probe_script(exe: &str) -> String {
    let exe = exe.replace('\'', "''");
    format!(
        "$ErrorActionPreference='SilentlyContinue'; $app='{exe}'; \
         $rules=@(Get-NetFirewallApplicationFilter -Program $app | Get-NetFirewallRule | Where-Object {{ [string]$_.Direction -eq 'Inbound' }} | ForEach-Object {{ $pf = $_ | Get-NetFirewallPortFilter; [pscustomobject]@{{name=$_.DisplayName; action=[string]$_.Action; enabled=[string]$_.Enabled; profile=[string]$_.Profile; protocol=[string]$pf.Protocol; port=[string]$pf.LocalPort}} }}); \
         $profiles=@(Get-NetConnectionProfile | ForEach-Object {{ [pscustomobject]@{{alias=$_.InterfaceAlias; category=[string]$_.NetworkCategory; ips=@(Get-NetIPAddress -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4 | ForEach-Object {{ $_.IPAddress }})}} }}); \
         [pscustomobject]@{{rules=$rules; profiles=$profiles}} | ConvertTo-Json -Depth 5 -Compress"
    )
}

/// The netsh commands of the Repair button (and the installer): remove every rule for
/// the exe (also block rules from a dismissed Windows prompt), then allow TCP `port`
/// on Private networks.
pub fn repair_commands(exe: &str, port: u16) -> Vec<String> {
    vec![
        format!("netsh advfirewall firewall delete rule name=all program=\"{exe}\""),
        format!("netsh advfirewall firewall add rule name=\"{RULE_NAME}\" dir=in action=allow program=\"{exe}\" protocol=TCP localport={port} profile=private enable=yes"),
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    const PROBE_BLOCKED: &str = r#"{"rules":{"name":"pipestory-app","action":"Block","enabled":"True","profile":"Private","protocol":"TCP","port":"Any"},"profiles":{"alias":"Wi-Fi","category":"Private","ips":"192.168.1.75"}}"#;

    fn ids(v: &Value) -> Vec<(String, String)> {
        v["checks"]
            .as_array()
            .unwrap()
            .iter()
            .map(|c| {
                (
                    c["id"].as_str().unwrap().into(),
                    c["status"].as_str().unwrap().into(),
                )
            })
            .collect()
    }

    fn st(v: &Value, id: &str) -> String {
        ids(v)
            .into_iter()
            .find(|(i, _)| i == id)
            .map(|x| x.1)
            .unwrap_or_default()
    }

    #[test]
    fn a_dismissed_prompt_block_rule_is_found() {
        let p = parse_probe(PROBE_BLOCKED).unwrap();
        let v = assess(
            Some("0.0.0.0:47823"),
            &["192.168.1.75".into()],
            &[("Wi-Fi".into(), "192.168.1.75".into())],
            Some(&p),
            None,
            0,
            47823,
        );
        assert_eq!(st(&v, "firewall"), "fail");
        assert_eq!(st(&v, "network"), "ok");
        assert_eq!(st(&v, "seen"), "warn");
        assert_eq!(v["status"], "fail");
        assert!(v["checks"]
            .as_array()
            .unwrap()
            .iter()
            .any(|c| c["fix"] == "repair_firewall"));
    }

    #[test]
    fn public_network_and_missing_rule() {
        let text = r#"{"rules":[],"profiles":[{"alias":"Wi-Fi","category":"Public","ips":["192.168.1.75"]},{"alias":"vEthernet (WSL)","category":"Private","ips":["172.29.144.1"]}]}"#;
        let p = parse_probe(text).unwrap();
        let v = assess(
            Some("0.0.0.0:47823"),
            &["192.168.1.75".into()],
            &[],
            Some(&p),
            None,
            0,
            47823,
        );
        assert_eq!(st(&v, "network"), "fail");
        assert!(v["checks"]
            .as_array()
            .unwrap()
            .iter()
            .any(|c| c["fix"] == "network_settings"));
        assert_eq!(st(&v, "firewall"), "warn");
        let fw = v["checks"]
            .as_array()
            .unwrap()
            .iter()
            .find(|c| c["id"] == "firewall")
            .unwrap()
            .clone();
        assert_eq!(fw["key"], "firewall_missing");
    }

    #[test]
    fn public_network_with_the_installer_rule_blames_only_the_network() {
        // the owner's case: the rule for Private networks exists, Wi-Fi is set to Public
        let text = r#"{"rules":[{"name":"PipeStory phone companion","action":"Allow","enabled":"True","profile":"Private","protocol":"TCP","port":"47823"}],"profiles":[{"alias":"Wi-Fi","category":"Public","ips":["192.168.1.75"]}]}"#;
        let v = assess(
            Some("0.0.0.0:47823"),
            &["192.168.1.75".into()],
            &[],
            Some(&parse_probe(text).unwrap()),
            None,
            0,
            47823,
        );
        let checks = v["checks"].as_array().unwrap();
        let fw = checks.iter().find(|c| c["id"] == "firewall").unwrap();
        assert_eq!(fw["status"], "ok", "{fw}");
        assert_eq!(fw["key"], "firewall_home_ok");
        assert!(
            fw["fix"].is_null(),
            "no firewall repair: the network is the fix"
        );
        assert!(!fw["title"]
            .as_str()
            .unwrap()
            .contains("No Windows Firewall rule"));
        let net = checks.iter().find(|c| c["id"] == "network").unwrap();
        assert_eq!(net["fix"], "network_settings");
        assert_eq!(net["key"], "network_public");
        assert!(checks
            .iter()
            .all(|c| c["key"].is_string() && c["params"].is_object()));
    }

    #[test]
    fn all_good_after_the_installer_rule() {
        let text = r#"{"rules":[{"name":"PipeStory phone companion","action":"Allow","enabled":"True","profile":"Private","protocol":"TCP","port":"47823"}],"profiles":[{"alias":"Wi-Fi","category":"Private","ips":["192.168.1.75"]}]}"#;
        let p = parse_probe(text).unwrap();
        let seen = json!({"from": "192.168.1.40", "utc": "2026-11-30T12:00:00Z", "outcome": "POST /v1/pair -> 200"});
        let v = assess(
            Some("0.0.0.0:47823"),
            &["192.168.1.75".into()],
            &[],
            Some(&p),
            Some(&seen),
            1,
            47823,
        );
        assert_eq!(v["status"], "ok", "{v}");
        // a rule for another port or a disabled one does not count
        let other = r#"{"rules":[{"name":"x","action":"Allow","enabled":"True","profile":"Domain, Private","protocol":"TCP","port":"8000-8100"},{"name":"y","action":"Allow","enabled":"False","profile":"Any","protocol":"Any","port":"Any"}],"profiles":[]}"#;
        let v = assess(
            Some("0.0.0.0:47823"),
            &["192.168.1.75".into()],
            &[],
            Some(&parse_probe(other).unwrap()),
            None,
            0,
            47823,
        );
        assert_eq!(st(&v, "firewall"), "fail");
    }

    #[test]
    fn without_windows_information() {
        let v = assess(None, &[], &[], None, None, 0, 47823);
        assert_eq!(
            ids(&v),
            vec![
                ("listener".into(), "fail".into()),
                ("seen".into(), "warn".into())
            ]
        );
        assert!(parse_probe("not json").is_none());
        let cmds = repair_commands(r"C:\Program Files\PipeStory\pipestory-app.exe", 47823);
        assert!(
            cmds[1].contains("localport=47823 profile=private")
                && cmds[0].contains("delete rule name=all")
        );
        assert!(probe_script(r"C:\x'y\a.exe").contains("'C:\\x''y\\a.exe'"));
    }
}
