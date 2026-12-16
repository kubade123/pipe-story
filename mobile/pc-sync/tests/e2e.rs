//! The service end to end over real TLS, with a client that pins the certificate by
//! SHA-256 the way the phone does (docs/ANDROID_COMPANION.md §4).

#[path = "../../../app/src-tauri/src/sync/mod.rs"]
#[allow(dead_code)]
mod sync;

use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::Path;
use std::sync::Arc;

use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::pki_types::{CertificateDer, ServerName, UnixTime};
use rustls::{DigitallySignedStruct, SignatureScheme};
use serde_json::{json, Value};

#[derive(Debug)]
struct Pin(String, Arc<rustls::crypto::CryptoProvider>);

impl ServerCertVerifier for Pin {
    fn verify_server_cert(
        &self,
        end: &CertificateDer<'_>,
        _: &[CertificateDer<'_>],
        _: &ServerName<'_>,
        _: &[u8],
        _: UnixTime,
    ) -> Result<ServerCertVerified, rustls::Error> {
        if sync::fingerprint(end.as_ref()) == self.0 {
            Ok(ServerCertVerified::assertion())
        } else {
            Err(rustls::Error::General(
                "certificate does not match the pin".into(),
            ))
        }
    }
    fn verify_tls12_signature(
        &self,
        m: &[u8],
        c: &CertificateDer<'_>,
        d: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls12_signature(m, c, d, &self.1.signature_verification_algorithms)
    }
    fn verify_tls13_signature(
        &self,
        m: &[u8],
        c: &CertificateDer<'_>,
        d: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls13_signature(m, c, d, &self.1.signature_verification_algorithms)
    }
    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        self.1.signature_verification_algorithms.supported_schemes()
    }
}

fn call(
    port: u16,
    pin: &str,
    tls12: bool,
    method: &str,
    path: &str,
    token: Option<&str>,
    body: Option<&Value>,
) -> Result<(u16, Value), String> {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let versions: &[&rustls::SupportedProtocolVersion] = if tls12 {
        &[&rustls::version::TLS12]
    } else {
        &[&rustls::version::TLS13]
    };
    let cfg = rustls::ClientConfig::builder_with_provider(provider.clone())
        .with_protocol_versions(versions)
        .unwrap()
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(Pin(pin.to_string(), provider)))
        .with_no_client_auth();
    let conn = rustls::ClientConnection::new(
        Arc::new(cfg),
        ServerName::try_from("pipestory.local").unwrap(),
    )
    .unwrap();
    let sock = TcpStream::connect(("127.0.0.1", port)).map_err(|e| e.to_string())?;
    let mut s = rustls::StreamOwned::new(conn, sock);
    let b = body.map(|v| v.to_string()).unwrap_or_default();
    let auth = token
        .map(|t| format!("Authorization: Bearer {t}\r\n"))
        .unwrap_or_default();
    let req = format!("{method} {path} HTTP/1.1\r\nHost: x\r\n{auth}Content-Type: application/json\r\nContent-Length: {}\r\n\r\n{b}", b.len());
    s.write_all(req.as_bytes()).map_err(|e| e.to_string())?;
    let mut out = Vec::new();
    let _ = s.read_to_end(&mut out);
    let text = String::from_utf8_lossy(&out).to_string();
    let code: u16 = text
        .split(' ')
        .nth(1)
        .and_then(|c| c.parse().ok())
        .ok_or_else(|| format!("no response: {text:?}"))?;
    let body = text.split_once("\r\n\r\n").map(|x| x.1).unwrap_or("");
    Ok((code, serde_json::from_str(body).unwrap_or(Value::Null)))
}

fn param<'a>(payload: &'a str, k: &str) -> &'a str {
    payload
        .split(['?', '&'])
        .find_map(|kv| kv.strip_prefix(&format!("{k}=")))
        .unwrap()
}

fn home() -> std::path::PathBuf {
    let d = std::env::temp_dir().join(format!("pipestory-sync-test-{}", sync::random_hex(6)));
    std::fs::create_dir_all(d.join("episodes")).unwrap();
    std::fs::write(
        d.join("episodes/index.json"),
        r#"{"episodes":[{"story_date":"2026-11-27","episode_no":1,"title":"Pilot"}]}"#,
    )
    .unwrap();
    std::fs::write(
        d.join("episodes/2026-11-27.json"),
        r#"{"story_date":"2026-11-27","title":"Pilot"}"#,
    )
    .unwrap();
    // M7: one mode page the PC has built
    std::fs::create_dir_all(d.join("episodes/modes")).unwrap();
    std::fs::write(
        d.join("episodes/modes/2026-11-27.data.json"),
        r#"{"mode":"data","commentary":"A typical day."}"#,
    )
    .unwrap();
    d
}

