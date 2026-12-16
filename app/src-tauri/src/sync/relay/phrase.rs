//! The recovery phrase (docs/RELAY.md §2.3): 24 BIP39 English words = 256 random bits (+ an
//! 8-bit checksum). The words give a key-encryption key (KEK) by HKDF-SHA256; the KEK seals
//! the keyring into `backup/keywrap`, so the phrase and the Google account alone restore a
//! backup on a new PC. The phrase itself is never stored or logged; buffers are wiped.

use serde_json::{json, Value};
use zeroize::{Zeroize, Zeroizing};

use super::super::store::now_ms;
use super::backend::{Backend, BackendError, ErrorKind};
use super::crypto::{random_bytes, Key, Keyring};

/// Where the wrapped keyring lives in the relay.
pub const KEYWRAP: &str = "backup/keywrap";
pub const WORDS: usize = 24;
const SALT: &[u8] = b"pipestory-phrase-v1";

/// Why words did not give a key. `key()` is the message key the UI shows (`ui.recovery.err.*`).
#[derive(Debug, PartialEq, Eq)]
pub enum PhraseError {
    /// not 24 words
    Count(usize),
    /// word n (1-based) is not in the BIP39 English list
    Word(usize),
    /// every word is known but the checksum fails (a typo, two words swapped)
    Checksum,
    /// a valid phrase, but not the one this backup was made with
    Wrong,
    /// no `backup/keywrap` in this relay: no phrase was made, or no backup
    None,
}

impl PhraseError {
    /// `i18n:` message for the UI (tmsg).
    pub fn ui(&self) -> String {
        match self {
            PhraseError::Count(n) => format!("i18n:ui.recovery.err.count|{{\"count\":{n}}}"),
            PhraseError::Word(n) => format!("i18n:ui.recovery.err.word|{{\"n\":{n}}}"),
            PhraseError::Checksum => "i18n:ui.recovery.err.checksum".into(),
            PhraseError::Wrong => "i18n:ui.recovery.err.wrong".into(),
            PhraseError::None => "i18n:ui.recovery.err.none".into(),
        }
    }
}

/// 32 random bytes as 24 words.
pub fn generate() -> Zeroizing<[u8; 32]> {
    Zeroizing::new(random_bytes::<32>())
}

/// The words of an entropy, space-separated.
pub fn words(entropy: &[u8; 32]) -> Zeroizing<String> {
    let m = bip39::Mnemonic::from_entropy(entropy).expect("32 bytes is a valid BIP39 entropy");
    Zeroizing::new(m.words().collect::<Vec<_>>().join(" "))
}

/// The entropy of typed words: case, extra spaces and line breaks do not matter.
pub fn parse(typed: &str) -> Result<Zeroizing<[u8; 32]>, PhraseError> {
    let norm = Zeroizing::new(
        typed
            .split_whitespace()
            .map(str::to_lowercase)
            .collect::<Vec<_>>()
            .join(" "),
    );
    let n = norm.split_whitespace().count();
    if n != WORDS {
        return Err(PhraseError::Count(n));
    }
    let m =
        bip39::Mnemonic::parse_in_normalized(bip39::Language::English, &norm).map_err(
            |e| match e {
                bip39::Error::UnknownWord(i) => PhraseError::Word(i + 1),
                bip39::Error::BadWordCount(n) => PhraseError::Count(n),
                _ => PhraseError::Checksum,
            },
        )?;
    let (mut arr, len) = m.to_entropy_array();
    let mut out = Zeroizing::new([0u8; 32]);
    let ok = len == 32;
    if ok {
        out.copy_from_slice(&arr[..32]);
    }
    arr.zeroize();
    if ok {
        Ok(out)
    } else {
        Err(PhraseError::Count(n))
    }
}

struct Len32;
impl ring::hkdf::KeyType for Len32 {
    fn len(&self) -> usize {
        32
    }
}

/// KEK = HKDF-SHA256(salt = "pipestory-phrase-v1", ikm = entropy, info = "kek").
/// The entropy is 256 uniformly random bits, so no password stretching is needed (§2.3).
pub fn kek(entropy: &[u8; 32]) -> Zeroizing<[u8; 32]> {
    let prk = ring::hkdf::Salt::new(ring::hkdf::HKDF_SHA256, SALT).extract(entropy);
    let mut out = Zeroizing::new([0u8; 32]);
    prk.expand(&[b"kek"], Len32)
        .and_then(|okm| okm.fill(out.as_mut()))
        .expect("HKDF of 32 bytes cannot fail");
    out
}

