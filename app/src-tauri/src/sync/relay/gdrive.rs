//! The Google Drive backend (docs/RELAY.md §3, §8): Drive v3 REST in `appDataFolder`
//! (scope `drive.appdata`). Each blob is one file whose Drive name is the whole relay
//! path; a name that exists is updated in place (same file id), so readers can watch
//! `modifiedTime`. Nothing but sealed blobs is ever sent.

// ureq 2 returns its own (large) error type from every request closure
#![allow(clippy::result_large_err)]

use std::collections::HashMap;
use std::io::Read;
use std::sync::{Arc, Mutex};

use serde_json::{json, Value};

use super::backend::{valid_path, Backend, BackendError, Entry, ErrorKind};
use super::google::{http_error, url_encode, Tokens};

/// Multipart (one request) up to this size, resumable above it.
const SIMPLE_MAX: usize = 5 * 1024 * 1024;
/// The biggest blob a download accepts.
const GET_MAX: u64 = 64 * 1024 * 1024;

pub struct Drive {
    tokens: Arc<Tokens>,
    /// `https://www.googleapis.com` (a fake server in tests)
    base: String,
    agent: ureq::Agent,
    /// relay path -> Drive file id, from the last listing and uploads
    ids: Mutex<HashMap<String, String>>,
}

impl Drive {
    pub fn new(tokens: Arc<Tokens>, base: &str) -> Drive {
        Drive {
            tokens,
            base: base.trim_end_matches('/').to_string(),
            agent: ureq::AgentBuilder::new()
                .timeout_connect(std::time::Duration::from_secs(15))
                .timeout(std::time::Duration::from_secs(300))
                .build(),
            ids: Mutex::new(HashMap::new()),
        }
    }

    /// Run one request with a fresh token; after a 401 the token is refreshed once.
    fn call(
        &self,
        f: &dyn Fn(&str) -> Result<ureq::Response, ureq::Error>,
    ) -> Result<ureq::Response, BackendError> {
        for attempt in 0..2 {
            let t = self.tokens.access_token()?;
            match f(&format!("Bearer {t}")) {
                Err(ureq::Error::Status(401, _)) if attempt == 0 => self.tokens.forget(),
                r => return r.map_err(http_error),
            }
        }
        Err(BackendError::new(
            ErrorKind::Auth,
            "Google sign-in expired: connect again",
        ))
    }

    fn json(resp: ureq::Response) -> Result<Value, BackendError> {
        serde_json::from_str(&resp.into_string().unwrap_or_default())
            .map_err(|_| BackendError::new(ErrorKind::Offline, "Google gave an unreadable answer"))
    }

    fn id_of(&self, path: &str) -> Result<Option<String>, BackendError> {
        if let Some(id) = self.ids.lock().ok().and_then(|m| m.get(path).cloned()) {
            return Ok(Some(id));
        }
        let q = url_encode(&format!("name = '{path}' and trashed = false"));
        let url = format!(
            "{}/drive/v3/files?spaces=appDataFolder&fields=files(id)&pageSize=10&q={q}",
            self.base
        );
        let v =
            Self::json(self.call(&|auth| self.agent.get(&url).set("Authorization", auth).call())?)?;
        let id = v["files"][0]["id"].as_str().map(str::to_string);
        if let (Some(id), Ok(mut m)) = (&id, self.ids.lock()) {
            m.insert(path.to_string(), id.clone());
        }
        Ok(id)
    }

    fn remember(&self, path: &str, resp: ureq::Response) -> Result<(), BackendError> {
        let v = Self::json(resp)?;
        if let (Some(id), Ok(mut m)) = (v["id"].as_str(), self.ids.lock()) {
            m.insert(path.to_string(), id.to_string());
        }
        Ok(())
    }
}

fn check(path: &str) -> Result<(), BackendError> {
    if valid_path(path) {
        Ok(())
    } else {
        Err(BackendError::new(ErrorKind::Other, "bad relay path"))
    }
}

