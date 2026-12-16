//! The library key and the blob format (docs/RELAY.md §2). XChaCha20-Poly1305 from the
//! RustCrypto `chacha20poly1305` crate; HKDF, HMAC, SHA-256 and randomness from `ring`.
//! Nothing here is home-made crypto: this file only puts well-known pieces together.

use std::path::{Path, PathBuf};

use base64::Engine;
use chacha20poly1305::aead::{Aead, KeyInit, Payload};
use chacha20poly1305::{XChaCha20Poly1305, XNonce};
use ring::rand::SecureRandom;
use serde_json::json;

use super::super::store::{now_ms, read_json};
use super::protect;

pub const MAGIC: &[u8; 4] = b"PSR1";
const HEADER: usize = 4 + 8;
const NONCE: usize = 24;
const HKDF_SALT: &[u8] = b"pipestory-relay-v1";

pub fn random_bytes<const N: usize>() -> [u8; N] {
    let mut b = [0u8; N];
    ring::rand::SystemRandom::new()
        .fill(&mut b)
        .expect("the system random number generator failed");
    b
}

pub fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

struct Len32;
impl ring::hkdf::KeyType for Len32 {
    fn len(&self) -> usize {
        32
    }
}

fn hkdf(k: &[u8; 32], info: &[u8]) -> [u8; 32] {
    let prk = ring::hkdf::Salt::new(ring::hkdf::HKDF_SHA256, HKDF_SALT).extract(k);
    let mut out = [0u8; 32];
    prk.expand(&[info], Len32)
        .and_then(|okm| okm.fill(&mut out))
        .expect("HKDF of 32 bytes cannot fail");
    out
}

fn hmac(key: &[u8], msg: &[u8]) -> Vec<u8> {
    let k = ring::hmac::Key::new(ring::hmac::HMAC_SHA256, key);
    ring::hmac::sign(&k, msg).as_ref().to_vec()
}

/// Why a blob did not open. Never partial plaintext.
#[derive(Debug, PartialEq, Eq)]
pub enum OpenError {
    /// not a relay blob (too short, wrong magic)
    NotABlob,
    /// sealed with another library key (rotation, or not ours)
    OtherKey(String),
    /// the tag does not match: changed, moved or truncated
    Tampered,
}

impl std::fmt::Display for OpenError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            OpenError::NotABlob => f.write_str("not a relay blob"),
            OpenError::OtherKey(id) => write!(f, "sealed with another key ({id})"),
            OpenError::Tampered => f.write_str("changed or damaged (the check failed)"),
        }
    }
}

/// The library key `K` and what is derived from it.
#[derive(Clone)]
pub struct Key {
    raw: [u8; 32],
    blob: [u8; 32],
    name: [u8; 32],
    id: [u8; 8],
}

impl std::fmt::Debug for Key {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Key({})", self.id_hex())
    }
}

impl Key {
    pub fn from_bytes(raw: [u8; 32]) -> Key {
        let mut id = [0u8; 8];
        id.copy_from_slice(&hmac(&raw, b"pipestory relay key id")[..8]);
        Key {
            blob: hkdf(&raw, b"blob"),
            name: hkdf(&raw, b"name"),
            raw,
            id,
        }
    }

    pub fn generate() -> Key {
        Key::from_bytes(random_bytes::<32>())
    }

    pub fn raw(&self) -> &[u8; 32] {
        &self.raw
    }

    pub fn id_hex(&self) -> String {
        hex(&self.id)
    }

    /// `hex(HMAC(name key, label))[..32]`: an opaque, stable name for a label.
    pub fn name(&self, label: &str) -> String {
        hex(&hmac(&self.name, label.as_bytes()))[..32].to_string()
    }

    /// The outbox folder of a device: `name("device:" + id)[..16]`.
    pub fn device_dir(&self, device_id: &str) -> String {
        self.name(&format!("device:{device_id}"))[..16].to_string()
    }

