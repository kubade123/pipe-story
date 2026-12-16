//! What the main PC publishes for phones (docs/RELAY.md §6): the JSON answers of the LAN
//! GET calls, each as one sealed blob at `published/<name("pub:" + label)>`, plus a manifest
//! and the "episode ready" marker. Only what changed is uploaded.

use std::collections::BTreeMap;

use serde_json::{json, Value};

use super::super::store::now_ms;
use super::super::{api, sha256_hex, Shared};
use super::backend::{Backend, BackendError};
use super::crypto::Key;
use super::State;

/// Episodes older than this (counted from the newest) are not published.
pub const DAYS: usize = 30;

pub fn path(key: &Key, label: &str) -> String {
    format!("published/{}", key.name(&format!("pub:{label}")))
}

/// Keys whose value changes on every call (the time of the answer): left out, so an
/// unchanged answer has an unchanged hash and is not uploaded again.
fn steady(mut v: Value) -> Value {
    if let Some(o) = v.as_object_mut() {
        o.remove("server_time_ms");
    }
    v
}

fn get(sh: &Shared, p: &str) -> Option<Value> {
    match api::relay_get(sh, p) {
        (200, v) => Some(steady(v)),
        _ => None,
    }
}

/// label -> plaintext of everything that should be published now. With `full = false`
/// (the PC is paused) only the pause state; the rest of the manifest stays as it was.
/// `known` labels are not rebuilt (thumbnails: their pictures never change).
pub fn collect(
    sh: &Shared,
    full: bool,
    known: &BTreeMap<String, Value>,
) -> BTreeMap<String, Vec<u8>> {
    let mut out: BTreeMap<String, Value> = BTreeMap::new();
    if let Some(v) = get(sh, "/v1/pause") {
        out.insert("pause".into(), v);
    }
    if !full {
        return out
            .into_iter()
            .map(|(k, v)| (k, v.to_string().into_bytes()))
            .collect();
    }
    let mut thumbs: Vec<String> = Vec::new();
    if let Some(index) = get(sh, "/v1/episodes") {
        let list: Vec<Value> = index["episodes"].as_array().cloned().unwrap_or_default();
        let mut days: Vec<String> = list
            .iter()
            .filter_map(|e| e["story_date"].as_str().map(str::to_string))
            .collect();
        days.dedup();
        days.truncate(DAYS);
        if let Some(newest) = list.first() {
            out.insert(
                "ready".into(),
                json!({"date": newest["story_date"], "episode_id": newest["id"], "title": newest["title"]}),
            );
        }
        for e in &list {
            let (Some(id), Some(day)) = (e["id"].as_str(), e["story_date"].as_str()) else {
                continue;
            };
            if !days.iter().any(|d| d == day) {
                continue;
            }
            if let Some(ep) = get(sh, &format!("/v1/episodes/{id}")) {
                for p in ep["photos"].as_array().into_iter().flatten() {
                    let (Some(kind @ ("shot" | "mine")), Some(img)) =
                        (p["kind"].as_str(), p["image"].as_str())
                    else {
                        continue;
                    };
                    let file = img.trim_start_matches("shots/");
                    thumbs.push(format!("thumb/{day}/{kind}/{file}"));
                }
                out.insert(format!("episode/{id}"), ep);
            }
        }
        for day in &days {
            for (what, label) in [("modes", "modes"), ("notes", "notes"), ("photos", "photos")] {
                if let Some(v) = get(sh, &format!("/v1/episodes/{day}/{what}")) {
                    out.insert(format!("{label}/{day}"), v);
                }
            }
            if let Some(mine) = out.get(&format!("photos/{day}")) {
                for p in mine["photos"].as_array().into_iter().flatten() {
                    if let Some(f) = p["file"].as_str() {
                        thumbs.push(format!("thumb/{day}/mine/{f}"));
                    }
                }
            }
        }
        out.insert("episodes".into(), index);
    }
    if let Some(stats) = get(sh, "/v1/stats") {
        for (period, pages) in stats["pages"].as_object().into_iter().flatten() {
            for from in pages.as_object().into_iter().flatten().map(|(k, _)| k) {
                let page = format!("{period}.{from}");
                if let Some(v) = get(sh, &format!("/v1/stats/{page}")) {
                    out.insert(format!("stats/{page}"), v);
                }
            }
        }
        out.insert("stats".into(), stats);
    }
    for (label, p) in [("todos", "/v1/todos"), ("feedback", "/v1/feedback")] {
        if let Some(v) = get(sh, p) {
            out.insert(label.into(), v);
        }
    }
    let mut bytes: BTreeMap<String, Vec<u8>> = out
        .into_iter()
        .map(|(k, v)| (k, v.to_string().into_bytes()))
        .collect();
    thumbs.sort();
    thumbs.dedup();
    for t in thumbs {
        if known.contains_key(&t) {
            bytes.insert(t, Vec::new()); // kept as published (empty = unchanged)
            continue;
        }
        let (date, tail) = t["thumb/".len()..].split_once('/').unwrap_or(("", ""));
        if let Some(v) = get(sh, &format!("/v1/episodes/{date}/thumb/{tail}")) {
            bytes.insert(t, v.to_string().into_bytes());
        }
    }
    bytes
}

