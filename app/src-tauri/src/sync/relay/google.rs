//! Google sign-in for the desktop (docs/RELAY.md §8, docs/GOOGLE_SETUP.md): the OAuth 2.0
//! installed-app flow with the system browser, a loopback redirect on 127.0.0.1 and PKCE
//! (S256). Scopes are incremental (`include_granted_scopes`): the relay asks for
//! `drive.appdata` only; Calendar (`sync/calendar.rs`) adds its scope to the same sign-in.
//!
//! The refresh token is kept in `<data folder>/google/account.json`, wrapped like the
//! relay key (DPAPI on Windows, `protect.rs`). Nothing here logs a token.

use std::io::Write;
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use base64::engine::general_purpose::URL_SAFE_NO_PAD as B64URL;
use base64::Engine;
use serde_json::{json, Value};

use super::super::store::{now_ms, read_json};
use super::backend::{BackendError, ErrorKind};
use super::crypto::random_bytes;
use super::protect;

pub const SCOPE_DRIVE_APPDATA: &str = "https://www.googleapis.com/auth/drive.appdata";
/// Asked once, only to show which account is connected.
pub const SCOPE_ID: [&str; 2] = ["openid", "email"];
/// How long the browser sign-in may take.
pub const SIGN_IN_TIMEOUT: Duration = Duration::from_secs(5 * 60);

#[derive(Clone, Debug)]
pub struct Endpoints {
    pub auth: String,
    pub token: String,
    pub revoke: String,
}

impl Default for Endpoints {
    fn default() -> Self {
        Endpoints {
            auth: "https://accounts.google.com/o/oauth2/v2/auth".into(),
            token: "https://oauth2.googleapis.com/token".into(),
            revoke: "https://oauth2.googleapis.com/revoke".into(),
        }
    }
}

/// The OAuth client: the owner's own (Settings › Advanced) first, else the one built in.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Client {
    pub id: String,
    pub secret: String,
    /// `own` | `built_in`
    pub source: &'static str,
}

fn dir(home: &Path) -> PathBuf {
    home.join("google")
}

fn account_path(home: &Path) -> PathBuf {
    dir(home).join("account.json")
}

fn own_client_path(home: &Path) -> PathBuf {
    dir(home).join("client.json")
}

/// `built_in` = `(option_env!("GOOGLE_OAUTH_CLIENT_ID"), option_env!(…SECRET))` of the app build.
pub fn client(home: &Path, built_in: (Option<&str>, Option<&str>)) -> Option<Client> {
    if let Some(v) = read_json(&own_client_path(home)) {
        let id = v["id"].as_str().unwrap_or("").trim().to_string();
        let secret = protect::unprotect(&v["secret"])
            .and_then(|s| String::from_utf8(s).ok())
            .unwrap_or_default();
        if !id.is_empty() {
            return Some(Client {
                id,
                secret,
                source: "own",
            });
        }
    }
    match built_in {
        (Some(id), secret) if !id.trim().is_empty() => Some(Client {
            id: id.trim().into(),
            secret: secret.unwrap_or("").trim().into(),
            source: "built_in",
        }),
        _ => None,
    }
}

/// Settings › Advanced: use the owner's own OAuth client (empty id = back to the built-in one).
pub fn set_own_client(home: &Path, id: &str, secret: &str) -> Result<(), String> {
    if id.trim().is_empty() {
        let _ = std::fs::remove_file(own_client_path(home));
        return Ok(());
    }
    if !id.trim().ends_with(".apps.googleusercontent.com") {
        return Err(
            "That is not a Google OAuth client ID (it ends with .apps.googleusercontent.com)."
                .into(),
        );
    }
    let doc =
        json!({"v": 1, "id": id.trim(), "secret": protect::protect(secret.trim().as_bytes())?});
    protect::write_private(&own_client_path(home), doc.to_string().as_bytes())
        .map_err(|e| e.to_string())
}

/// What Settings shows: `{email, scopes, connected_ms, client}`, or None (not connected).
pub fn account(home: &Path) -> Option<Value> {
    let v = read_json(&account_path(home))?;
    v["refresh"].is_object().then(|| {
        json!({"email": v["email"], "scopes": v["scopes"], "connected_ms": v["connected_ms"], "client": v["client"]})
    })
}

pub fn has_scope(home: &Path, scope: &str) -> bool {
    account(home).is_some_and(|a| {
        a["scopes"]
            .as_array()
            .is_some_and(|s| s.iter().any(|x| x.as_str() == Some(scope)))
    })
}