fn lines(p: &Path) -> usize {
    std::fs::read_to_string(p)
        .map(|s| s.lines().count())
        .unwrap_or(0)
}

#[test]
fn pair_sync_read_unpair() {
    let h = home();
    let svc = sync::Service::start(sync::Options {
        home: h.clone(),
        bind: Some("127.0.0.1".parse().unwrap()),
        port: Some(0),
        advertise: Some("10.0.2.2".into()),
        ..Default::default()
    })
    .unwrap();
    let port = svc.addr().port();
    let offer = svc.new_pairing();
    assert!(offer.payload.starts_with("pipestory-pair:v1?h=10.0.2.2&p="));
    assert!(offer.svg.contains("<svg"));
    let (pin, secret) = (
        param(&offer.payload, "f").to_string(),
        param(&offer.payload, "s").to_string(),
    );
    assert_eq!(pin, svc.fingerprint());

    // a different pin: the handshake fails, nothing is sent
    assert!(call(
        port,
        &"00".repeat(32),
        false,
        "GET",
        "/v1/status",
        None,
        None
    )
    .is_err());
    // no token / wrong secret
    assert_eq!(
        call(port, &pin, false, "GET", "/v1/episodes", None, None)
            .unwrap()
            .0,
        401
    );
    let dev = "android-0123456789abcdef";
    let bad = json!({"secret": "nope", "device_id": dev, "device_name": "Pixel"});
    assert_eq!(
        call(port, &pin, false, "POST", "/v1/pair", None, Some(&bad))
            .unwrap()
            .0,
        403
    );

    let ok = json!({"secret": secret, "device_id": dev, "device_name": "Pixel 8", "app_version": "0.5.0"});
    let (code, r) = call(port, &pin, true, "POST", "/v1/pair", None, Some(&ok)).unwrap(); // TLS 1.2 (Android 8/9) works too
    assert_eq!(code, 200, "{r}");
    let token = r["token"].as_str().unwrap().to_string();
    assert_eq!(token.len(), 64);
    // the secret is one-time
    assert_eq!(
        call(port, &pin, false, "POST", "/v1/pair", None, Some(&ok))
            .unwrap()
            .0,
        403
    );
    let saved = std::fs::read_to_string(h.join("sync/devices.json")).unwrap();
    assert!(
        !saved.contains(&token) && saved.contains(&sync::sha256_hex(token.as_bytes())),
        "only the token hash is stored"
    );

    let (code, st) = call(port, &pin, false, "GET", "/v1/status", Some(&token), None).unwrap();
    assert_eq!((code, st["device_name"].as_str()), (200, Some("Pixel 8")));

    let now = sync::store::now_ms();
    let start = now - 3 * 3600 * 1000;
    let batch = json!({"batch_id": "b-0001", "events": [
        {"id": "aa01", "package": "com.instagram.android", "label": "Instagram", "start_ms": start, "end_ms": start + 600_000},
        {"id": "aa02", "package": "com.whatsapp", "label": "WhatsApp\n", "start_ms": start + 700_000, "end_ms": start + 760_000},
        {"id": "aa03", "package": "../../evil", "label": "x", "start_ms": start, "end_ms": start + 1000},
        {"id": "aa04", "package": "com.x.y", "label": "x", "start_ms": start + 1000, "end_ms": start},
    ]});
    let (code, r) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/usage",
        Some(&token),
        Some(&batch),
    )
    .unwrap();
    assert_eq!(
        (code, r["accepted"].as_u64(), r["rejected"].as_u64()),
        (200, Some(2), Some(2)),
        "{r}"
    );
    let file = h
        .join("inbox/android")
        .join(dev)
        .join(format!("usage-{}.jsonl", sync::store::utc_date(start)));
    assert_eq!(lines(&file), 2);
    // a retried batch is not written twice
    let (_, r) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/usage",
        Some(&token),
        Some(&batch),
    )
    .unwrap();
    assert_eq!(r["accepted"].as_u64(), Some(0));
    assert_eq!(lines(&file), 2);
    let first: Value = serde_json::from_str(
        std::fs::read_to_string(&file)
            .unwrap()
            .lines()
            .next()
            .unwrap(),
    )
    .unwrap();
    assert_eq!(
        (first["device_id"].as_str(), first["package"].as_str()),
        (Some(dev), Some("com.instagram.android"))
    );

    // notes land where docs/NOTES_FORMAT.md says: media/<story_date>/note-<recorded>-<hex>.json
    let note = json!({"note_id": "0b7d2f6e-1111-4222-8333-944455556666", "kind": "text", "story_date": "2026-11-27", "recorded_utc": "2026-11-28T01:00:00Z", "text": "The 95 minutes was lunch with the team."});
    assert_eq!(
        call(
            port,
            &pin,
            false,
            "POST",
            "/v1/notes",
            Some(&token),
            Some(&note)
        )
        .unwrap()
        .0,
        200
    );
    let p = h.join("media/2026-11-27/note-20261128T010000Z-0b7d2f6e11114222.json");
    let n: Value = serde_json::from_str(&std::fs::read_to_string(&p).unwrap()).unwrap();
    assert_eq!(
        n["note_id"],
        format!("{dev}-20261128T010000Z-0b7d2f6e11114222")
    );
    assert_eq!(
        (
            n["v"].as_u64(),
            n["kind"].as_str(),
            n["source"].as_str(),
            n["device_id"].as_str()
        ),
        (Some(1), Some("text"), Some("android"), Some(dev))
    );
    assert_eq!(
        (
            n["recorded_utc"].as_str(),
            n["audio"].is_null(),
            n["language"].is_null()
        ),
        (Some("2026-11-28T01:00:00Z"), true, true)
    );
    let (_, r) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/notes",
        Some(&token),
        Some(&note),
    )
    .unwrap();
    assert_eq!(r["duplicate"], true);
    let voice = json!({"note_id": "aa11bb22cc33", "kind": "voice", "story_date": "2026-11-27", "recorded_utc": "2026-11-28T02:00:00Z", "audio_mime": "audio/mp4", "audio_b64": "AAAAGGZ0eXBtcDQy", "duration_sec": 3});
    assert_eq!(
        call(
            port,
            &pin,
            false,
            "POST",
            "/v1/notes",
            Some(&token),
            Some(&voice)
        )
        .unwrap()
        .0,
        200
    );
    let v: Value = serde_json::from_str(
        &std::fs::read_to_string(
            h.join("media/2026-11-27/note-20261128T020000Z-aa11bb22cc33.json"),
        )
        .unwrap(),
    )
    .unwrap();
    assert_eq!(
        (v["audio"].as_str(), v["duration_sec"].as_u64()),
        (Some("note-20261128T020000Z-aa11bb22cc33.m4a"), Some(3))
    );
    assert!(h
        .join("media/2026-11-27/note-20261128T020000Z-aa11bb22cc33.m4a")
        .exists());
    assert!(std::fs::read_dir(h.join("media/2026-11-27"))
        .unwrap()
        .all(|e| !e.unwrap().file_name().to_string_lossy().ends_with(".tmp")));

    // a picture shared from the phone is dropped for the pipeline (JSON last), a repeat is ignored
    let pic = json!({"note_id": "cc33dd44ee55", "kind": "photo", "story_date": "2026-11-27", "recorded_utc": "2026-11-28T03:00:00Z", "image_mime": "image/jpeg", "image_b64": "/9j/4AAQ", "caption": "lunch\nwith the team"});
    for _ in 0..2 {
        assert_eq!(
            call(
                port,
                &pin,
                false,
                "POST",
                "/v1/notes",
                Some(&token),
                Some(&pic)
            )
            .unwrap()
            .0,
            200
        );
    }
    let drop = h.join("media/2026-11-27/phone-photos");
    assert!(drop
        .join("phone-20261128T030000Z-cc33dd44ee55.jpg")
        .exists());
    let m: Value = serde_json::from_str(
        &std::fs::read_to_string(drop.join("phone-20261128T030000Z-cc33dd44ee55.json")).unwrap(),
    )
    .unwrap();
    assert_eq!(
        (m["kind"].as_str(), m["caption"].as_str()),
        (Some("photo"), Some("lunch with the team"))
    );
    let bad = json!({"note_id": "cc33dd44ee66", "kind": "photo", "story_date": "2026-11-27", "recorded_utc": "2026-11-28T03:01:00Z", "image_mime": "text/html", "image_b64": "AAAA"});
    assert_eq!(
        call(
            port,
            &pin,
            false,
            "POST",
            "/v1/notes",
            Some(&token),
            Some(&bad)
        )
        .unwrap()
        .0,
        400
    );

    // 0.14 phone app icons: stored once per package, listed by hash, never twice
    let png: &[u8] = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x60\x00\x00\x00\x60\x08\x06\x00\x00\x00\x00\x00\x00\x00";
    let sha = sync::sha256_hex(png);
    let icon = json!({ "icons": [{ "package": "com.instagram.android", "label": "Instagram", "sha256": sha,
        "png_b64": base64::Engine::encode(&base64::engine::general_purpose::STANDARD, png) }] });
    let (code, r) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/icons",
        Some(&token),
        Some(&icon),
    )
    .unwrap();
    assert_eq!((code, r["stored"].as_u64()), (200, Some(1)), "{r}");
    let (_, r) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/icons",
        Some(&token),
        Some(&icon),
    )
    .unwrap();
    assert_eq!(r["unchanged"].as_u64(), Some(1), "{r}");
    let (_, r) = call(port, &pin, false, "GET", "/v1/icons", Some(&token), None).unwrap();
    assert_eq!(
        r["icons"]["com.instagram.android"].as_str(),
        Some(sha.as_str())
    );
    assert_eq!(
        std::fs::read(h.join("icons/phone/com.instagram.android.png")).unwrap(),
        png
    );
    assert!(
        call(port, &pin, false, "GET", "/v1/icons", None, None)
            .unwrap()
            .0
            == 401
    );

    let (code, eps) = call(port, &pin, false, "GET", "/v1/episodes", Some(&token), None).unwrap();
    assert_eq!(
        (code, eps["episodes"][0]["title"].as_str()),
        (200, Some("Pilot"))
    );
    assert_eq!(
        call(
            port,
            &pin,
            false,
            "GET",
            "/v1/episodes/2026-11-27",
            Some(&token),
            None
        )
        .unwrap()
        .1["title"],
        "Pilot"
    );
    let (code, md) = call(
        port,
        &pin,
        false,
        "GET",
        "/v1/episodes/2026-11-27/modes",
        Some(&token),
        None,
    )
    .unwrap();
    assert_eq!(code, 200);
    assert_eq!(md["modes"]["data"]["commentary"], "A typical day.");
    assert!(md["modes"].get("portfolio").is_none());
    assert_eq!(
        call(
            port,
            &pin,
            false,
            "GET",
            "/v1/episodes/..%2F..%2Fx/modes",
            Some(&token),
            None
        )
        .unwrap()
        .0,
        400
    );
    assert_eq!(
        call(
            port,
            &pin,
            false,
            "GET",
            "/v1/episodes/..%2F..%2Fsync%2Fdevices",
            Some(&token),
            None
        )
        .unwrap()
        .0,
        400
    );

    // unpair from the PC: the token stops working at once
    assert!(sync::unpair(&h, dev));
    assert_eq!(
        call(port, &pin, false, "GET", "/v1/status", Some(&token), None)
            .unwrap()
            .0,
        401
    );
    let log = std::fs::read_to_string(h.join("logs/sync.log")).unwrap();
    assert!(
        log.contains("paired android-0123456789abcdef (Pixel 8)")
            && log.contains("wrong code")
            && log.contains("unpaired")
    );
    assert!(
        !log.contains(&token) && !log.contains(&secret),
        "no secrets in the log"
    );
    svc.stop();
    let _ = std::fs::remove_dir_all(&h);
}