#[derive(Debug, Default)]
pub struct Report {
    pub uploaded: usize,
    pub deleted: usize,
    pub ready_changed: bool,
}

/// Upload what changed, then the manifest, then `ready`; delete what dropped out.
pub fn publish(
    sh: &Shared,
    backend: &dyn Backend,
    key: &Key,
    state: &mut State,
    full: bool,
) -> Result<Report, BackendError> {
    let mut rep = Report::default();
    let now = now_ms();
    let items = collect(sh, full, &state.published);
    let mut entries = state.published.clone();
    let ready = items.get("ready").cloned();
    for (label, plain) in &items {
        if label == "ready" || (plain.is_empty() && entries.contains_key(label)) {
            continue;
        }
        let sha = sha256_hex(plain);
        if entries.get(label).and_then(|e| e["sha256"].as_str()) == Some(sha.as_str()) {
            continue;
        }
        let p = path(key, label);
        backend.put(&p, &key.seal(&p, plain))?;
        rep.uploaded += 1;
        entries.insert(
            label.clone(),
            json!({"name": p, "sha256": sha, "size": plain.len()}),
        );
    }
    // a full publish knows the whole set: what is not in it any more goes
    let gone: Vec<String> = if full {
        entries
            .keys()
            .filter(|l| !items.contains_key(*l) && *l != "ready")
            .cloned()
            .collect()
    } else {
        Vec::new()
    };
    for l in &gone {
        entries.remove(l);
    }
    let manifest = json!({
        "v": 1, "pc_id": sh.pc_id, "pc_name": sh.pc_name, "key_id": key.id_hex(),
        "generated_ms": now, "entries": entries,
    });
    if entries != state.published || rep.uploaded > 0 || state.manifest_ms == 0 {
        let p = path(key, "manifest");
        backend.put(&p, &key.seal(&p, manifest.to_string().as_bytes()))?;
        state.manifest_ms = now;
    }
    if let Some(r) = ready {
        let sha = sha256_hex(&r);
        if state.ready_sha != sha {
            let mut doc: Value = serde_json::from_slice(&r).unwrap_or(Value::Null);
            doc["at_ms"] = json!(now);
            let p = path(key, "ready");
            backend.put(&p, &key.seal(&p, doc.to_string().as_bytes()))?;
            state.ready_sha = sha;
            rep.ready_changed = true;
        }
    }
    for l in &gone {
        if let Some(old) = state.published.get(l).and_then(|e| e["name"].as_str()) {
            backend.delete(old)?;
            rep.deleted += 1;
        }
    }
    state.published = entries;
    Ok(rep)
}
