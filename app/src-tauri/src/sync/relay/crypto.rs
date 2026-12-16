//! The library key and the blob format (docs/RELAY.md §2). XChaCha20-Poly1305 from the
//! RustCrypto `chacha20poly1305` crate; HKDF, HMAC, SHA-256 and randomness from `ring`.
//! Nothing here is home-made crypto: this file only puts well-known pieces together.

use std::path::{Path, PathBuf};

use base64::Engine;
use chacha20poly1305::aead::{Aead, KeyInit, Payload};
use chacha20poly1305::{XChaCha20Poly1305, XNonce};
use ring::rand::SecureRandom;
use serde_json::{json, Value};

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

impl Drop for Key {
    fn drop(&mut self) {
        use zeroize::Zeroize;
        self.raw.zeroize();
        self.blob.zeroize();
        self.name.zeroize();
    }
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

/// A library key in the keyring, with when it was made and (for an old one) retired.
#[derive(Clone, Debug)]
pub struct RingKey {
    pub key: Key,
    pub created_ms: u64,
    pub retired_ms: u64,
}

/// The keys of a data folder (docs/RELAY.md §2.1): the current one, which seals everything
/// new, and the retired ones a key rotation left (they still open old backups and, for a
/// while, outbox blobs a remaining phone sealed before it got the new key). Derefs to the
/// current key.
#[derive(Clone, Debug)]
pub struct Keyring {
    pub current: Key,
    pub created_ms: u64,
    pub old: Vec<RingKey>,
    /// retired-key entries this PC cannot open (another Windows user, damage): kept verbatim
    /// so a save never drops them, and reported (Settings shows a keyring problem)
    pub unknown: Vec<Value>,
}

impl std::ops::Deref for Keyring {
    type Target = Key;
    fn deref(&self) -> &Key {
        &self.current
    }
}

impl Keyring {
    pub fn of(current: Key) -> Keyring {
        Keyring {
            current,
            created_ms: now_ms(),
            old: Vec::new(),
            unknown: Vec::new(),
        }
    }

    /// The key with this id (current or retired).
    pub fn by_id(&self, id_hex: &str) -> Option<&Key> {
        std::iter::once(&self.current)
            .chain(self.old.iter().map(|r| &r.key))
            .find(|k| k.id_hex() == id_hex)
    }

    /// Every key, the current one first.
    pub fn all(&self) -> Vec<&Key> {
        std::iter::once(&self.current)
            .chain(self.old.iter().map(|r| &r.key))
            .collect()
    }

    /// Open a blob with whichever key of the ring sealed it.
    pub fn open_any(&self, path: &str, blob: &[u8]) -> Result<Vec<u8>, OpenError> {
        if blob.len() < HEADER + NONCE + 16 || &blob[..4] != MAGIC {
            return Err(OpenError::NotABlob);
        }
        let id = hex(&blob[4..HEADER]);
        match self.by_id(&id) {
            Some(k) => k.open(path, blob),
            None => Err(OpenError::OtherKey(id)),
        }
    }

    /// The ring as plain JSON (`{key_id, key_b64, created_ms, retired_ms}` per key, current
    /// first): what the recovery phrase wraps into `backup/keywrap`. Secret: never logged.
    pub fn export(&self) -> Value {
        let one = |k: &Key, c: u64, r: u64| json!({"key_id": k.id_hex(), "key_b64": key_b64(k), "created_ms": c, "retired_ms": r});
        let mut keys = vec![one(&self.current, self.created_ms, 0)];
        keys.extend(
            self.old
                .iter()
                .map(|r| one(&r.key, r.created_ms, r.retired_ms)),
        );
        // entries this PC cannot open go along verbatim, so no copy of the ring loses them
        json!({ "keys": keys, "unknown": self.unknown })
    }