impl Backend for Drive {
    fn list(&self, prefix: &str) -> Result<Vec<Entry>, BackendError> {
        let mut out = Vec::new();
        let mut ids = HashMap::new();
        let mut page: Option<String> = None;
        loop {
            let url = format!(
                "{}/drive/v3/files?spaces=appDataFolder&pageSize=1000&fields=nextPageToken,files(id,name,size,modifiedTime){}",
                self.base,
                page.as_deref()
                    .map(|p| format!("&pageToken={}", url_encode(p)))
                    .unwrap_or_default()
            );
            let v = Self::json(
                self.call(&|auth| self.agent.get(&url).set("Authorization", auth).call())?,
            )?;
            for f in v["files"].as_array().into_iter().flatten() {
                let (Some(name), Some(id)) = (f["name"].as_str(), f["id"].as_str()) else {
                    continue;
                };
                if !valid_path(name) {
                    continue;
                }
                ids.insert(name.to_string(), id.to_string());
                if name.starts_with(prefix) {
                    out.push(Entry {
                        path: name.to_string(),
                        size: f["size"].as_str().and_then(|s| s.parse().ok()).unwrap_or(0),
                        modified_ms: f["modifiedTime"]
                            .as_str()
                            .and_then(super::super::pause::parse_rfc3339_ms)
                            .unwrap_or(0),
                    });
                }
            }
            page = v["nextPageToken"].as_str().map(str::to_string);
            if page.is_none() {
                break;
            }
        }
        if let Ok(mut m) = self.ids.lock() {
            *m = ids;
        }
        out.sort_by(|a, b| a.path.cmp(&b.path));
        Ok(out)
    }

    fn get(&self, path: &str) -> Result<Vec<u8>, BackendError> {
        check(path)?;
        let id = self
            .id_of(path)?
            .ok_or_else(|| BackendError::new(ErrorKind::NotFound, "no such blob"))?;
        let url = format!("{}/drive/v3/files/{id}?alt=media", self.base);
        let resp = self.call(&|auth| self.agent.get(&url).set("Authorization", auth).call())?;
        let mut out = Vec::new();
        resp.into_reader()
            .take(GET_MAX)
            .read_to_end(&mut out)
            .map_err(|_| BackendError::new(ErrorKind::Offline, "the download broke off"))?;
        Ok(out)
    }

    fn put(&self, path: &str, bytes: &[u8]) -> Result<(), BackendError> {
        check(path)?;
        let id = self.id_of(path)?;
        if bytes.len() <= SIMPLE_MAX {
            let resp = match &id {
                // in place: same file id, new content and modifiedTime
                Some(id) => {
                    let url = format!(
                        "{}/upload/drive/v3/files/{id}?uploadType=media&fields=id",
                        self.base
                    );
                    self.call(&|auth| {
                        self.agent
                            .request("PATCH", &url)
                            .set("Authorization", auth)
                            .set("Content-Type", "application/octet-stream")
                            .send_bytes(bytes)
                    })?
                }
                None => {
                    let boundary = format!(
                        "pipestory{}",
                        super::crypto::hex(&super::crypto::random_bytes::<8>())
                    );
                    let meta = json!({"name": path, "parents": ["appDataFolder"]}).to_string();
                    let mut body = Vec::with_capacity(bytes.len() + 400);
                    body.extend_from_slice(
                        format!("--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n").as_bytes(),
                    );
                    body.extend_from_slice(bytes);
                    body.extend_from_slice(format!("\r\n--{boundary}--\r\n").as_bytes());
                    let url = format!(
                        "{}/upload/drive/v3/files?uploadType=multipart&fields=id",
                        self.base
                    );
                    let ct = format!("multipart/related; boundary={boundary}");
                    self.call(&|auth| {
                        self.agent
                            .post(&url)
                            .set("Authorization", auth)
                            .set("Content-Type", &ct)
                            .send_bytes(&body)
                    })?
                }
            };
            return self.remember(path, resp);
        }
        // resumable: start a session, then send the bytes in one PUT
        let (method, url, meta) = match &id {
            Some(id) => (
                "PATCH",
                format!(
                    "{}/upload/drive/v3/files/{id}?uploadType=resumable&fields=id",
                    self.base
                ),
                "{}".to_string(),
            ),
            None => (
                "POST",
                format!(
                    "{}/upload/drive/v3/files?uploadType=resumable&fields=id",
                    self.base
                ),
                json!({"name": path, "parents": ["appDataFolder"]}).to_string(),
            ),
        };
        let start = self.call(&|auth| {
            self.agent
                .request(method, &url)
                .set("Authorization", auth)
                .set("Content-Type", "application/json; charset=UTF-8")
                .set("X-Upload-Content-Type", "application/octet-stream")
                .set("X-Upload-Content-Length", &bytes.len().to_string())
                .send_string(&meta)
        })?;
        let session = start
            .header("Location")
            .ok_or_else(|| BackendError::new(ErrorKind::Offline, "Google gave no upload address"))?
            .to_string();
        let resp = self.call(&|auth| {
            self.agent
                .put(&session)
                .set("Authorization", auth)
                .send_bytes(bytes)
        })?;
        self.remember(path, resp)
    }