    fn aad(&self, path: &str) -> Vec<u8> {
        let mut a = Vec::with_capacity(HEADER + path.len());
        a.extend_from_slice(MAGIC);
        a.extend_from_slice(&self.id);
        a.extend_from_slice(path.as_bytes());
        a
    }

    /// Seal `plain` for the relay path `path` (the path is bound into the tag).
    pub fn seal(&self, path: &str, plain: &[u8]) -> Vec<u8> {
        self.seal_with(path, plain, &random_bytes::<NONCE>())
    }

    fn seal_with(&self, path: &str, plain: &[u8], nonce: &[u8; NONCE]) -> Vec<u8> {
        let cipher = XChaCha20Poly1305::new((&self.blob).into());
        let aad = self.aad(path);
        let ct = cipher
            .encrypt(
                XNonce::from_slice(nonce),
                Payload {
                    msg: plain,
                    aad: &aad,
                },
            )
            .expect("XChaCha20-Poly1305 encryption cannot fail for in-memory data");
        let mut out = Vec::with_capacity(HEADER + NONCE + ct.len());
        out.extend_from_slice(&aad[..HEADER]);
        out.extend_from_slice(nonce);
        out.extend_from_slice(&ct);
        out
    }

    /// Open a blob read from `path`.
    pub fn open(&self, path: &str, blob: &[u8]) -> Result<Vec<u8>, OpenError> {
        if blob.len() < HEADER + NONCE + 16 || &blob[..4] != MAGIC {
            return Err(OpenError::NotABlob);
        }
        if blob[4..HEADER] != self.id {
            return Err(OpenError::OtherKey(hex(&blob[4..HEADER])));
        }
        let cipher = XChaCha20Poly1305::new((&self.blob).into());
        let aad = self.aad(path);
        cipher
            .decrypt(
                XNonce::from_slice(&blob[HEADER..HEADER + NONCE]),
                Payload {
                    msg: &blob[HEADER + NONCE..],
                    aad: &aad,
                },
            )
            .map_err(|_| OpenError::Tampered)
    }
}

// ---------------------------------------------------------------- keyring --

pub fn keyring_path(home: &Path) -> PathBuf {
    home.join("relay").join("keyring.json")
}

/// The library key of this data folder, if one was made.
pub fn load(home: &Path) -> Result<Option<Key>, String> {
    let Some(doc) = read_json(&keyring_path(home)) else {
        return Ok(None);
    };
    for w in doc["wraps"].as_array().into_iter().flatten() {
        if let Some(raw) = protect::unprotect(w) {
            if let Ok(raw) = <[u8; 32]>::try_from(raw.as_slice()) {
                let k = Key::from_bytes(raw);
                if doc["key_id"].as_str() == Some(k.id_hex().as_str()) {
                    return Ok(Some(k));
                }
            }
        }
    }
    Err("the sync key on this PC cannot be opened by this Windows user".into())
}

/// The library key, made (and stored with OS protection) the first time.
pub fn load_or_create(home: &Path) -> Result<Key, String> {
    if let Some(k) = load(home)? {
        return Ok(k);
    }
    let k = Key::generate();
    let doc = json!({
        "v": 1,
        "key_id": k.id_hex(),
        "created_ms": now_ms(),
        "wraps": [protect::protect(k.raw())?],
    });
    protect::write_private(&keyring_path(home), doc.to_string().as_bytes())
        .map_err(|e| format!("cannot save the sync key: {e}"))?;
    Ok(k)
}

