// Writes tests/vectors/relay.json (RELAY.md §2): `cargo run -q --manifest-path tools/relay-vector/Cargo.toml > tests/vectors/relay.json`
// Generates tests/vectors/relay.json with the crates RELAY.md names (chacha20poly1305, ring).
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use chacha20poly1305::{aead::{Aead, KeyInit, Payload}, XChaCha20Poly1305, XNonce};
use ring::{hkdf, hmac};
use serde_json::json;

struct L(usize);
impl hkdf::KeyType for L { fn len(&self) -> usize { self.0 } }

fn derive(k: &[u8], info: &str) -> Vec<u8> {
    let prk = hkdf::Salt::new(hkdf::HKDF_SHA256, b"pipestory-relay-v1").extract(k);
    let infos = [info.as_bytes()];
    let okm = prk.expand(&infos, L(32)).unwrap();
    let mut out = vec![0u8; 32];
    okm.fill(&mut out).unwrap();
    out
}
fn mac(k: &[u8], msg: &[u8]) -> Vec<u8> {
    hmac::sign(&hmac::Key::new(hmac::HMAC_SHA256, k), msg).as_ref().to_vec()
}

fn main() {
    let k: Vec<u8> = (0u8..32).collect();
    let key_id = mac(&k, b"pipestory relay key id")[..8].to_vec();
    let blob_key = derive(&k, "blob");
    let name_key = derive(&k, "name");
    let name = |label: &str| hex::encode(mac(&name_key, label.as_bytes()))[..32].to_string();
    let device = "android-0123456789abcdef";
    let dev = name(&format!("device:{device}"))[..16].to_string();
    let labels = ["pub:manifest", "pub:ready", "pub:episodes", "pub:episode/2026-12-15", "pub:stats", "chunk:abc"];
    let names: Vec<_> = labels.iter().map(|l| json!({"label": l, "name": name(l)})).collect();
    let cipher = XChaCha20Poly1305::new_from_slice(&blob_key).unwrap();
    let cases = [
        (format!("published/{}", name("pub:ready")), r#"{"date":"2026-12-15","episode_id":"2026-12-15","title":"Hari yang panjang","at_ms":1765843200000}"#.to_string(), [7u8; 24]),
        (format!("outbox/{dev}/00112233445566778899aabbccddeeff"), r#"{"v":1,"device_id":"android-0123456789abcdef","created_ms":1765843200000,"calls":[],"edits":[{"op":"todo.status","target":"td-1f3a9c0b2e","value":"done","device":"android-0123456789abcdef","hlc":"001765843200000-0000-android-0123456789abcdef"}]}"#.to_string(), {let mut n=[0u8;24]; for (i,b) in n.iter_mut().enumerate(){*b=(0xa0+i) as u8;} n}),
        (format!("published/{}", name("pub:episodes")), String::new(), [0u8; 24]),
    ];
    let blobs: Vec<_> = cases.iter().map(|(path, pt, nonce)| {
        let mut head = b"PSR1".to_vec();
        head.extend_from_slice(&key_id);
        let mut aad = head.clone();
        aad.extend_from_slice(path.as_bytes());
        let ct = cipher.encrypt(XNonce::from_slice(nonce), Payload { msg: pt.as_bytes(), aad: &aad }).unwrap();
        let mut blob = head.clone();
        blob.extend_from_slice(nonce);
        blob.extend_from_slice(&ct);
        json!({"path": path, "nonce_hex": hex::encode(nonce), "plaintext": pt, "blob_b64": B64.encode(&blob)})
    }).collect();
    let v = json!({
        "about": "RELAY.md §2 test vector: made with RustCrypto chacha20poly1305 + ring (tools/relay-vector). The PC (sync/relay/crypto.rs) and the phone (RelayCryptoTest.kt) both check it.",
        "key_b64": B64.encode(&k),
        "key_id": hex::encode(&key_id),
        "blob_key_hex": hex::encode(&blob_key),
        "name_key_hex": hex::encode(&name_key),
        "device_id": device,
        "device_folder": dev,
        "names": names,
        "blobs": blobs,
    });
    println!("{}", serde_json::to_string_pretty(&v).unwrap());
}