#[test]
fn wrong_secrets_close_pairing_and_attempts_are_limited() {
    let h = home();
    let svc = sync::Service::start(sync::Options {
        home: h.clone(),
        bind: Some("127.0.0.1".parse().unwrap()),
        port: Some(0),
        advertise: None,
        ..Default::default()
    })
    .unwrap();
    let port = svc.addr().port();
    let offer = svc.new_pairing();
    let pin = param(&offer.payload, "f").to_string();
    let bad = json!({"secret": "x", "device_id": "android-00000000000000ff"});
    let codes: Vec<u16> = (0..6)
        .map(|_| {
            call(port, &pin, false, "POST", "/v1/pair", None, Some(&bad))
                .unwrap()
                .0
        })
        .collect();
    assert_eq!(codes, vec![403, 403, 403, 403, 403, 429]);
    svc.stop();
    let _ = std::fs::remove_dir_all(&h);
}

#[test]
fn refuses_public_bind_address() {
    let e = sync::Service::start(sync::Options {
        home: home(),
        bind: Some("8.8.8.8".parse().unwrap()),
        port: Some(0),
        advertise: None,
        ..Default::default()
    })
    .err()
    .unwrap();
    assert!(e.contains("not a private"), "{e}");
}

#[test]
fn default_listens_on_all_networks_and_offers_ranked_addresses() {
    // no bind/advertise: every IPv4 interface, the QR offers this machine's private addresses
    let r = sync::Service::start(sync::Options {
        home: home(),
        bind: None,
        port: Some(0),
        advertise: None,
        ..Default::default()
    });
    let svc = match r {
        Ok(s) => s,
        Err(e) if e.contains("no private network address") => return, // a machine with only public/loopback addresses
        Err(e) => panic!("{e}"),
    };
    assert!(svc.addr().ip().is_unspecified(), "{}", svc.addr());
    let offer = svc.new_pairing();
    let h = param(&offer.payload, "h").to_string();
    assert_eq!(h, svc.advertised()[0]);
    let ip: std::net::IpAddr = h.parse().unwrap();
    assert!(sync::net::is_local(&ip) && !ip.is_loopback(), "{h}");
    if svc.advertised().len() > 1 {
        assert!(offer.payload.contains("&a="), "{}", offer.payload);
    }
    // the phone reaches it on the advertised address
    let pin = param(&offer.payload, "f").to_string();
    let ctx = svc.addr().port();
    drop(std::net::TcpStream::connect((ip, ctx)).expect("the advertised address answers"));
    let _ = pin;
    let mut n = 0;
    for _ in 0..50 {
        n = svc.last_seen().1;
        if n > 0 {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
    assert!(
        n >= 1 && svc.last_seen().0.is_some(),
        "the connection was recorded"
    );
    svc.stop();
}

#[test]
fn a_busy_port_is_an_error_not_another_port() {
    let held = std::net::TcpListener::bind(("127.0.0.1", 0)).unwrap();
    let port = held.local_addr().unwrap().port();
    let e = sync::Service::start(sync::Options {
        home: home(),
        bind: Some("127.0.0.1".parse().unwrap()),
        port: Some(port),
        advertise: None,
        ..Default::default()
    })
    .err()
    .unwrap();
    assert!(e.contains("already used by another program"), "{e}");
}

/// 0.15 music: `/v1/media` stores phone songs only when `[music] phone` is on, says so
/// in `status`, dedupes batches, and leaves the usage files (old phones) untouched.
#[test]
fn phone_music_and_old_phone_compat() {
    let h = home();
    let svc = sync::Service::start(sync::Options {
        home: h.clone(),
        bind: Some("127.0.0.1".parse().unwrap()),
        port: Some(0),
        advertise: Some("10.0.2.2".into()),
        ..Default::default()
    })
    .unwrap();
    let port = svc.addr().port();
    let offer = svc.new_pairing();
    let (pin, secret) = (
        param(&offer.payload, "f").to_string(),
        param(&offer.payload, "s").to_string(),
    );
    let dev = "android-00000000000000bb";
    let ok =
        json!({"secret": secret, "device_id": dev, "device_name": "Pixel", "app_version": "0.9.0"});
    let (code, r) = call(port, &pin, false, "POST", "/v1/pair", None, Some(&ok)).unwrap();
    assert_eq!(code, 200, "{r}");
    let token = r["token"].as_str().unwrap().to_string();
    let t = Some(token.as_str());

    let now = sync::store::now_ms();
    let start = now - 2 * 3600 * 1000;
    let songs = |batch: &str| {
        json!({"batch_id": batch, "tracks": [
            {"id": "ab01", "package": "com.spotify.music", "label": "Spotify", "title": "Sial\n", "artist": "Mahalini", "album": null,
             "start_ms": start, "end_ms": start + 200_000},
            {"id": "ab02", "package": "../../evil", "label": "x", "title": "x", "start_ms": start, "end_ms": start + 1000},
            {"id": "ab03", "package": "com.spotify.music", "label": "Spotify", "title": "  ", "start_ms": start, "end_ms": start + 1000},
            {"id": "ab04", "package": "com.spotify.music", "title": "Backwards", "start_ms": start + 1000, "end_ms": start}
        ]})
    };
    let day = sync::store::utc_date(start);
    let media_file = h
        .join("inbox/android")
        .join(dev)
        .join(format!("media-{day}.jsonl"));

    // off on the PC (the default): nothing is stored, and the phone is told
    let (code, st) = call(port, &pin, false, "GET", "/v1/status", t, None).unwrap();
    assert_eq!((code, st["music"].as_bool()), (200, Some(false)));
    let (code, r) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/media",
        t,
        Some(&songs("0b-01")),
    )
    .unwrap();
    assert_eq!(
        (code, r["accepted"].as_u64(), r["music"].as_bool()),
        (200, Some(0), Some(false)),
        "{r}"
    );
    assert!(!media_file.exists());

    // on: one good song of four
    std::fs::write(
        h.join("pipestory.toml"),
        "[music]\npc = true\nphone = true\n",
    )
    .unwrap();
    let (_, st) = call(port, &pin, false, "GET", "/v1/status", t, None).unwrap();
    assert_eq!(st["music"].as_bool(), Some(true));
    let (code, r) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/media",
        t,
        Some(&songs("0b-02")),
    )
    .unwrap();
    assert_eq!(
        (code, r["accepted"].as_u64(), r["rejected"].as_u64()),
        (200, Some(1), Some(3)),
        "{r}"
    );
    let (_, r) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/media",
        t,
        Some(&songs("0b-02")),
    )
    .unwrap();
    assert_eq!(r["batch"].as_str(), Some("already received"));
    assert_eq!(lines(&media_file), 1);
    let line: Value =
        serde_json::from_str(std::fs::read_to_string(&media_file).unwrap().trim()).unwrap();
    assert_eq!(line["title"], "Sial");
    assert_eq!(line["artist"], "Mahalini");
    assert_eq!(line["device_id"], dev);
    assert!(line["album"].is_null());

    // an old phone: only usage, exactly as before; the usage file never holds songs
    let usage = json!({"batch_id": "0c-01", "events": [
        {"id": "cc01", "package": "com.instagram.android", "label": "Instagram", "start_ms": start, "end_ms": start + 600_000}]});
    let (code, r) = call(port, &pin, false, "POST", "/v1/usage", t, Some(&usage)).unwrap();
    assert_eq!((code, r["accepted"].as_u64()), (200, Some(1)));
    let usage_file = h
        .join("inbox/android")
        .join(dev)
        .join(format!("usage-{day}.jsonl"));
    assert_eq!(lines(&usage_file), 1);
    assert!(!std::fs::read_to_string(&usage_file)
        .unwrap()
        .contains("Sial"));
    svc.stop();
    let _ = std::fs::remove_dir_all(&h);
}

