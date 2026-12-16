//! Where relay blobs are stored (docs/RELAY.md §3). Two backends: `FolderBackend` (any local
//! folder: tests, a Drive-for-desktop or Syncthing folder) here, and the Google Drive
//! `appDataFolder` one in the desktop app (`app/src-tauri/src/google.rs`). Both store the
//! same relay paths and only ever see sealed blobs.

use std::fs;
use std::path::{Path, PathBuf};

/// What went wrong, in the few kinds Settings words differently.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ErrorKind {
    /// no network, DNS, timeouts, 5xx: try again later
    Offline,
    /// the sign-in expired or was revoked: connect again
    Auth,
    /// the Drive (or disk) is full
    Full,
    /// no such blob
    NotFound,
    Other,
}

#[derive(Clone, Debug)]
pub struct BackendError {
    pub kind: ErrorKind,
    pub msg: String,
}

impl BackendError {
    pub fn new(kind: ErrorKind, msg: impl Into<String>) -> BackendError {
        BackendError {
            kind,
            msg: msg.into(),
        }
    }
}

impl std::fmt::Display for BackendError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.msg)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Entry {
    pub path: String,
    pub size: u64,
    pub modified_ms: u64,
}

pub trait Backend: Send + Sync {
    /// Every blob whose path starts with `prefix`.
    fn list(&self, prefix: &str) -> Result<Vec<Entry>, BackendError>;
    fn get(&self, path: &str) -> Result<Vec<u8>, BackendError>;
    /// Create or replace.
    fn put(&self, path: &str, bytes: &[u8]) -> Result<(), BackendError>;
    /// Deleting a blob that is not there is fine.
    fn delete(&self, path: &str) -> Result<(), BackendError>;
}

/// A relay path: `/`-separated segments of `[a-z0-9_-]` (what PipeStory writes); never `..`.
pub fn valid_path(p: &str) -> bool {
    !p.is_empty()
        && p.len() <= 200
        && p.split('/').all(|s| {
            !s.is_empty()
                && s.bytes()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_' || c == b'-')
        })
}

pub struct FolderBackend {
    root: PathBuf,
}

impl FolderBackend {
    pub fn new(root: impl Into<PathBuf>) -> FolderBackend {
        FolderBackend { root: root.into() }
    }

    fn file(&self, path: &str) -> Result<PathBuf, BackendError> {
        if !valid_path(path) {
            return Err(BackendError::new(ErrorKind::Other, "bad relay path"));
        }
        Ok(path.split('/').fold(self.root.clone(), |p, s| p.join(s)))
    }

    fn io(e: std::io::Error) -> BackendError {
        let kind = match e.kind() {
            std::io::ErrorKind::NotFound => ErrorKind::NotFound,
            std::io::ErrorKind::StorageFull => ErrorKind::Full,
            _ => ErrorKind::Other,
        };
        BackendError::new(kind, e.to_string())
    }

    fn walk(&self, dir: &Path, rel: &str, out: &mut Vec<Entry>) {
        let Ok(rd) = fs::read_dir(dir) else { return };
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().to_string();
            let path = if rel.is_empty() {
                name.clone()
            } else {
                format!("{rel}/{name}")
            };
            let Ok(md) = e.metadata() else { continue };
            if md.is_dir() {
                self.walk(&e.path(), &path, out);
            } else if valid_path(&path) {
                let modified_ms = md
                    .modified()
                    .ok()
                    .and_then(|m| m.duration_since(std::time::UNIX_EPOCH).ok())
                    .map(|d| d.as_millis() as u64)
                    .unwrap_or(0);
                out.push(Entry {
                    path,
                    size: md.len(),
                    modified_ms,
                });
            }
        }
    }
}

impl Backend for FolderBackend {
    fn list(&self, prefix: &str) -> Result<Vec<Entry>, BackendError> {
        if !self.root.is_dir() {
            return Err(BackendError::new(
                ErrorKind::Offline,
                format!("the relay folder {} is not there", self.root.display()),
            ));
        }
        let mut out = Vec::new();
        self.walk(&self.root, "", &mut out);
        out.retain(|e| e.path.starts_with(prefix));
        out.sort_by(|a, b| a.path.cmp(&b.path));
        Ok(out)
    }

    fn get(&self, path: &str) -> Result<Vec<u8>, BackendError> {
        fs::read(self.file(path)?).map_err(Self::io)
    }

    fn put(&self, path: &str, bytes: &[u8]) -> Result<(), BackendError> {
        let f = self.file(path)?;
        // `.tmp` never passes `valid_path`, so a half-written blob is never listed
        super::super::store::write_atomic(&f, bytes).map_err(Self::io)
    }

    fn delete(&self, path: &str) -> Result<(), BackendError> {
        match fs::remove_file(self.file(path)?) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(Self::io(e)),
            _ => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn folder_backend_basics() {
        let root = std::env::temp_dir().join(format!("ps-relay-fb-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        let b = FolderBackend::new(&root);
        b.put("outbox/aa/01", b"x").unwrap();
        b.put("outbox/bb/02", b"yy").unwrap();
        b.put("published/03", b"z").unwrap();
        let l = b.list("outbox/").unwrap();
        assert_eq!(
            l.iter().map(|e| e.path.as_str()).collect::<Vec<_>>(),
            ["outbox/aa/01", "outbox/bb/02"]
        );
        assert_eq!(l[1].size, 2);
        assert_eq!(b.get("outbox/bb/02").unwrap(), b"yy");
        b.delete("outbox/bb/02").unwrap();
        b.delete("outbox/bb/02").unwrap();
        assert_eq!(b.get("outbox/bb/02").unwrap_err().kind, ErrorKind::NotFound);
        for bad in ["../x", "a//b", "A/b", "a/b.tmp", "", "/a"] {
            assert!(!valid_path(bad), "{bad}");
            assert!(b.put(bad, b"x").is_err());
        }
        assert_eq!(
            FolderBackend::new(root.join("nope"))
                .list("")
                .unwrap_err()
                .kind,
            ErrorKind::Offline
        );
    }
}