fn refresh_token(home: &Path) -> Option<String> {
    let v = read_json(&account_path(home))?;
    String::from_utf8(protect::unprotect(&v["refresh"])?).ok()
}

pub fn url_encode(s: &str) -> String {
    s.bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                (b as char).to_string()
            }
            _ => format!("%{b:02X}"),
        })
        .collect()
}

fn url_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        match b[i] {
            b'+' => out.push(b' '),
            b'%' if i + 2 < b.len() => match u8::from_str_radix(&s[i + 1..i + 3], 16) {
                Ok(x) => {
                    out.push(x);
                    i += 2;
                }
                Err(_) => out.push(b'%'),
            },
            c => out.push(c),
        }
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

/// `a=1&b=2` -> value of `key`.
fn query_param(query: &str, key: &str) -> Option<String> {
    query
        .split('&')
        .filter_map(|kv| kv.split_once('='))
        .find(|(k, _)| *k == key)
        .map(|(_, v)| url_decode(v))
}

/// PKCE (RFC 7636): `(verifier, S256 challenge)`.
pub fn pkce() -> (String, String) {
    let verifier = B64URL.encode(random_bytes::<32>());
    let challenge = challenge_of(&verifier);
    (verifier, challenge)
}

pub fn challenge_of(verifier: &str) -> String {
    B64URL.encode(ring::digest::digest(&ring::digest::SHA256, verifier.as_bytes()).as_ref())
}

fn agent() -> ureq::Agent {
    ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(15))
        .timeout(Duration::from_secs(120))
        .build()
}

/// A transport error or a Google answer -> a backend error in plain words.
pub fn http_error(e: ureq::Error) -> BackendError {
    match e {
        ureq::Error::Status(code, resp) => {
            let body = resp.into_string().unwrap_or_default();
            let kind = match code {
                401 => ErrorKind::Auth,
                400 if body.contains("invalid_grant") => ErrorKind::Auth,
                403 if body.contains("storageQuotaExceeded") => ErrorKind::Full,
                403 if body.contains("ateLimitExceeded") => ErrorKind::Offline,
                404 => ErrorKind::NotFound,
                429 | 500..=599 => ErrorKind::Offline,
                _ => ErrorKind::Other,
            };
            let msg = match kind {
                ErrorKind::Auth => "Google sign-in expired: connect again".to_string(),
                ErrorKind::Full => "Google Drive is full".to_string(),
                ErrorKind::Offline => format!("Google is not answering right now ({code})"),
                _ => format!("Google answered {code}"),
            };
            BackendError::new(kind, msg)
        }
        ureq::Error::Transport(_) => {
            BackendError::new(ErrorKind::Offline, "No internet connection")
        }
    }
}

/// The email in an ID token (shown only; its signature is not needed for that).
fn email_of(id_token: &str) -> Option<String> {
    let payload = id_token.split('.').nth(1)?;
    let v: Value =
        serde_json::from_slice(&B64URL.decode(payload.trim_end_matches('=')).ok()?).ok()?;
    v["email"].as_str().map(str::to_string)
}

/// Wait for the browser to come back to `http://127.0.0.1:<port>/?code=…&state=…`.
fn wait_for_code(listener: &TcpListener, state: &str, deadline: Instant) -> Result<String, String> {
    listener.set_nonblocking(true).map_err(|e| e.to_string())?;
    loop {
        if Instant::now() > deadline {
            return Err("The Google sign-in took too long. Try again.".into());
        }
        let (mut s, _) = match listener.accept() {
            Ok(x) => x,
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                std::thread::sleep(Duration::from_millis(100));
                continue;
            }
            Err(e) => return Err(e.to_string()),
        };
        let _ = s.set_nonblocking(false);
        let _ = s.set_read_timeout(Some(Duration::from_secs(10)));
        let Ok(req) = super::super::http::read_request(&mut s, |_| 0, |_, _| false) else {
            continue;
        };
        let query = req.path.split_once('?').map(|x| x.1).unwrap_or("");
        let page = |s: &mut TcpStream, text: &str| {
            let html = format!("<!doctype html><meta charset=utf-8><title>PipeStory</title><body style=\"font-family:sans-serif;padding:3em\"><p>{text}</p></body>");
            let _ = write!(
                s,
                "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{html}",
                html.len()
            );
        };
        if query_param(query, "state").as_deref() != Some(state) {
            // a favicon request or a stranger: not our answer
            let _ = write!(
                s,
                "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            );
            continue;
        }
        if let Some(e) = query_param(query, "error") {
            page(
                &mut s,
                "PipeStory was not connected. You can close this tab.",
            );
            return Err(if e == "access_denied" {
                "Google sign-in was cancelled.".into()
            } else {
                format!("Google sign-in failed ({e}).")
            });
        }
        let Some(code) = query_param(query, "code") else {
            continue;
        };
        page(&mut s, "PipeStory is connected to your Google account. You can close this tab and go back to PipeStory.");
        return Ok(code);
    }
}