/// Health Connect: `/v1/health` stores sleep and hourly steps only when `[health] phone`
/// is on, dedupes batches and rejects bad records.
#[test]
fn phone_health() {
    let h = home();
    let svc = sync::Service::start(sync::Options {
        home: h.clone(),
        bind: Some("127.0.0.1".parse().unwrap()),
        port: Some(0),
        advertise: Some("10.0.2.2".into()),
        ..Default::default()
    })
    .unwrap();
    let port = svc.addr().port();
    let offer = svc.new_pairing();
    let (pin, secret) = (
        param(&offer.payload, "f").to_string(),
        param(&offer.payload, "s").to_string(),
    );
    let dev = "android-00000000000000cc";
    let ok = json!({"secret": secret, "device_id": dev, "device_name": "Pixel", "app_version": "0.29.0"});
    let (_, r) = call(port, &pin, false, "POST", "/v1/pair", None, Some(&ok)).unwrap();
    let token = r["token"].as_str().unwrap().to_string();
    let t = Some(token.as_str());

    let now = sync::store::now_ms();
    let start = now - 9 * 3600 * 1000;
    let body = |batch: &str| {
        json!({"batch_id": batch,
        "sleep": [
            {"id": "aa01", "start_ms": start, "end_ms": start + 6 * 3600 * 1000},
            {"id": "aa02", "start_ms": start + 1000, "end_ms": start}
        ],
        "steps": [
            {"id": "bb01", "start_ms": start, "end_ms": start + 3600 * 1000, "count": 2000},
            {"id": "bb02", "start_ms": start, "end_ms": start + 3600 * 1000}
        ]})
    };
    let file = h
        .join("inbox/android")
        .join(dev)
        .join(format!("health-{}.jsonl", sync::store::utc_date(start)));
    let send = |b: &str| call(port, &pin, false, "POST", "/v1/health", t, Some(&body(b))).unwrap();

    let (code, r) = send("0d-01");
    assert_eq!(
        (code, r["accepted"].as_u64(), r["health"].as_bool()),
        (200, Some(0), Some(false)),
        "{r}"
    );
    assert!(!file.exists());

    std::fs::write(h.join("pipestory.toml"), "[health]\nphone = true\n").unwrap();
    let (code, r) = send("0d-02");
    assert_eq!(
        (code, r["accepted"].as_u64(), r["rejected"].as_u64()),
        (200, Some(2), Some(2)),
        "{r}"
    );
    let (_, r) = send("0d-02");
    assert_eq!(r["batch"].as_str(), Some("already received"));
    assert_eq!(lines(&file), 2);
    let text = std::fs::read_to_string(&file).unwrap();
    assert!(
        text.contains("\"type\":\"sleep\"") && text.contains("\"count\":2000"),
        "{text}"
    );
    svc.stop();
    let _ = std::fs::remove_dir_all(&h);
}