/// For handing the key to a paired phone over the pinned LAN connection (RELAY.md §2.2).
pub fn key_b64(k: &Key) -> String {
    base64::engine::general_purpose::STANDARD.encode(k.raw())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn round_trip_and_tamper() {
        let k = Key::generate();
        let p = "published/0123456789abcdef0123456789abcdef";
        let b = k.seal(p, b"hello episode");
        assert_eq!(&b[..4], MAGIC);
        assert_eq!(k.open(p, &b).unwrap(), b"hello episode");
        // a fresh nonce every time
        assert_ne!(k.seal(p, b"hello episode"), b);
        // every single flipped byte is caught
        for i in 0..b.len() {
            let mut t = b.clone();
            t[i] ^= 0x01;
            assert!(k.open(p, &t).is_err(), "byte {i}");
        }
        // truncated, moved to another path, another key
        assert_eq!(k.open(p, &b[..b.len() - 1]), Err(OpenError::Tampered));
        assert_eq!(k.open("published/other", &b), Err(OpenError::Tampered));
        assert!(matches!(
            Key::generate().open(p, &b),
            Err(OpenError::OtherKey(_))
        ));
        assert_eq!(k.open(p, b"PSR1"), Err(OpenError::NotABlob));
    }

    #[test]
    fn names_are_stable_opaque_and_keyed() {
        let k = Key::from_bytes([7u8; 32]);
        let n = k.name("episode/2026-12-01");
        assert_eq!(n.len(), 32);
        assert_eq!(n, k.name("episode/2026-12-01"));
        assert_ne!(n, k.name("episode/2026-12-02"));
        assert_ne!(n, Key::from_bytes([8u8; 32]).name("episode/2026-12-01"));
        assert!(!n.contains("2026"));
        assert_eq!(k.device_dir("android-0123456789abcdef").len(), 16);
        assert_eq!(k.id_hex().len(), 16);
    }

    /// tests/vectors/relay.json: the same vector the phone checks (RelayCryptoTest.kt).
    #[test]
    fn shared_test_vector() {
        let v: Value =
            serde_json::from_str(include_str!("../../../../../tests/vectors/relay.json")).unwrap();
        let s = |k: &str| v[k].as_str().unwrap().to_string();
        let raw: [u8; 32] = base64::engine::general_purpose::STANDARD
            .decode(s("key_b64"))
            .unwrap()
            .try_into()
            .unwrap();
        let k = Key::from_bytes(raw);
        assert_eq!(k.id_hex(), s("key_id"));
        assert_eq!(hex(&k.blob), s("blob_key_hex"));
        assert_eq!(hex(&k.name), s("name_key_hex"));
        assert_eq!(k.device_dir(&s("device_id")), s("device_folder"));
        for n in v["names"].as_array().unwrap() {
            assert_eq!(
                k.name(n["label"].as_str().unwrap()),
                n["name"].as_str().unwrap()
            );
        }
        for b in v["blobs"].as_array().unwrap() {
            let path = b["path"].as_str().unwrap();
            let plain = b["plaintext"].as_str().unwrap().as_bytes();
            let blob = base64::engine::general_purpose::STANDARD
                .decode(b["blob_b64"].as_str().unwrap())
                .unwrap();
            let nonce: Vec<u8> = (0..24)
                .map(|i| {
                    u8::from_str_radix(&b["nonce_hex"].as_str().unwrap()[i * 2..i * 2 + 2], 16)
                        .unwrap()
                })
                .collect();
            assert_eq!(k.open(path, &blob).unwrap(), plain, "{path}");
            assert_eq!(
                k.seal_with(path, plain, &nonce.try_into().unwrap()),
                blob,
                "{path}"
            );
        }
    }

    #[test]
    fn keyring_is_created_once() {
        let h = std::env::temp_dir().join(format!("ps-relay-key-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&h);
        assert!(load(&h).unwrap().is_none());
        let a = load_or_create(&h).unwrap();
        let b = load_or_create(&h).unwrap();
        assert_eq!(a.raw(), b.raw());
        let text = std::fs::read_to_string(keyring_path(&h)).unwrap();
        assert!(text.contains(&a.id_hex()));
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(keyring_path(&h))
                .unwrap()
                .permissions()
                .mode();
            assert_eq!(mode & 0o777, 0o600);
        }
    }
}