/// The KEK of typed words.
/// The key the main-PC claim is sealed with (docs/RELAY.md §1.1): derived from the phrase key,
/// so only a PC that holds the recovery phrase can claim. Phones never get it.
pub fn brain_key(kek: &[u8; 32]) -> Key {
    let prk = ring::hkdf::Salt::new(ring::hkdf::HKDF_SHA256, SALT).extract(kek);
    let mut out = Zeroizing::new([0u8; 32]);
    prk.expand(&[b"pipestory brain claim v1"], Len32)
        .and_then(|okm| okm.fill(out.as_mut()))
        .expect("HKDF of 32 bytes cannot fail");
    Key::from_bytes(*out)
}

pub fn kek_of(typed: &str) -> Result<Zeroizing<[u8; 32]>, PhraseError> {
    let e = parse(typed)?;
    Ok(kek(&e))
}

/// What `backup/keywrap` holds, sealed with the KEK in the usual blob format.
pub fn seal_keywrap(kek: &[u8; 32], ring: &Keyring, pc_id: &str) -> Vec<u8> {
    let mut doc = ring.export();
    doc["v"] = json!(1);
    doc["pc_id"] = json!(pc_id);
    doc["made_ms"] = json!(now_ms());
    let text = Zeroizing::new(doc.to_string());
    Key::from_bytes(*kek).seal(KEYWRAP, text.as_bytes())
}

/// The keyring in `backup/keywrap`, opened with the KEK of the typed words.
pub fn open_keywrap(backend: &dyn Backend, typed: &str) -> Result<RingAndKek, String> {
    let kek = kek_of(typed).map_err(|e| e.ui())?;
    let blob = match backend.get(KEYWRAP) {
        Ok(b) => b,
        Err(e) if e.kind == ErrorKind::NotFound => return Err(PhraseError::None.ui()),
        Err(e) => return Err(e.msg),
    };
    let plain = Zeroizing::new(
        Key::from_bytes(*kek)
            .open(KEYWRAP, &blob)
            .map_err(|_| PhraseError::Wrong.ui())?,
    );
    let doc: Value = serde_json::from_slice(&plain).map_err(|_| PhraseError::Wrong.ui())?;
    let ring = Keyring::import(&doc).ok_or_else(|| PhraseError::Wrong.ui())?;
    Ok(RingAndKek { ring, kek })
}

/// A restored keyring and the phrase's KEK (kept to re-wrap after a later rotation).
/// The ring in `backup/keywrap`, opened with the phrase key this PC keeps (no words needed).
/// None: no phrase on this PC, no keywrap, or one made with another phrase.
pub fn open_keywrap_with(
    backend: &dyn Backend,
    kek: &[u8; 32],
) -> Result<Option<Keyring>, BackendError> {
    let blob = match backend.get(KEYWRAP) {
        Ok(b) => b,
        Err(e) if e.kind == ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e),
    };
    let Ok(plain) = Key::from_bytes(*kek).open(KEYWRAP, &blob) else {
        return Ok(None);
    };
    let plain = Zeroizing::new(plain);
    Ok(serde_json::from_slice::<Value>(&plain)
        .ok()
        .and_then(|d| Keyring::import(&d)))
}

pub struct RingAndKek {
    pub ring: Keyring,
    pub kek: Zeroizing<[u8; 32]>,
}

/// What the relay's `backup/keywrap` must reflect: the phrase and the key ids.
pub fn keywrap_tag(kek_id: &str, ring: &Keyring) -> String {
    let ids: Vec<String> = ring.all().iter().map(|k| k.id_hex()).collect();
    let unknown: Vec<&str> = ring
        .unknown
        .iter()
        .map(|u| u["key_id"].as_str().unwrap_or("?"))
        .collect();
    format!("{kek_id}:{}|{}", ids.join(","), unknown.join(","))
}

/// Upload `backup/keywrap` if the phrase or the keys changed since the last upload.
pub fn sync_keywrap(
    home: &std::path::Path,
    backend: &dyn Backend,
    ring: &Keyring,
    pc_id: &str,
    last_tag: &mut String,
) -> Result<bool, BackendError> {
    let Some((kek, kek_id)) = super::crypto::phrase_kek(home) else {
        return Ok(false);
    };
    // always the current and every readable key; entries this PC cannot open ride along
    // verbatim (`Keyring::export`), so a restore can read the newest backups and the claim
    let tag = keywrap_tag(&kek_id, ring);
    if *last_tag == tag {
        return Ok(false);
    }
    backend.put(KEYWRAP, &seal_keywrap(&kek, ring, pc_id))?;
    *last_tag = tag;
    Ok(true)
}

/// A phrase shown to the owner, waiting for the 3 confirmed words. Held in memory only.
pub struct Pending {
    entropy: Zeroizing<[u8; 32]>,
    /// the 1-based word positions the owner must type back
    pub ask: [usize; 3],
}

