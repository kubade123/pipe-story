//! To-dos for the phone (0.24). `todos.json` in the data folder is written only by the
//! pipeline (pipeline/pipestory/todos.py); this module reads it, and a tick from the phone
//! is dropped as a small file in `todo_inbox/` that the pipeline merges on its next run
//! (the latest timestamp wins, so a later change made on the PC stays).
//!
//! * `GET /v1/todos` -> `{todos: [...], server_time_ms}` (open and done; never dropped).
//! * `POST /v1/todos` `{changes: [{id, status: open|done, updated_ms}]}` -> the same list.
//!
//! The list answered always has the pending ticks applied, so the phone sees its own tick.

use std::fs;
use std::path::Path;

use serde_json::{json, Value};

use super::store::{now_ms, read_json, write_atomic};

const MAX_CHANGES: usize = 200;
const KEYS: [&str; 10] = [
    "id",
    "text",
    "note_id",
    "quote",
    "created_day",
    "due_day",
    "status",
    "done_by",
    "source",
    "suggested",
];

pub fn valid_id(s: &str) -> bool {
    // `td-<hex>` from a note, `td-m<hex>` added by hand
    let Some(rest) = s.strip_prefix("td-") else {
        return false;
    };
    let rest = rest.strip_prefix('m').unwrap_or(rest);
    s.len() <= 32
        && !rest.is_empty()
        && rest
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn inbox(home: &Path) -> std::path::PathBuf {
    home.join("todo_inbox")
}

/// The to-dos as the phone shows them: pipeline file + pending ticks (latest `updated_ms` wins).
pub fn list(home: &Path) -> Value {
    let doc = read_json(&home.join("todos.json")).unwrap_or(Value::Null);
    let mut items: Vec<Value> = doc
        .get("todos")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let mut events: Vec<Value> = fs::read_dir(inbox(home))
        .map(|r| {
            r.flatten()
                .filter(|e| e.file_name().to_string_lossy().ends_with(".json"))
                .filter_map(|e| read_json(&e.path()))
                .collect()
        })
        .unwrap_or_default();
    events.sort_by_key(|e| e["updated_ms"].as_u64().unwrap_or(0));
    for ev in &events {
        let (Some(id), Some(st), ms) = (
            ev["id"].as_str(),
            ev["status"].as_str(),
            ev["updated_ms"].as_u64().unwrap_or(0),
        ) else {
            continue;
        };
        if let Some(t) = items.iter_mut().find(|t| t["id"] == id) {
            if ms > t["updated_ms"].as_u64().unwrap_or(0) {
                t["status"] = json!(st);
                t["updated_ms"] = json!(ms);
                t["done_by"] = if st == "done" {
                    json!(if t["suggested"].is_object() {
                        "suggested"
                    } else {
                        "you"
                    })
                } else {
                    Value::Null
                };
                t["suggested"] = Value::Null;
            }
        }
    }
    let out: Vec<Value> = items
        .into_iter()
        .filter(|t| t["status"] != "dropped")
        .map(|t| {
            let mut o = serde_json::Map::new();
            for k in KEYS {
                o.insert(k.to_string(), t.get(k).cloned().unwrap_or(Value::Null));
            }
            o.insert(
                "updated_ms".into(),
                t.get("updated_ms").cloned().unwrap_or(json!(0)),
            );
            Value::Object(o)
        })
        .collect();
    json!({ "todos": out, "server_time_ms": now_ms() })
}

/// Store the phone's ticks. `Err` = a bad request (the whole call is refused).
pub fn receive(home: &Path, b: &Value) -> Result<Value, String> {
    let changes = b
        .get("changes")
        .and_then(Value::as_array)
        .ok_or("changes missing")?;
    if changes.len() > MAX_CHANGES {
        return Err("too many changes".into());
    }
    let now = now_ms();
    let mut ok = Vec::new();
    for c in changes {
        let id = c.get("id").and_then(Value::as_str).unwrap_or("");
        let st = c.get("status").and_then(Value::as_str).unwrap_or("");
        let ms = c.get("updated_ms").and_then(Value::as_u64).unwrap_or(0);
        if !valid_id(id) || !matches!(st, "open" | "done") || ms == 0 {
            return Err("bad change".into());
        }
        // a phone clock running ahead must not outvote a later change on the PC
        ok.push(json!({ "id": id, "status": st, "updated_ms": ms.min(now) }));
    }
    let dir = inbox(home);
    for (i, ev) in ok.iter().enumerate() {
        let name = format!("{}-{}-{}.json", now, i, super::random_hex(4));
        write_atomic(&dir.join(name), ev.to_string().as_bytes()).map_err(|e| e.to_string())?;
    }
    Ok(list(home))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn home(tag: &str) -> std::path::PathBuf {
        let h = std::env::temp_dir().join(format!("ps-todos-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&h);
        fs::create_dir_all(&h).unwrap();
        h
    }

    #[test]
    fn tick_is_applied_and_older_than_pc_is_not() {
        let h = home("a");
        let now = now_ms();
        fs::write(
            h.join("todos.json"),
            json!({"v":1,"todos":[
                {"id":"td-aaaa","text":"x","status":"open","updated_ms":now - 10_000,"created_day":"2026-11-27","due_day":"2026-11-28","source":"note"},
                {"id":"td-bbbb","text":"y","status":"open","updated_ms":now - 1_000,"created_day":"2026-11-27","due_day":"2026-11-28","source":"note"},
                {"id":"td-cccc","text":"z","status":"dropped","updated_ms":1,"created_day":"2026-11-27","due_day":"2026-11-28","source":"note"}
            ]})
            .to_string(),
        )
        .unwrap();
        let r = receive(
            &h,
            &json!({"changes":[
                {"id":"td-aaaa","status":"done","updated_ms":now - 5_000},
                {"id":"td-bbbb","status":"done","updated_ms":now - 5_000}
            ]}),
        )
        .unwrap();
        let t = r["todos"].as_array().unwrap();
        assert_eq!(t.len(), 2, "dropped is never sent");
        assert_eq!(t[0]["status"], "done");
        assert_eq!(t[0]["done_by"], "you");
        assert_eq!(
            t[1]["status"], "open",
            "the PC changed it later: the PC wins"
        );
        assert_eq!(fs::read_dir(inbox(&h)).unwrap().count(), 2);
    }

    #[test]
    fn bad_changes_are_refused() {
        assert!(valid_id("td-m1f3a9c0b2") && valid_id("td-1f3a9c0b2e"));
        let h = home("b");
        for b in [
            json!({}),
            json!({"changes":[{"id":"../x","status":"done","updated_ms":5}]}),
            json!({"changes":[{"id":"td-aa","status":"dropped","updated_ms":5}]}),
            json!({"changes":[{"id":"td-","status":"done","updated_ms":5}]}),
            json!({"changes":[{"id":"td-aa","status":"done"}]}),
        ] {
            assert!(receive(&h, &b).is_err(), "{b}");
        }
        assert!(!inbox(&h).exists());
    }
}