/// Sign in with the browser and keep the refresh token. `scopes`: what the feature needs
/// now (Google keeps the earlier ones: `include_granted_scopes`). Returns [`account`].
pub fn connect(
    home: &Path,
    client: &Client,
    scopes: &[&str],
    ep: &Endpoints,
    open: &dyn Fn(&str) -> Result<(), String>,
    timeout: Duration,
) -> Result<Value, String> {
    let listener = TcpListener::bind("127.0.0.1:0").map_err(|e| e.to_string())?;
    let port = listener.local_addr().map_err(|e| e.to_string())?.port();
    let redirect = format!("http://127.0.0.1:{port}/");
    let (verifier, challenge) = pkce();
    let state = super::crypto::hex(&random_bytes::<16>());
    let mut all: Vec<&str> = SCOPE_ID.to_vec();
    all.extend_from_slice(scopes);
    let before = account(home);
    let mut url = format!(
        "{}?client_id={}&redirect_uri={}&response_type=code&scope={}&code_challenge={}&code_challenge_method=S256&state={}&access_type=offline&prompt=consent&include_granted_scopes=true",
        ep.auth,
        url_encode(&client.id),
        url_encode(&redirect),
        url_encode(&all.join(" ")),
        challenge,
        state
    );
    let email = before.as_ref().and_then(|a| a["email"].as_str());
    if let Some(e) = email {
        url.push_str(&format!("&login_hint={}", url_encode(e)));
    }
    open(&url)?;
    let code = wait_for_code(&listener, &state, Instant::now() + timeout)?;
    let mut form = vec![
        ("code", code.as_str()),
        ("client_id", client.id.as_str()),
        ("redirect_uri", redirect.as_str()),
        ("grant_type", "authorization_code"),
        ("code_verifier", verifier.as_str()),
    ];
    if !client.secret.is_empty() {
        form.push(("client_secret", client.secret.as_str()));
    }
    let resp = agent()
        .post(&ep.token)
        .send_form(&form)
        .map_err(|e| http_error(e).msg)?;
    let tok: Value = serde_json::from_str(&resp.into_string().map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let refresh = tok["refresh_token"]
        .as_str()
        .ok_or("Google gave no refresh token. Remove PipeStory's access in your Google account, then connect again.")?;
    let granted: Vec<String> = tok["scope"]
        .as_str()
        .unwrap_or("")
        .split(' ')
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .collect();
    if scopes.iter().any(|s| !granted.iter().any(|g| g == s)) {
        return Err("Google did not allow that access. Connect again and tick every box.".into());
    }
    // one sign-in for every feature: another account would move Sync & backup with it
    let now_email = tok["id_token"].as_str().and_then(email_of);
    if let (Some(old), Some(new)) = (email, now_email.as_deref()) {
        if old != new {
            return Err(format!(
                "PipeStory is already connected as {old}. Use that account, or disconnect it first."
            ));
        }
    }
    let doc = json!({
        "v": 1,
        "email": now_email,
        "scopes": granted,
        "connected_ms": now_ms(),
        "client": client.source,
        "refresh": protect::protect(refresh.as_bytes())?,
    });
    protect::write_private(&account_path(home), doc.to_string().as_bytes())
        .map_err(|e| format!("cannot save the sign-in: {e}"))?;
    account(home).ok_or_else(|| "cannot read the sign-in back".into())
}

/// Stop using a granted scope (Google cannot take back just one).
pub fn drop_scope(home: &Path, scope: &str) {
    let Some(mut v) = read_json(&account_path(home)) else {
        return;
    };
    if let Some(s) = v["scopes"].as_array_mut() {
        s.retain(|x| x.as_str() != Some(scope));
        let _ = protect::write_private(&account_path(home), v.to_string().as_bytes());
    }
}

/// Revoke at Google (best effort) and forget the sign-in here.
pub fn disconnect(home: &Path, ep: &Endpoints) {
    if let Some(t) = refresh_token(home) {
        let _ = agent().post(&ep.revoke).send_form(&[("token", t.as_str())]);
    }
    let _ = std::fs::remove_file(account_path(home));
}

/// Access tokens for API calls: refreshed when they expire, cached in memory only.
pub struct Tokens {
    home: PathBuf,
    client: Client,
    ep: Endpoints,
    cache: Mutex<Option<(String, u64)>>,
}

impl Tokens {
    pub fn new(home: &Path, client: Client, ep: Endpoints) -> Tokens {
        Tokens {
            home: home.to_path_buf(),
            client,
            ep,
            cache: Mutex::new(None),
        }
    }

    pub fn access_token(&self) -> Result<String, BackendError> {
        let now = now_ms();
        if let Ok(c) = self.cache.lock() {
            if let Some((t, exp)) = c.as_ref() {
                if *exp > now + 60_000 {
                    return Ok(t.clone());
                }
            }
        }
        let refresh = refresh_token(&self.home)
            .ok_or_else(|| BackendError::new(ErrorKind::Auth, "Not connected to Google"))?;
        let mut form = vec![
            ("refresh_token", refresh.as_str()),
            ("client_id", self.client.id.as_str()),
            ("grant_type", "refresh_token"),
        ];
        if !self.client.secret.is_empty() {
            form.push(("client_secret", self.client.secret.as_str()));
        }
        let resp = agent()
            .post(&self.ep.token)
            .send_form(&form)
            .map_err(http_error)?;
        let tok: Value =
            serde_json::from_str(&resp.into_string().unwrap_or_default()).map_err(|_| {
                BackendError::new(ErrorKind::Offline, "Google gave an unreadable answer")
            })?;
        let t = tok["access_token"]
            .as_str()
            .ok_or_else(|| {
                BackendError::new(ErrorKind::Auth, "Google sign-in expired: connect again")
            })?
            .to_string();
        let exp = now + tok["expires_in"].as_u64().unwrap_or(3600) * 1000;
        if let Ok(mut c) = self.cache.lock() {
            *c = Some((t.clone(), exp));
        }
        Ok(t)
    }

    /// After a 401: the next call refreshes.
    pub fn forget(&self) {
        if let Ok(mut c) = self.cache.lock() {
            *c = None;
        }
    }
}

/// For other modules' tests: a query value.
#[cfg(test)]
pub fn tests_query(query: &str, key: &str) -> Option<String> {
    query_param(query, key)
}

/// For other modules' tests: a stored sign-in with these scopes.
#[cfg(test)]
pub fn tests_store_account(home: &Path, refresh: &str, scopes: &[&str]) {
    let doc = json!({"v": 1, "email": "t@example.com", "scopes": scopes, "refresh": protect::protect(refresh.as_bytes()).unwrap()});
    protect::write_private(&account_path(home), doc.to_string().as_bytes()).unwrap();
}

/// For other modules' tests: a stored sign-in with this refresh token.
#[cfg(test)]
pub fn tests_store_refresh(home: &Path, refresh: &str) {
    tests_store_account(home, refresh, &[SCOPE_DRIVE_APPDATA]);
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read;

    #[test]
    fn pkce_matches_rfc7636() {
        assert_eq!(
            challenge_of("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
            "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        );
        let (v, c) = pkce();
        assert_eq!(v.len(), 43);
        assert_eq!(c, challenge_of(&v));
        assert_eq!(url_decode("a%2Fb+c%3D"), "a/b c=");
        assert_eq!(
            query_param("x=1&code=4%2F0Ab&state=s", "code").as_deref(),
            Some("4/0Ab")
        );
    }

    #[test]
    fn own_client_wins_over_built_in() {
        let h = std::env::temp_dir().join(format!("ps-google-client-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&h);
        assert!(client(&h, (None, None)).is_none());
        assert!(client(&h, (Some(""), Some("x"))).is_none());
        assert_eq!(
            client(&h, (Some("b.apps.googleusercontent.com"), Some("s")))
                .unwrap()
                .source,
            "built_in"
        );
        assert!(set_own_client(&h, "not-a-client", "x").is_err());
        set_own_client(&h, "own.apps.googleusercontent.com", "sec").unwrap();
        let c = client(&h, (Some("b.apps.googleusercontent.com"), None)).unwrap();
        assert_eq!(
            (c.id.as_str(), c.secret.as_str(), c.source),
            ("own.apps.googleusercontent.com", "sec", "own")
        );
        set_own_client(&h, "", "").unwrap();
        assert!(client(&h, (None, None)).is_none());
    }

    /// The whole flow against a fake Google on 127.0.0.1: the "browser" follows the
    /// redirect, the token endpoint checks the PKCE verifier, the refresh token is kept.
    #[test]
    fn sign_in_flow_with_a_fake_google() {
        let h = std::env::temp_dir().join(format!("ps-google-flow-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&h);
        let srv = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", srv.local_addr().unwrap());
        let challenge = std::sync::Arc::new(Mutex::new(String::new()));
        let ch = challenge.clone();
        std::thread::spawn(move || {
            for s in srv.incoming().flatten().take(3) {
                let mut s = s;
                let mut req = String::new();
                let mut buf = vec![0u8; 16384];
                // the whole request: the head, then Content-Length bytes of body
                let body = loop {
                    let n = s.read(&mut buf).unwrap_or(0);
                    req.push_str(&String::from_utf8_lossy(&buf[..n]));
                    if let Some((head, body)) = req.split_once("\r\n\r\n") {
                        let len: usize = head
                            .lines()
                            .find_map(|l| {
                                l.to_ascii_lowercase()
                                    .strip_prefix("content-length:")
                                    .map(|v| v.trim().parse().unwrap_or(0))
                            })
                            .unwrap_or(0);
                        if body.len() >= len || n == 0 {
                            break body.to_string();
                        }
                    }
                    if n == 0 {
                        break String::new();
                    }
                };
                let verifier = query_param(&body, "code_verifier").unwrap_or_default();
                let answer = if body.contains("grant_type=authorization_code")
                    && challenge_of(&verifier) == *ch.lock().unwrap()
                    && query_param(&body, "code").as_deref() == Some("the-code")
                {
                    let idt = format!("x.{}.y", B64URL.encode(br#"{"email":"owner@example.com"}"#));
                    json!({"access_token": "at-1", "expires_in": 3600, "refresh_token": "rt-1",
                        "scope": format!("openid email {SCOPE_DRIVE_APPDATA}"), "id_token": idt})
                    .to_string()
                } else if body.contains("grant_type=refresh_token")
                    && body.contains("refresh_token=rt-1")
                {
                    json!({"access_token": "at-2", "expires_in": 3600}).to_string()
                } else if body.contains("token=rt-1") {
                    "{}".to_string()
                } else {
                    let _ = write!(s, "HTTP/1.1 400 Bad Request\r\nContent-Length: 24\r\n\r\n{{\"error\":\"invalid_grant\"}}");
                    continue;
                };
                let _ = write!(s, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{answer}", answer.len());
            }
        });
        let ep = Endpoints {
            auth: format!("{base}/auth"),
            token: format!("{base}/token"),
            revoke: format!("{base}/revoke"),
        };
        let client = Client {
            id: "c.apps.googleusercontent.com".into(),
            secret: "s".into(),
            source: "built_in",
        };
        let ch = challenge.clone();
        let browser = move |url: &str| -> Result<(), String> {
            let q = url.split_once('?').unwrap().1.to_string();
            assert_eq!(
                query_param(&q, "code_challenge_method").as_deref(),
                Some("S256")
            );
            assert_eq!(
                query_param(&q, "include_granted_scopes").as_deref(),
                Some("true")
            );
            assert!(query_param(&q, "scope")
                .unwrap()
                .contains(SCOPE_DRIVE_APPDATA));
            *ch.lock().unwrap() = query_param(&q, "code_challenge").unwrap();
            let redirect = query_param(&q, "redirect_uri").unwrap();
            let state = query_param(&q, "state").unwrap();
            assert!(redirect.starts_with("http://127.0.0.1:"));
            std::thread::spawn(move || {
                // a stray favicon request first, then Google's redirect
                let _ = ureq::get(&format!("{redirect}favicon.ico")).call();
                let _ =
                    ureq::get(&format!("{redirect}?state={state}&code=the-code&scope=x")).call();
            });
            Ok(())
        };
        let a = connect(
            &h,
            &client,
            &[SCOPE_DRIVE_APPDATA],
            &ep,
            &browser,
            Duration::from_secs(20),
        )
        .unwrap();
        assert_eq!(a["email"], "owner@example.com");
        assert!(has_scope(&h, SCOPE_DRIVE_APPDATA));
        let text = std::fs::read_to_string(account_path(&h)).unwrap();
        assert!(!text.contains("at-1"), "access tokens are never stored");
        let t = Tokens::new(&h, client, ep.clone());
        assert_eq!(t.access_token().unwrap(), "at-2");
        assert_eq!(t.access_token().unwrap(), "at-2", "cached");
        disconnect(&h, &ep);
        assert!(account(&h).is_none());
    }
}