impl Pending {
    pub fn new() -> Pending {
        let mut ask = [0usize; 3];
        let mut n = 0;
        while n < 3 {
            // uniform over 1..=24: bytes ≥ 240 are drawn again
            let b = random_bytes::<1>()[0] as usize;
            let p = b % WORDS + 1;
            if b < 240 && !ask[..n].contains(&p) {
                ask[n] = p;
                n += 1;
            }
        }
        ask.sort();
        Pending {
            entropy: generate(),
            ask,
        }
    }

    pub fn words(&self) -> Zeroizing<String> {
        words(&self.entropy)
    }

    /// The typed words at `ask`, compared ignoring case and spaces.
    pub fn check(&self, answers: &[String]) -> bool {
        let w = self.words();
        let list: Vec<&str> = w.split(' ').collect();
        answers.len() == 3
            && self
                .ask
                .iter()
                .zip(answers)
                .all(|(p, a)| list[p - 1] == a.trim().to_lowercase())
    }

    /// The KEK of this phrase.
    pub fn kek(&self) -> Zeroizing<[u8; 32]> {
        kek(&self.entropy)
    }
}

impl Default for Pending {
    fn default() -> Self {
        Pending::new()
    }
}

#[cfg(test)]
mod tests {
    use super::super::backend::FolderBackend;
    use super::*;

    #[test]
    fn words_round_trip_and_typos_are_caught() {
        let e = generate();
        let w = words(&e);
        assert_eq!(w.split(' ').count(), 24);
        assert_eq!(*parse(&w).unwrap(), *e);
        // case and spacing do not matter
        let messy = format!("  {}\n", w.to_uppercase().replace(' ', "   "));
        assert_eq!(*parse(&messy).unwrap(), *e);
        let list: Vec<&str> = w.split(' ').collect();
        assert_eq!(
            parse(&list[..23].join(" ")).unwrap_err(),
            PhraseError::Count(23)
        );
        let mut bad = list.clone();
        bad[4] = "notaword";
        assert_eq!(parse(&bad.join(" ")).unwrap_err(), PhraseError::Word(5));
        // two different words swapped: the checksum catches it (all but 1 in 256 swaps)
        let caught = (1..24).filter(|j| list[*j] != list[0]).any(|j| {
            let mut swapped = list.clone();
            swapped.swap(0, j);
            parse(&swapped.join(" ")).is_err()
        });
        assert!(caught);
    }

    /// A fixed BIP39 vector (all-zero entropy) and the KEK derived from it.
    #[test]
    fn known_vector() {
        let w = words(&[0u8; 32]);
        assert!(w.starts_with("abandon abandon"));
        assert!(w.ends_with("abandon art"));
        let k = kek(&[0u8; 32]);
        assert_eq!(k.len(), 32);
        assert_ne!(*k, [0u8; 32]);
        assert_eq!(*kek_of(&w).unwrap(), *k);
    }

    #[test]
    fn keywrap_opens_only_with_the_phrase() {
        let root = std::env::temp_dir().join(format!("ps-relay-kw-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();
        let b = FolderBackend::new(&root);
        assert_eq!(
            open_keywrap(&b, &words(&generate())).err().unwrap(),
            PhraseError::None.ui()
        );
        let mut ring = Keyring::of(Key::generate());
        ring.old.push(super::super::crypto::RingKey {
            key: Key::generate(),
            created_ms: 1,
            retired_ms: 2,
        });
        let e = generate();
        b.put(KEYWRAP, &seal_keywrap(&kek(&e), &ring, "pc-1"))
            .unwrap();
        let got = open_keywrap(&b, &words(&e)).ok().unwrap();
        assert_eq!(got.ring.id_hex(), ring.id_hex());
        assert_eq!(got.ring.old.len(), 1);
        assert_eq!(got.ring.old[0].key.raw(), ring.old[0].key.raw());
        assert_eq!(
            open_keywrap(&b, &words(&generate())).err().unwrap(),
            PhraseError::Wrong.ui()
        );
    }

    #[test]
    fn pending_asks_three_different_words() {
        for _ in 0..50 {
            let p = Pending::new();
            assert!(p.ask[0] < p.ask[1] && p.ask[1] < p.ask[2] && p.ask[2] <= 24);
            let w = p.words();
            let list: Vec<&str> = w.split(' ').collect();
            let good: Vec<String> = p
                .ask
                .iter()
                .map(|i| format!(" {} ", list[i - 1].to_uppercase()))
                .collect();
            assert!(p.check(&good));
            let mut bad = good.clone();
            bad[2] = "zzz".into();
            assert!(!p.check(&bad));
            assert!(!p.check(&good[..2]));
        }
    }
}