/// 0.16 pause: the phone reads the PC's pause for both sides, pauses or resumes over the
/// same TLS channel, and an unknown call (what a PC before 0.16 does with /v1/pause) is
/// a plain 404 the phone ignores.
#[test]
fn pause_both_ways() {
    let h = home();
    let svc = sync::Service::start(sync::Options {
        home: h.clone(),
        bind: Some("127.0.0.1".parse().unwrap()),
        port: Some(0),
        advertise: Some("10.0.2.2".into()),
        ..Default::default()
    })
    .unwrap();
    let port = svc.addr().port();
    let offer = svc.new_pairing();
    let (pin, secret) = (
        param(&offer.payload, "f").to_string(),
        param(&offer.payload, "s").to_string(),
    );
    let dev = "android-00000000000000cc";
    let ok = json!({"secret": secret, "device_id": dev, "device_name": "Pixel", "app_version": "0.12.0"});
    let (_, r) = call(port, &pin, false, "POST", "/v1/pair", None, Some(&ok)).unwrap();
    let token = r["token"].as_str().unwrap().to_string();
    let t = Some(token.as_str());

    let (code, st) = call(port, &pin, false, "GET", "/v1/pause", t, None).unwrap();
    assert_eq!(code, 200, "{st}");
    assert_eq!(
        (
            st["pc"]["paused"].as_bool(),
            st["phone"]["paused"].as_bool()
        ),
        (Some(false), Some(false))
    );

    // PC + phone paused on the PC for 15 minutes: the phone sees both
    let now = sync::store::now_ms();
    sync::pause::apply(
        &h,
        sync::pause::Scope::Both,
        Some(Some(now + 900_000)),
        "pc",
        now,
        now,
    )
    .unwrap();
    let (_, st) = call(port, &pin, false, "GET", "/v1/pause", t, None).unwrap();
    assert_eq!(st["phone"]["paused"].as_bool(), Some(true));
    assert_eq!(
        st["phone"]["until_ms"].as_u64(),
        Some((now + 900_000) / 1000 * 1000),
        "whole seconds in the file"
    );
    let seen = st["phone"]["updated_ms"].as_u64().unwrap();

    // the phone resumes the PC only
    let (code, st) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/pause",
        t,
        Some(&json!({"scope": "pc", "action": "resume"})),
    )
    .unwrap();
    assert_eq!(code, 200, "{st}");
    assert_eq!(
        (
            st["pc"]["paused"].as_bool(),
            st["phone"]["paused"].as_bool()
        ),
        (Some(false), Some(true))
    );
    assert_eq!(
        st["phone"]["updated_ms"].as_u64(),
        Some(seen),
        "the phone's side did not change"
    );
    assert!(!h.join("pause_until").exists());

    // the phone pauses only itself, until resumed
    let (_, st) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/pause",
        t,
        Some(&json!({"scope": "phone", "action": "pause", "until_ms": null, "at_ms": now})),
    )
    .unwrap();
    assert_eq!(st["phone"]["forever"].as_bool(), Some(true));
    assert_eq!(st["pc"]["paused"].as_bool(), Some(false));

    let (code, _) = call(
        port,
        &pin,
        false,
        "POST",
        "/v1/pause",
        t,
        Some(&json!({"scope": "tv", "action": "pause"})),
    )
    .unwrap();
    assert_eq!(code, 400);
    let (code, _) = call(port, &pin, false, "GET", "/v1/pause", None, None).unwrap();
    assert_eq!(code, 401);
    let (code, _) = call(port, &pin, false, "GET", "/v1/no-such-call", t, None).unwrap();
    assert_eq!(code, 404);
    assert!(
        std::fs::read_to_string(h.join("pause_log.jsonl"))
            .unwrap()
            .lines()
            .count()
            >= 4
    );
    svc.stop();
    let _ = std::fs::remove_dir_all(&h);
}

