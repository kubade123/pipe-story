//! Secrets kept with OS protection (docs/RELAY.md §2.1): the relay key and the Google
//! refresh token. Windows: DPAPI for the current user (`CryptProtectData`). Elsewhere
//! (Linux tests, a headless `pipestory-sync`): the secret itself in a file of mode 600.
//!
//! A wrap is a small JSON object: `{"kind": "dpapi", "blob": b64}` or `{"kind": "file", "key": b64}`.

use std::path::Path;

use base64::engine::general_purpose::STANDARD as B64;
use base64::Engine;
use serde_json::{json, Value};

#[cfg(windows)]
mod dpapi {
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{
        CryptProtectData, CryptUnprotectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };

    fn run(data: &[u8], protect: bool) -> Option<Vec<u8>> {
        let input = CRYPT_INTEGER_BLOB {
            cbData: data.len() as u32,
            pbData: data.as_ptr() as *mut u8,
        };
        let mut out = CRYPT_INTEGER_BLOB {
            cbData: 0,
            pbData: std::ptr::null_mut(),
        };
        // SAFETY: plain Win32 calls; `input` points at `data` for the call's duration and
        // the output buffer is copied, then freed with LocalFree as the API requires.
        unsafe {
            let ok = if protect {
                CryptProtectData(
                    &input,
                    std::ptr::null(),
                    std::ptr::null(),
                    std::ptr::null(),
                    std::ptr::null(),
                    CRYPTPROTECT_UI_FORBIDDEN,
                    &mut out,
                )
            } else {
                CryptUnprotectData(
                    &input,
                    std::ptr::null_mut(),
                    std::ptr::null(),
                    std::ptr::null(),
                    std::ptr::null(),
                    CRYPTPROTECT_UI_FORBIDDEN,
                    &mut out,
                )
            };
            if ok == 0 || out.pbData.is_null() {
                return None;
            }
            let v = std::slice::from_raw_parts(out.pbData, out.cbData as usize).to_vec();
            LocalFree(out.pbData as _);
            Some(v)
        }
    }

    pub fn protect(data: &[u8]) -> Option<Vec<u8>> {
        run(data, true)
    }
    pub fn unprotect(data: &[u8]) -> Option<Vec<u8>> {
        run(data, false)
    }
}

/// Wrap a secret with the best protection this OS has.
pub fn protect(secret: &[u8]) -> Result<Value, String> {
    #[cfg(windows)]
    {
        let b = dpapi::protect(secret).ok_or("Windows could not protect the secret (DPAPI)")?;
        Ok(json!({ "kind": "dpapi", "blob": B64.encode(b) }))
    }
    #[cfg(not(windows))]
    {
        Ok(json!({ "kind": "file", "key": B64.encode(secret) }))
    }
}

/// The secret of a wrap made by [`protect`] on this machine (None: another user/PC, damaged).
pub fn unprotect(w: &Value) -> Option<Vec<u8>> {
    match w.get("kind")?.as_str()? {
        #[cfg(windows)]
        "dpapi" => dpapi::unprotect(&B64.decode(w.get("blob")?.as_str()?).ok()?),
        "file" => B64.decode(w.get("key")?.as_str()?).ok(),
        _ => None,
    }
}

/// Write a file only this user can read (mode 600 on Unix; the data folder's ACL on Windows).
pub fn write_private(p: &Path, bytes: &[u8]) -> std::io::Result<()> {
    if let Some(dir) = p.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let mut tmp_name = p.file_name().unwrap_or_default().to_os_string();
    tmp_name.push(".tmp");
    let tmp = p.with_file_name(tmp_name);
    {
        use std::io::Write;
        let mut o = std::fs::OpenOptions::new();
        o.write(true).create(true).truncate(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            o.mode(0o600);
        }
        let mut f = o.open(&tmp)?;
        f.write_all(bytes)?;
        f.sync_all()?;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o600))?;
    }
    std::fs::rename(&tmp, p)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wrap_round_trip() {
        let w = protect(b"refresh-token").unwrap();
        assert_eq!(unprotect(&w).unwrap(), b"refresh-token");
        assert!(unprotect(&json!({"kind": "phrase"})).is_none());
    }
}
