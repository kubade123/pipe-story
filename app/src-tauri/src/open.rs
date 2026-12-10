//! "Open" buttons on the Home "where you left off" card: a web address goes to the default
//! browser, a file or folder to its default app. Only ever called by a click; nothing is
//! opened on its own. Web addresses must be http(s); a path must be absolute, exist and not
//! be something that would run (programs, scripts, shortcuts).

use std::path::Path;
use std::process::Command;

const RISKY: &[&str] = &[
    "exe",
    "msc",
    "chm",
    "appref-ms",
    "settingcontent-ms",
    "scf",
    "iso",
    "img",
    "vhd",
    "vhdx",
    "xll",
    "ps1xml",
    "psd1",
    "mht",
    "mhtml",
    "website",
    "diagcab",
    "search-ms",
    "library-ms",
    "bat",
    "cmd",
    "com",
    "msi",
    "msp",
    "scr",
    "pif",
    "lnk",
    "url",
    "vbs",
    "vbe",
    "js",
    "jse",
    "wsf",
    "wsh",
    "ps1",
    "psm1",
    "reg",
    "jar",
    "hta",
    "cpl",
    "dll",
    "sys",
    "appx",
    "msix",
    "application",
    "gadget",
    "inf",
    "sh",
];

pub(crate) fn is_web_url(s: &str) -> bool {
    let low = s.to_ascii_lowercase();
    (low.starts_with("http://") || low.starts_with("https://"))
        && !s.chars().any(|c| c.is_control() || c.is_whitespace())
}

/// `Ok(())` when the path may be opened.
pub(crate) fn check_path(p: &Path) -> Result<(), String> {
    if !p.is_absolute()
        || p.components()
            .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err("not an absolute path".into());
    }
    if !p.exists() {
        return Err("it is not there any more".into());
    }
    if p.is_file() {
        let ext = p
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        if RISKY.contains(&ext.as_str()) {
            return Err("this kind of file is not opened from here".into());
        }
    }
    Ok(())
}

fn spawn(program: &str, args: &[&str]) -> Result<(), String> {
    Command::new(program)
        .args(args)
        .spawn()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

/// `kind` is "url" or "path".
#[tauri::command]
pub fn open_target(kind: String, target: String) -> Result<(), String> {
    match kind.as_str() {
        "url" => {
            if !is_web_url(&target) {
                return Err("only http(s) addresses are opened".into());
            }
            if cfg!(windows) {
                spawn("rundll32", &["url.dll,FileProtocolHandler", &target])
            } else {
                spawn("xdg-open", &[&target])
            }
        }
        "path" => {
            check_path(Path::new(&target))?;
            if cfg!(windows) {
                spawn("explorer", &[&target])
            } else {
                spawn("xdg-open", &[&target])
            }
        }
        _ => Err("unknown kind".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_plain_web_urls() {
        assert!(is_web_url("https://example.com/a"));
        assert!(is_web_url("HTTP://example.com"));
        assert!(!is_web_url("file:///c:/windows/system32/calc.exe"));
        assert!(!is_web_url("javascript:alert(1)"));
        assert!(!is_web_url("https://a.com/ b"));
        assert!(!is_web_url("https://a.com/\n--flag"));
    }

    #[test]
    fn paths_must_exist_and_not_run() {
        let dir = std::env::temp_dir().join(format!("ps-open-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let note = dir.join("note.txt");
        let tool = dir.join("tool.exe");
        std::fs::write(&note, "x").unwrap();
        std::fs::write(&tool, "x").unwrap();
        assert!(check_path(&note).is_ok());
        assert!(check_path(&dir).is_ok());
        assert!(check_path(&tool).is_err());
        for ext in [
            "msc",
            "chm",
            "appref-ms",
            "iso",
            "vhdx",
            "search-ms",
            "library-ms",
        ] {
            let f = dir.join(format!("x.{ext}"));
            std::fs::write(&f, "x").unwrap();
            assert!(check_path(&f).is_err(), "{ext}");
        }
        assert!(check_path(&dir.join("gone.txt")).is_err());
        assert!(check_path(Path::new("relative.txt")).is_err());
        std::fs::remove_dir_all(&dir).ok();
    }
}