#[test]
fn stats_pages_and_icons_for_the_phone() {
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;
    let h = home();
    let exports = Arc::new(AtomicUsize::new(0));
    let e2 = exports.clone();
    let hooks = sync::Hooks {
        // the desktop app runs `pipestory stats export`; here it writes the files itself
        stats: Box::new({
            let h = h.clone();
            move |wait| {
                e2.fetch_add(1, Ordering::SeqCst);
                if wait {
                    let d = h.join("stats").join("phone");
                    std::fs::create_dir_all(&d).unwrap();
                    std::fs::write(d.join("index.json"), r#"{"v":1,"generated_utc":"2026-11-29T10:00:00Z","today":"2026-11-29","language":"en","pages":{"day":{"2026-11-29":"abc"},"week":{},"month":{}}}"#).unwrap();
                    std::fs::write(
                        d.join("day.2026-11-29.json"),
                        r#"{"period":{"kind":"day"}}"#,
                    )
                    .unwrap();
                }
            }
        }),
        icons: Box::new(|apps, _n, sites| {
            json!({"apps": apps.iter().map(|a| (a.clone(), json!("data:image/png;base64,AA"))).collect::<serde_json::Map<_, _>>(),
                   "names": {}, "sites": {"x.com": sites.len()}})
        }),
    };
    let svc = sync::Service::start(sync::Options {
        home: h.clone(),
        bind: Some("127.0.0.1".parse().unwrap()),
        port: Some(0),
        advertise: Some("10.0.2.2".into()),
        hooks: Some(Arc::new(hooks)),
        ..Default::default()
    })
    .unwrap();
    let port = svc.addr().port();
    let offer = svc.new_pairing();
    let (pin, secret) = (
        param(&offer.payload, "f").to_string(),
        param(&offer.payload, "s").to_string(),
    );
    let ok = json!({"secret": secret, "device_id": "android-00000000000000dd", "device_name": "Pixel", "app_version": "0.13.0"});
    let (_, r) = call(port, &pin, false, "POST", "/v1/pair", None, Some(&ok)).unwrap();
    let token = r["token"].as_str().unwrap().to_string();
    let t = Some(token.as_str());

    // nothing exported yet: the service asks the app to export and waits for it
    let (code, idx) = call(port, &pin, false, "GET", "/v1/stats", t, None).unwrap();
    assert_eq!(code, 200, "{idx}");
    assert_eq!(idx["pages"]["day"]["2026-11-29"], "abc");
    assert_eq!(exports.load(Ordering::SeqCst), 1);
    // fresh pages are not exported again
    call(port, &pin, false, "GET", "/v1/stats", t, None).unwrap();
    assert_eq!(exports.load(Ordering::SeqCst), 1);

    let (code, p) = call(
        port,
        &pin,
        false,
        "GET",
        "/v1/stats/day.2026-11-29",
        t,
        None,
    )
    .unwrap();
    assert_eq!((code, p["period"]["kind"].as_str()), (200, Some("day")));
    for bad in [
        "/v1/stats/day.2026-11-30",
        "/v1/stats/..%2Findex",
        "/v1/stats/year.2026-11-29",
        "/v1/stats/day.2026-11-29.json",
    ] {
        let (code, _) = call(port, &pin, false, "GET", bad, t, None).unwrap();
        assert!(code == 404 || code == 400, "{bad} -> {code}");
    }
    assert_eq!(
        call(port, &pin, false, "GET", "/v1/stats", None, None)
            .unwrap()
            .0,
        401
    );
    assert_eq!(
        call(
            port,
            &pin,
            false,
            "GET",
            "/v1/stats/day.2026-11-29",
            None,
            None
        )
        .unwrap()
        .0,
        401
    );

    let ask =
        json!({"apps": ["Code.exe", "com.instagram.android"], "names": [], "sites": ["x.com"]});
    let (code, r) = call(port, &pin, false, "POST", "/v1/icons/find", t, Some(&ask)).unwrap();
    assert_eq!(code, 200, "{r}");
    assert_eq!(r["apps"]["Code.exe"], "data:image/png;base64,AA");
    assert_eq!(r["sites"]["x.com"], 1);
    assert_eq!(
        call(
            port,
            &pin,
            false,
            "POST",
            "/v1/icons/find",
            None,
            Some(&ask)
        )
        .unwrap()
        .0,
        401
    );
    svc.stop();
}

#[test]
fn bet_sides_and_ratings_from_the_phone() {
    let h = home();
    let svc = sync::Service::start(sync::Options {
        home: h.clone(),
        bind: Some("127.0.0.1".parse().unwrap()),
        port: Some(0),
        advertise: Some("10.0.2.2".into()),
        ..Default::default()
    })
    .unwrap();
    let port = svc.addr().port();
    let offer = svc.new_pairing();
    let (pin, secret) = (
        param(&offer.payload, "f").to_string(),
        param(&offer.payload, "s").to_string(),
    );
    let ok = json!({"secret": secret, "device_id": "android-00000000000000ee", "device_name": "Pixel", "app_version": "0.24.0"});
    let (_, r) = call(port, &pin, false, "POST", "/v1/pair", None, Some(&ok)).unwrap();
    let token = r["token"].as_str().unwrap().to_string();
    let t = Some(token.as_str());

    // the same bearer auth as everything else
    let (code, _) = call(port, &pin, false, "GET", "/v1/feedback", None, None).unwrap();
    assert_eq!(code, 401);
    let (code, _) = call(port, &pin, false, "GET", "/v1/feedback", Some("nope"), None).unwrap();
    assert_eq!(code, 401);

    let (code, r) = call(port, &pin, false, "GET", "/v1/feedback", t, None).unwrap();
    assert_eq!(code, 200, "{r}");
    assert!(r["days"].is_object() && r["sides"].is_object() && r["ratings"].is_object());

    let tap = json!({"changes":[
        {"kind":"side","date":"2026-11-29","side":"agree","updated_ms":1_700_000_000_000u64},
        {"kind":"rating","date":"2026-11-29","rating":"so","reasons":["too_long"],"updated_ms":1_700_000_000_001u64}
    ]});
    let (code, r) = call(port, &pin, false, "POST", "/v1/feedback", t, Some(&tap)).unwrap();
    assert_eq!(code, 200, "{r}");
    assert_eq!(r["sides"]["2026-11-29"], "agree");
    assert_eq!(r["ratings"]["2026-11-29"]["reasons"], json!(["too_long"]));
    // sending it again (a retry after a lost answer) is harmless
    let (code, r2) = call(port, &pin, false, "POST", "/v1/feedback", t, Some(&tap)).unwrap();
    assert_eq!(code, 200);
    assert_eq!(r2["ratings"], r["ratings"]);

    let bad = json!({"changes":[{"kind":"side","date":"../../x","side":"agree","updated_ms":1}]});
    let (code, _) = call(port, &pin, false, "POST", "/v1/feedback", t, Some(&bad)).unwrap();
    assert_eq!(code, 400);
}
