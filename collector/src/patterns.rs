//! Pattern matching shared by passive and denylist rules. All matching is
//! case-insensitive. A pattern containing `*` or `?` is a glob over the whole
//! string; otherwise app patterns must equal the exe name and title patterns
//! match as a substring. The Python pipeline implements the same rules.

pub fn glob(pattern: &str, text: &str) -> bool {
    let p: Vec<char> = pattern.to_lowercase().chars().collect();
    let t: Vec<char> = text.to_lowercase().chars().collect();
    let (mut pi, mut ti) = (0usize, 0usize);
    let (mut star, mut mark) = (None::<usize>, 0usize);
    while ti < t.len() {
        if pi < p.len() && (p[pi] == '?' || p[pi] == t[ti]) {
            pi += 1;
            ti += 1;
        } else if pi < p.len() && p[pi] == '*' {
            star = Some(pi);
            mark = ti;
            pi += 1;
        } else if let Some(s) = star {
            pi = s + 1;
            mark += 1;
            ti = mark;
        } else {
            return false;
        }
    }
    while pi < p.len() && p[pi] == '*' {
        pi += 1;
    }
    pi == p.len()
}

fn has_wildcard(p: &str) -> bool {
    p.contains('*') || p.contains('?')
}

pub fn app_matches(patterns: &[String], exe: &str) -> bool {
    patterns.iter().any(|p| {
        let p = p.trim();
        !p.is_empty()
            && if has_wildcard(p) {
                glob(p, exe)
            } else {
                p.eq_ignore_ascii_case(exe)
            }
    })
}

pub fn title_matches(patterns: &[String], title: &str) -> bool {
    let lower = title.to_lowercase();
    patterns.iter().any(|p| {
        let p = p.trim();
        !p.is_empty()
            && if has_wildcard(p) {
                glob(p, title)
            } else {
                lower.contains(&p.to_lowercase())
            }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn v(xs: &[&str]) -> Vec<String> {
        xs.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn globbing() {
        assert!(glob("docs.*", "docs.python.org"));
        assert!(glob("*bank*", "My BANK login"));
        assert!(glob("a?c", "abc"));
        assert!(!glob("a?c", "abbc"));
        assert!(!glob("docs.*", "mydocs.org"));
    }

    #[test]
    fn apps_are_exact_case_insensitive() {
        assert!(app_matches(&v(&["Zoom.exe"]), "zoom.EXE"));
        assert!(!app_matches(&v(&["Zoom.exe"]), "Zoomer.exe"));
        assert!(app_matches(&v(&["*pass*.exe"]), "1Password.exe"));
        assert!(!app_matches(&v(&[""]), "x.exe"));
    }

    #[test]
    fn titles_are_substrings() {
        assert!(title_matches(&v(&["YouTube"]), "Lofi beats - youtube - Google Chrome"));
        assert!(!title_matches(&v(&["Netflix"]), "Inbox"));
        assert!(title_matches(&v(&["Private*"]), "Private browsing"));
    }
}