    /// The ring [`Keyring::export`] wrote (the first key is the current one).
    pub fn import(v: &Value) -> Option<Keyring> {
        let mut keys = Vec::new();
        for k in v["keys"].as_array()? {
            let raw = base64::engine::general_purpose::STANDARD
                .decode(k["key_b64"].as_str()?)
                .ok()?;
            let key = Key::from_bytes(<[u8; 32]>::try_from(raw.as_slice()).ok()?);
            if k["key_id"].as_str() != Some(key.id_hex().as_str()) {
                return None;
            }
            keys.push(RingKey {
                key,
                created_ms: k["created_ms"].as_u64().unwrap_or(0),
                retired_ms: k["retired_ms"].as_u64().unwrap_or(0),
            });
        }
        let mut it = keys.into_iter();
        let cur = it.next()?;
        Some(Keyring {
            current: cur.key,
            created_ms: cur.created_ms,
            old: it.collect(),
            unknown: v["unknown"].as_array().cloned().unwrap_or_default(),
        })
    }
}

/// One key from its wraps, if this machine can open one of them.
fn unwrap_key(id: Option<&str>, wraps: &Value) -> Option<Key> {
    for w in wraps.as_array().into_iter().flatten() {
        if let Some(raw) = protect::unprotect(w) {
            if let Ok(raw) = <[u8; 32]>::try_from(raw.as_slice()) {
                let k = Key::from_bytes(raw);
                if id == Some(k.id_hex().as_str()) {
                    return Some(k);
                }
            }
        }
    }
    None
}

/// The keys of this data folder, if a key was made.
pub fn load(home: &Path) -> Result<Option<Keyring>, String> {
    let Some(doc) = read_json(&keyring_path(home)) else {
        return Ok(None);
    };
    let Some(current) = unwrap_key(doc["key_id"].as_str(), &doc["wraps"]) else {
        return Err("the sync key on this PC cannot be opened by this Windows user".into());
    };
    let (mut old, mut unknown) = (Vec::new(), Vec::new());
    for o in doc["old"].as_array().into_iter().flatten() {
        match unwrap_key(o["key_id"].as_str(), &o["wraps"]) {
            Some(key) => old.push(RingKey {
                key,
                created_ms: o["created_ms"].as_u64().unwrap_or(0),
                retired_ms: o["retired_ms"].as_u64().unwrap_or(0),
            }),
            None => unknown.push(o.clone()),
        }
    }
    Ok(Some(Keyring {
        current,
        created_ms: doc["created_ms"].as_u64().unwrap_or(0),
        old,
        unknown,
    }))
}

/// Write the keyring with OS protection; `phrase` is the stored phrase entry (kept as is).
fn save(home: &Path, ring: &Keyring, phrase: &Value) -> Result<(), String> {
    let mut old = Vec::new();
    for r in &ring.old {
        old.push(json!({
            "key_id": r.key.id_hex(), "created_ms": r.created_ms, "retired_ms": r.retired_ms,
            "wraps": [protect::protect(r.key.raw())?],
        }));
    }
    old.extend(ring.unknown.iter().cloned());
    let mut doc = json!({
        "v": 2,
        "key_id": ring.current.id_hex(),
        "created_ms": ring.created_ms,
        "wraps": [protect::protect(ring.current.raw())?],
        "old": old,
    });
    if phrase.is_object() {
        doc["phrase"] = phrase.clone();
    }
    protect::write_private(&keyring_path(home), doc.to_string().as_bytes())
        .map_err(|e| format!("cannot save the sync key: {e}"))
}

fn phrase_entry(home: &Path) -> Value {
    read_json(&keyring_path(home))
        .map(|d| d["phrase"].clone())
        .unwrap_or(Value::Null)
}

/// The library key, made (and stored with OS protection) the first time.
pub fn load_or_create(home: &Path) -> Result<Keyring, String> {
    if let Some(k) = load(home)? {
        return Ok(k);
    }
    let ring = Keyring::of(Key::generate());
    save(home, &ring, &Value::Null)?;
    Ok(ring)
}

/// Key rotation (docs/RELAY.md §2.4): a new current key; the old one is kept as retired.
pub fn rotate(home: &Path) -> Result<Keyring, String> {
    let mut ring = load(home)?.ok_or("there is no sync key to change")?;
    let now = now_ms();
    ring.old.insert(
        0,
        RingKey {
            key: ring.current.clone(),
            created_ms: ring.created_ms,
            retired_ms: now,
        },
    );
    ring.current = Key::generate();
    ring.created_ms = now;
    save(home, &ring, &phrase_entry(home))?;
    Ok(ring)
}

/// Where a restore keeps the keyring that is there: `relay/keyring-before-restore-<ms>.json`
/// (None: there is none). The restore journal records it before [`install`] runs.
pub fn keep_path(home: &Path) -> Option<PathBuf> {
    let p = keyring_path(home);
    p.exists()
        .then(|| p.with_file_name(format!("keyring-before-restore-{}.json", now_ms())))
}

/// Put a whole ring in place (a restore), with the phrase's key to keep re-wrapping it. The
/// keyring already there is first copied to `keep` (from [`keep_path`], for an undo).
pub fn install(
    home: &Path,
    ring: &Keyring,
    kek: &[u8; 32],
    keep: Option<&Path>,
) -> Result<(), String> {
    let p = keyring_path(home);
    if let (Some(copy), true) = (keep, p.exists()) {
        std::fs::copy(&p, copy).map_err(|e| format!("cannot keep the old sync key: {e}"))?;
    }
    save(home, ring, &Value::Null)?;
    set_phrase_kek(home, kek)
}

/// Take a newer ring (from `backup/keywrap`, which another main PC wrote after a rotation):
/// its current key becomes this PC's current one; every key this PC had stays, as retired;
/// entries nobody here can open stay verbatim. The phrase entry is kept.
pub fn adopt(home: &Path, newer: &Keyring) -> Result<Keyring, String> {
    let mine = load(home)?.ok_or("there is no sync key yet")?;
    let mut ring = newer.clone();
    let now = now_ms();
    for k in std::iter::once(RingKey {
        key: mine.current.clone(),
        created_ms: mine.created_ms,
        retired_ms: now,
    })
    .chain(mine.old.iter().cloned())
    {
        if ring.by_id(&k.key.id_hex()).is_none() {
            ring.old.push(k);
        }
    }
    for u in &mine.unknown {
        let id = u["key_id"].as_str().unwrap_or("");
        if ring.by_id(id).is_none() && !ring.unknown.iter().any(|x| x["key_id"] == u["key_id"]) {
            ring.unknown.push(u.clone());
        }
    }
    // an entry this PC could not open that the newer ring brings readable is not unknown
    ring.unknown.retain(|u| {
        ring.old
            .iter()
            .all(|o| Some(o.key.id_hex().as_str()) != u["key_id"].as_str())
    });
    save(home, &ring, &phrase_entry(home))?;
    Ok(ring)
}

/// Keep the recovery phrase's key (never the phrase) with OS protection, so a key rotation
/// can wrap the new keyring for the relay without asking for the words again.
pub fn set_phrase_kek(home: &Path, kek: &[u8; 32]) -> Result<(), String> {
    let ring = load(home)?.ok_or("there is no sync key yet")?;
    let entry = json!({
        "kek_id": Key::from_bytes(*kek).id_hex(),
        "created_ms": now_ms(),
        "wraps": [protect::protect(kek)?],
    });
    save(home, &ring, &entry)
}

/// The stored phrase key and its id, if a recovery phrase was made on this PC.
pub fn phrase_kek(home: &Path) -> Option<(zeroize::Zeroizing<[u8; 32]>, String)> {
    let e = phrase_entry(home);
    let id = e["kek_id"].as_str()?;
    for w in e["wraps"].as_array().into_iter().flatten() {
        if let Some(mut raw) = protect::unprotect(w) {
            let out = <[u8; 32]>::try_from(raw.as_slice()).ok();
            zeroize::Zeroize::zeroize(&mut raw);
            if let Some(b) = out {
                let b = zeroize::Zeroizing::new(b);
                if Key::from_bytes(*b).id_hex() == id {
                    return Some((b, id.to_string()));
                }
            }
        }
    }
    None
}

/// When the recovery phrase was made (None: no phrase yet).
pub fn phrase_made_ms(home: &Path) -> Option<u64> {
    phrase_entry(home)["created_ms"].as_u64()
}

/// For handing the key to a paired phone over the pinned LAN connection (RELAY.md §2.2).
pub fn key_b64(k: &Key) -> String {
    base64::engine::general_purpose::STANDARD.encode(k.raw())
}

#[cfg(test)]
mod tests {
    use super::*;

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