    fn delete(&self, path: &str) -> Result<(), BackendError> {
        check(path)?;
        let Some(id) = self.id_of(path)? else {
            return Ok(());
        };
        let url = format!("{}/drive/v3/files/{id}", self.base);
        match self.call(&|auth| self.agent.delete(&url).set("Authorization", auth).call()) {
            Err(e) if e.kind != ErrorKind::NotFound => return Err(e),
            _ => {}
        }
        if let Ok(mut m) = self.ids.lock() {
            m.remove(path);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::sync::relay::google::{Client, Endpoints};
    use std::io::Write;
    use std::net::{TcpListener, TcpStream};

    fn find(h: &[u8], n: &[u8]) -> Option<usize> {
        h.windows(n.len()).position(|w| w == n)
    }

    /// An in-memory Drive (and token endpoint) good enough for the calls `Drive` makes.
    /// The first API call is answered 401 once, to check the token refresh + retry.
    fn fake_drive() -> String {
        let srv = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", srv.local_addr().unwrap());
        std::thread::spawn(move || {
            let mut files: Vec<(String, String, Vec<u8>, u64)> = Vec::new(); // id, name, bytes, version
            let mut next = 0u64;
            let mut refused = false;
            for s in srv.incoming().flatten() {
                let _ = handle(s, &mut files, &mut next, &mut refused);
            }
        });
        base
    }

    fn handle(
        mut s: TcpStream,
        files: &mut Vec<(String, String, Vec<u8>, u64)>,
        next: &mut u64,
        refused: &mut bool,
    ) -> std::io::Result<()> {
        let mut buf = Vec::new();
        let mut chunk = [0u8; 65536];
        let head_end = loop {
            if let Some(i) = find(&buf, b"\r\n\r\n") {
                break i;
            }
            let n = s.read(&mut chunk)?;
            if n == 0 {
                return Ok(());
            }
            buf.extend_from_slice(&chunk[..n]);
        };
        let head = String::from_utf8_lossy(&buf[..head_end]).to_string();
        let len: usize = head
            .lines()
            .find_map(|l| {
                l.to_ascii_lowercase()
                    .strip_prefix("content-length:")
                    .map(|v| v.trim().parse().unwrap_or(0))
            })
            .unwrap_or(0);
        let mut body = buf[head_end + 4..].to_vec();
        while body.len() < len {
            let n = s.read(&mut chunk)?;
            if n == 0 {
                break;
            }
            body.extend_from_slice(&chunk[..n]);
        }
        let mut first = head.lines().next().unwrap_or("").split(' ');
        let (method, target) = (first.next().unwrap_or(""), first.next().unwrap_or(""));
        let (path, query) = target.split_once('?').unwrap_or((target, ""));
        let reply = |s: &mut TcpStream, code: u16, body: &[u8]| -> std::io::Result<()> {
            write!(s, "HTTP/1.1 {code} X\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len())?;
            s.write_all(body)
        };
        if path == "/token" {
            return reply(&mut s, 200, br#"{"access_token":"at-1","expires_in":3600}"#);
        }
        if !*refused {
            *refused = true;
            return reply(&mut s, 401, br#"{"error":"expired"}"#);
        }
        if !head.contains("Authorization: Bearer at-1") {
            return reply(&mut s, 403, b"{}");
        }
        let q = |k: &str| super::super::google::tests_query(query, k);
        let id_in = |p: &str| p.rsplit('/').next().unwrap_or("").to_string();
        match (method, path) {
            ("GET", "/drive/v3/files") => {
                let want = q("q").and_then(|q| q.split('\'').nth(1).map(str::to_string));
                let list: Vec<Value> = files
                    .iter()
                    .filter(|f| want.as_ref().is_none_or(|w| *w == f.1))
                    .map(|f| json!({"id": f.0, "name": f.1, "size": f.2.len().to_string(), "modifiedTime": format!("2026-12-16T10:00:{:02}Z", f.3 % 60)}))
                    .collect();
                reply(&mut s, 200, json!({"files": list}).to_string().as_bytes())
            }
            ("GET", p) if p.starts_with("/drive/v3/files/") => {
                match files.iter().find(|f| f.0 == id_in(p)) {
                    Some(f) => {
                        let b = f.2.clone();
                        reply(&mut s, 200, &b)
                    }
                    None => reply(&mut s, 404, b"{}"),
                }
            }
            ("POST", "/upload/drive/v3/files") => {
                let name = {
                    let t = String::from_utf8_lossy(&body).to_string();
                    t.split("\"name\":\"")
                        .nth(1)
                        .and_then(|x| x.split('"').next())
                        .unwrap_or("")
                        .to_string()
                };
                let start = find(&body, b"application/octet-stream\r\n\r\n").unwrap() + 28;
                let end = body.len() - body.iter().rev().position(|_| false).unwrap_or(0);
                let tail = body[..end]
                    .windows(4)
                    .rposition(|w| w == b"\r\n--")
                    .unwrap();
                *next += 1;
                let id = format!("id{next}");
                files.push((id.clone(), name, body[start..tail].to_vec(), *next));
                reply(&mut s, 200, json!({"id": id}).to_string().as_bytes())
            }
            ("PATCH", p) if p.starts_with("/upload/drive/v3/files/") => {
                *next += 1;
                let id = id_in(p);
                let Some(f) = files.iter_mut().find(|f| f.0 == id) else {
                    return reply(&mut s, 404, b"{}");
                };
                f.2 = body;
                f.3 = *next;
                reply(&mut s, 200, json!({"id": id}).to_string().as_bytes())
            }
            ("DELETE", p) => {
                let id = id_in(p);
                files.retain(|f| f.0 != id);
                reply(&mut s, 204, b"")
            }
            _ => reply(&mut s, 400, b"{}"),
        }
    }

    #[test]
    fn drive_backend_against_a_fake_drive() {
        let h = std::env::temp_dir().join(format!("ps-gdrive-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&h);
        super::super::google::tests_store_refresh(&h, "rt-1");
        let base = fake_drive();
        let ep = Endpoints {
            token: format!("{base}/token"),
            ..Default::default()
        };
        let client = Client {
            id: "c".into(),
            secret: String::new(),
            source: "built_in",
        };
        let d = Drive::new(Arc::new(Tokens::new(&h, client, ep)), &base);
        d.put("published/aa", b"one").unwrap(); // after a 401 and a token refresh
        d.put("outbox/0011/bb", b"two").unwrap();
        d.put("published/aa", b"one again").unwrap(); // in place
        let l = d.list("published/").unwrap();
        assert_eq!(l.len(), 1);
        assert_eq!(l[0].size, 9);
        assert_eq!(d.get("published/aa").unwrap(), b"one again");
        assert_eq!(d.list("").unwrap().len(), 2);
        d.delete("outbox/0011/bb").unwrap();
        d.delete("outbox/0011/bb").unwrap();
        assert_eq!(
            d.get("outbox/0011/bb").unwrap_err().kind,
            ErrorKind::NotFound
        );
        // a fresh backend (no id cache) finds the file by name and updates it in place
        let d2 = Drive::new(
            Arc::new(Tokens::new(
                &h,
                Client {
                    id: "c".into(),
                    secret: String::new(),
                    source: "built_in",
                },
                Endpoints {
                    token: format!("{base}/token"),
                    ..Default::default()
                },
            )),
            &base,
        );
        d2.put("published/aa", b"three").unwrap();
        assert_eq!(d.list("").unwrap().len(), 1);
        assert_eq!(d2.get("published/aa").unwrap(), b"three");
    }
}
