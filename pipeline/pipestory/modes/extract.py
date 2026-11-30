"""Silver for the modes (DATA_MODEL.md §6 rule 8): what a day's work and
learning were made of, from the scrubbed timeline only.

silver_work_items       one row per project, file and shipping signal of day D
silver_learning_topics  one row per topic learned on D (docs/Q&A/tutorial pages
                        that were on screen, a file type used for the first time,
                        "I learned ..." in a note, learning apps on the phone)
dim_skill               skills across all days (learning and doing time)

Deterministic and rebuilt per story_date like every silver table."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta

from ..config import Config
from ..patterns import domain_matches
from ..sources import android
from ..sources.android import PC_SQL, PHONE_SQL
from ..story import BROWSER_APPS, app_name, clean_title, files_in, project_in

EXT_SKILLS = {
    "py": "Python", "ipynb": "Python", "rs": "Rust", "sql": "SQL", "ts": "TypeScript", "tsx": "TypeScript", "js": "JavaScript",
    "jsx": "JavaScript", "mjs": "JavaScript", "svelte": "Svelte", "vue": "Vue", "go": "Go", "java": "Java", "kt": "Kotlin",
    "rb": "Ruby", "cs": "C#", "cpp": "C++", "cc": "C++", "hpp": "C++", "c": "C", "h": "C", "sh": "Shell", "ps1": "PowerShell",
    "psm1": "PowerShell", "tf": "Terraform", "dbt": "dbt", "scala": "Scala", "r": "R", "yml": "YAML", "yaml": "YAML",
    "html": "HTML/CSS", "css": "HTML/CSS", "scss": "HTML/CSS", "xlsx": "Excel", "xlsm": "Excel", "xls": "Excel", "csv": "Data files",
    "parquet": "Parquet", "docx": "Writing", "doc": "Writing", "md": "Writing", "pptx": "Presentations", "ppt": "Presentations",
}  # fmt: skip
KEYWORD_SKILLS = {
    "duckdb": "DuckDB", "airflow": "Airflow", "spark": "Spark", "pyspark": "Spark", "pandas": "pandas", "polars": "Polars",
    "docker": "Docker", "kubernetes": "Kubernetes", "k8s": "Kubernetes", "terraform": "Terraform", "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL", "psql": "PostgreSQL", "clickhouse": "ClickHouse", "dbt": "dbt", "react": "React", "svelte": "Svelte",
    "tauri": "Tauri", "rust": "Rust", "cargo": "Rust", "python": "Python", "zoneinfo": "Python", "sql": "SQL", "window functions": "SQL",
    "aws": "AWS", "bigquery": "BigQuery", "snowflake": "Snowflake", "kafka": "Kafka", "typescript": "TypeScript", "git": "Git",
    "regex": "Regex", "kotlin": "Kotlin", "android": "Android", "excel": "Excel", "partition pruning": "Query tuning",
}  # fmt: skip
APP_SKILLS = {"dbeaver.exe": "SQL", "ssms.exe": "SQL", "datagrip64.exe": "SQL", "excel.exe": "Excel", "docker desktop.exe": "Docker", "postman.exe": "APIs"}
SIGNALS = [
    ("push", re.compile(r"\bgit push\b|\bgh pr create\b|\bpull request\b", re.I)),
    ("deploy", re.compile(r"\b(deploy|release|publish)\b", re.I)),
    ("tests", re.compile(r"\b(pytest|cargo test|npm (?:run )?test|go test|dotnet test|vitest)\b", re.I)),
    ("commit", re.compile(r"\bgit commit\b", re.I)),
]
TERMINALS = {"windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "wt.exe", "bash.exe", "wsl.exe", "alacritty.exe", "wezterm-gui.exe"}
COMMS = {"slack.exe", "ms-teams.exe", "teams.exe", "outlook.exe", "olk.exe", "whatsapp.exe", "telegram.exe", "discord.exe", "zoom.exe", "spotify.exe", "applicationframehost.exe"}
LEARNING_DOMAINS = [
    "stackoverflow.com", "*.stackexchange.com", "superuser.com", "serverfault.com", "docs.*", "*.readthedocs.io", "readthedocs.org",
    "developer.mozilla.org", "learn.microsoft.com", "*.w3schools.com", "w3schools.com", "realpython.com", "*.geeksforgeeks.org",
    "geeksforgeeks.org", "dev.to", "*.medium.com", "medium.com", "en.wikipedia.org", "id.wikipedia.org", "*.coursera.org", "*.udemy.com",
    "duckdb.org", "doc.rust-lang.org", "*.python.org", "pkg.go.dev", "kotlinlang.org", "svelte.dev", "react.dev", "tauri.app", "freecodecamp.org",
    "*.freecodecamp.org", "kaggle.com", "*.kaggle.com", "arxiv.org", "khanacademy.org", "*.khanacademy.org",
]  # fmt: skip
VIDEO_DOMAINS = ["youtube.com", "*.youtube.com", "youtu.be", "vimeo.com"]
R_TUTORIAL = re.compile(r"\b(tutorial|course|lecture|talk|explained|how to|introduction|intro to|guide|crash course|belajar|cara)\b", re.I)
PHONE_LEARNING = {"com.duolingo": "Duolingo", "com.amazon.kindle": "Kindle", "org.coursera.android": "Coursera", "com.udemy.android": "Udemy",
                  "com.medium.reader": "Medium", "org.wikipedia": "Wikipedia", "com.ichi2.anki": "Anki", "org.khanacademy.android": "Khan Academy"}
R_LEARNED = re.compile(r"\b(learned|learnt|today i learned|til|figured out|found out|realized|realised|belajar|baru tahu|ternyata)\b", re.I)
# "Today I learned that X." / "TIL: X" / "Hari ini aku belajar bahwa X." -> "X"
R_TIL_LEAD = re.compile(
    r"^(?:(?:so|and|finally|anyway|jadi|akhirnya)[,\s]+)?(?:"
    r"til\b[:,]?|today\s+i\s+learn(?:ed|t)|i\s+(?:just\s+)?(?:learn(?:ed|t)|found\s+out|figured\s+out|reali[sz]ed)|"
    r"(?:hari\s+ini\s+)?(?:aku|saya|gue|gw)\s+(?:baru\s+)?(?:belajar|tahu)|baru\s+tahu|ternyata)"
    r"\s*(?:that|about|bahwa|kalau|kalo|tentang|soal)?\s*[:,]?\s*", re.I)


def til_statement(sentence: str) -> str:
    """What was learned, without the "Today I learned (that)" lead-in and the final dot."""
    s = sentence.strip()
    m = R_TIL_LEAD.search(s)
    if m and m.start() <= 40 and len(s[m.end():].split()) >= 3:
        s = s[m.end():]
    s = s.strip().rstrip(".!;:,").strip()
    return s or sentence.strip()


GENERIC_TITLES = re.compile(r"^(new tab|stack overflow|google search|youtube|wikipedia|search|home|untitled|loading.*|\W*)$", re.I)
SITE_SUFFIX = re.compile(r"\s+[-–—|·:]\s+[^-–—|·]{2,40}$")
MIN_TOPIC_SEC = 60
MIN_PHONE_LEARN_SEC = 300


def hid(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]


def skills_for(text: str | None = None, files: list[str] = (), app: str | None = None) -> list[str]:
    out: list[str] = []
    for f in files:
        ext = f.rsplit(".", 1)[-1].lower() if "." in f else ""
        if ext in EXT_SKILLS and EXT_SKILLS[ext] not in out:
            out.append(EXT_SKILLS[ext])
    low = (text or "").lower()
    for k, v in KEYWORD_SKILLS.items():
        if re.search(rf"(?<![\w-]){re.escape(k)}(?![\w-])", low) and v not in out:
            out.append(v)
    if app and app.lower() in APP_SKILLS and APP_SKILLS[app.lower()] not in out:
        out.append(APP_SKILLS[app.lower()])
    return out


def _local(cfg: Config, t) -> str:
    return cfg.clock.tz.to_local(t).strftime("%H:%M")


def topic_of(title: str) -> str:
    """'Partition pruning - Stack Overflow' -> 'Partition pruning'."""
    t = clean_title(title).rstrip("…").strip()
    for _ in range(2):
        m = SITE_SUFFIX.search(t)
        if m and len(t[: m.start()].strip()) >= 4:
            t = t[: m.start()].strip()
    return t[:70]


# ------------------------------------------------------------ work items ---


def build_work_items(con, cfg: Config, d: date) -> int:
    rows = con.execute(
        f"SELECT start_utc, end_utc, app_key, title_scrubbed, duration_sec FROM silver_activity_timeline "
        f"WHERE story_date = ? AND {PC_SQL} AND state = 'active' ORDER BY start_utc", [d]
    ).fetchall()
    seen_files = {r[0] for r in con.execute(
        "SELECT DISTINCT lower(ref_key) FROM silver_cast_appearances WHERE kind = 'file' AND story_date < ?", [d]).fetchall()}
    # on the very first day everything would be "new": a file is new only once there is history
    had_history = con.execute("SELECT count(*) FROM silver_cast_appearances WHERE story_date < ?", [d]).fetchone()[0] > 0
    projects: dict[str, dict] = {}
    files: dict[str, dict] = {}
    signals: list[dict] = []
    last_project = None
    for s, e, app, title, dur in rows:
        proj = project_in(title)
        fs = files_in(title)
        app_l = (app or "").lower()
        if proj:
            p = projects.setdefault(proj, {"active_sec": 0, "segments": 0, "first": s, "last": e, "apps": {}, "files": [], "signals": []})
            p["active_sec"] += dur
            p["segments"] += 1
            p["last"] = max(p["last"], e)
            p["apps"][app] = p["apps"].get(app, 0) + dur
            last_project = proj
        if app_l in TERMINALS or app_l in BROWSER_APPS:
            for kind, rx in SIGNALS:
                if title and rx.search(title):
                    signals.append({"type": kind, "time": _local(cfg, s), "project": last_project})
                    if last_project:
                        projects[last_project]["signals"].append({"type": kind, "time": _local(cfg, s)})
                    break
        if app_l in BROWSER_APPS or app_l in COMMS:
            continue
        for f in fs:
            if f.startswith(".") or f.lower().endswith(".log"):
                continue
            x = files.setdefault(f, {"active_sec": 0, "segments": 0, "first": s, "last": e, "project": proj, "app": app})
            x["active_sec"] += dur
            x["segments"] += 1
            x["last"] = max(x["last"], e)
            if proj and proj in projects and f not in projects[proj]["files"]:
                projects[proj]["files"].append(f)
    out = []
    for name, p in projects.items():
        app = max(p["apps"], key=p["apps"].get)
        out.append((d, "project:" + hid(name.lower()), "project", name, name, app, p["active_sec"], p["segments"], _local(cfg, p["first"]),
                    _local(cfg, p["last"]), None, json.dumps(skills_for(name, p["files"], app)), json.dumps({"files": p["files"][:8], "signals": p["signals"]})))
    for name, x in files.items():
        out.append((d, "file:" + hid(name.lower()), "file", name, x["project"], x["app"], x["active_sec"], x["segments"], _local(cfg, x["first"]),
                    _local(cfg, x["last"]), had_history and name.lower() not in seen_files, json.dumps(skills_for(name, [name], x["app"])), json.dumps({})))
    for i, sg in enumerate(signals):
        out.append((d, f"signal:{hid(sg['type'], sg['time'], i)}", "signal", sg["type"], sg["project"], None, 0, 1, sg["time"], sg["time"], None,
                    json.dumps([]), json.dumps(sg)))
    con.execute("BEGIN")
    con.execute("DELETE FROM silver_work_items WHERE story_date = ?", [d])
    if out:
        con.executemany("INSERT INTO silver_work_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", out)
    con.execute("COMMIT")
    return len(out)


def load_work_items(con, d: date) -> list[dict]:
    rows = con.execute(
        "SELECT item_id, kind, name, project, app, active_sec, segments, first_local, last_local, is_new, skills, signals "
        "FROM silver_work_items WHERE story_date = ? ORDER BY active_sec DESC, item_id", [d]).fetchall()
    return [{"item_id": r[0], "kind": r[1], "name": r[2], "project": r[3], "app": r[4], "active_sec": r[5], "segments": r[6], "first": r[7],
             "last": r[8], "is_new": r[9], "skills": json.loads(r[10] or "[]"), "signals": json.loads(r[11] or "{}")} for r in rows]


# -------------------------------------------------------- learning topics ---


def is_learning(domain: str | None, title: str, extra: list[str]) -> bool:
    if not domain or domain.startswith("["):
        return False
    if domain_matches(LEARNING_DOMAINS + extra, domain):
        return True
    return domain_matches(VIDEO_DOMAINS, domain) and bool(R_TUTORIAL.search(title or ""))


def build_learning_topics(con, cfg: Config, d: date, learning_domains: list[str] | None = None) -> int:
    from ..scrub import Scrubber  # noqa: PLC0415

    scrub = Scrubber(cfg.internal_hostnames)
    extra = list(learning_domains or [])
    rows = con.execute(
        f"SELECT t.start_utc, t.app_key, t.title_scrubbed, t.duration_sec, a.domain FROM silver_activity_timeline t "
        f"LEFT JOIN silver_tab_attribution a ON a.segment_id = t.segment_id AND a.story_date = t.story_date "
        f"WHERE t.story_date = ? AND t.{PC_SQL} AND t.state IN ('active', 'passive') ORDER BY t.start_utc", [d]
    ).fetchall()
    topics: dict[str, dict] = {}
    for s, app, title, dur, domain in rows:
        if (app or "").lower() not in BROWSER_APPS:
            continue
        host = scrub.scrub_host(domain) if domain else None
        if not is_learning(host, title or "", extra):
            continue
        topic = topic_of(title or "")
        if not topic or GENERIC_TITLES.match(topic) or topic.lower() == (host or "").lower() or "[" in topic:
            continue
        k = "web:" + hid(topic.lower())
        x = topics.setdefault(k, {"topic": topic, "kind": "web", "source": host, "active_sec": 0, "visits": 0, "first": s})
        x["active_sec"] += dur
        x["visits"] += 1
    out = [(d, k, x["topic"], x["kind"], x["source"], x["active_sec"], x["visits"], _local(cfg, x["first"]), json.dumps(skills_for(x["topic"] + " " + (x["source"] or ""))))
           for k, x in topics.items() if x["active_sec"] >= MIN_TOPIC_SEC]
    # a file type used for the first time
    seen_ext = {f.rsplit(".", 1)[-1] for (f,) in con.execute(
        "SELECT DISTINCT lower(ref_key) FROM silver_cast_appearances WHERE kind = 'file' AND story_date < ?", [d]).fetchall() if "." in f}
    had_history = con.execute("SELECT count(*) FROM silver_cast_appearances WHERE story_date < ?", [d]).fetchone()[0] > 0
    if had_history:
        for name, sec, first, skills in con.execute(
            "SELECT name, active_sec, first_local, skills FROM silver_work_items WHERE story_date = ? AND kind = 'file' ORDER BY first_local", [d]).fetchall():
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            if ext and ext in EXT_SKILLS and ext not in seen_ext and sec >= MIN_TOPIC_SEC * 5:
                seen_ext.add(ext)
                out.append((d, "ext:" + ext, f".{ext} ({EXT_SKILLS[ext]})", "file_type", name, 0, 1, first, skills))  # doing, not learning time
    # what the person said they learned (scrubbed notes)
    from ..notes import sentences  # noqa: PLC0415

    for rec, text in con.execute("SELECT recorded_utc, transcript_scrubbed FROM silver_voice_insights WHERE story_date = ? ORDER BY recorded_utc", [d]).fetchall():
        for snt in sentences(text or ""):
            if R_LEARNED.search(snt) and 12 <= len(snt) <= 400:
                topic = til_statement(snt)[:160]
                out.append((d, "note:" + hid(topic.lower()), topic, "note", "note", 0, 1, _local(cfg, rec), json.dumps(skills_for(topic))))
    # learning apps on the phone
    for app, sec, first in con.execute(
        f"SELECT app_key, sum(duration_sec), min(start_utc) FROM silver_activity_timeline WHERE story_date = ? AND {PHONE_SQL} AND state = 'active' GROUP BY 1", [d]
    ).fetchall():
        label = PHONE_LEARNING.get((app or "").lower())
        if label and sec >= MIN_PHONE_LEARN_SEC:
            out.append((d, "phone:" + (app or "").lower(), label, "phone", label + " (phone)", int(sec), 1, _local(cfg, first), json.dumps([])))
    con.execute("BEGIN")
    con.execute("DELETE FROM silver_learning_topics WHERE story_date = ?", [d])
    if out:
        con.executemany("INSERT INTO silver_learning_topics VALUES (?,?,?,?,?,?,?,?,?)", out)
    con.execute("COMMIT")
    return len(out)


def load_topics(con, d: date) -> list[dict]:
    rows = con.execute(
        "SELECT topic_id, topic, kind, source, active_sec, visits, first_local, skills FROM silver_learning_topics WHERE story_date = ? "
        "ORDER BY CASE kind WHEN 'note' THEN 0 ELSE 1 END, active_sec DESC, topic_id", [d]).fetchall()
    return [{"topic_id": r[0], "topic": r[1], "kind": r[2], "source": r[3], "active_sec": r[4], "visits": r[5], "first": r[6],
             "skills": json.loads(r[7] or "[]")} for r in rows]


def learning_vs_doing(con, cfg: Config, d: date, extra: list[str] | None = None) -> dict:
    """Seconds learning (topics on screen + phone learning apps) vs doing (making
    things: active time outside browsers, chat, mail and media)."""
    learn = con.execute("SELECT coalesce(sum(active_sec), 0) FROM silver_learning_topics WHERE story_date = ? AND kind IN ('web', 'phone')", [d]).fetchone()[0]
    doing = 0
    for app, sec in con.execute(
        f"SELECT app_key, sum(duration_sec) FROM silver_activity_timeline WHERE story_date = ? AND {PC_SQL} AND state = 'active' GROUP BY 1", [d]
    ).fetchall():
        a = (app or "").lower()
        if a and a not in BROWSER_APPS and a not in COMMS:
            doing += int(sec)
    tot = learn + doing
    return {"learning_sec": int(learn), "doing_sec": int(doing), "learning_pct": int(round(100 * learn / tot)) if tot else 0}


# ---------------------------------------------------------------- history ---


def ensure_days(con, cfg: Config, d: date, days: int = 30, learning_domains: list[str] | None = None) -> None:
    """Build D and fill earlier days built before M7 (cheap, from silver)."""
    built = {r[0] for r in con.execute(
        "SELECT DISTINCT story_date FROM silver_work_items WHERE story_date BETWEEN ? AND ? UNION "
        "SELECT DISTINCT story_date FROM silver_learning_topics WHERE story_date BETWEEN ? AND ?",
        [d - timedelta(days=days), d, d - timedelta(days=days), d]).fetchall()}
    have = [r[0] for r in con.execute(
        "SELECT DISTINCT story_date FROM silver_activity_timeline WHERE story_date BETWEEN ? AND ? ORDER BY 1", [d - timedelta(days=days), d]).fetchall()]
    for x in sorted(set(have) - built - {d}) + [d]:
        build_work_items(con, cfg, x)
        build_learning_topics(con, cfg, x, learning_domains)


def rebuild_dim_skill(con) -> int:
    rows: dict[str, dict] = {}

    def add(skill, d, learn, do):
        x = rows.setdefault(skill, {"learn": 0, "do": 0, "days": set()})
        x["learn"] += learn
        x["do"] += do
        x["days"].add(d)

    for d, kind, sec, skills, project in con.execute("SELECT story_date, kind, active_sec, skills, project FROM silver_work_items").fetchall():
        if kind == "project" or (kind == "file" and not project):
            for s in json.loads(skills or "[]"):
                add(s, d, 0, int(sec or 0))
    for d, sec, skills in con.execute("SELECT story_date, active_sec, skills FROM silver_learning_topics").fetchall():
        for s in json.loads(skills or "[]"):
            add(s, d, int(sec or 0), 0)
    con.execute("BEGIN")
    con.execute("DELETE FROM dim_skill")
    if rows:
        con.executemany("INSERT INTO dim_skill VALUES (?,?,?,?,?,?)",
                        [(k, v["learn"], v["do"], len(v["days"]), min(v["days"]), max(v["days"])) for k, v in rows.items()])
    con.execute("COMMIT")
    return len(rows)


def skill_map(con, d: date) -> list[dict]:
    """Skills up to D: learning and doing minutes, days seen (for the Learner page)."""
    rows: dict[str, dict] = {}
    for dd, kind, sec, skills, project in con.execute(
            "SELECT story_date, kind, active_sec, skills, project FROM silver_work_items WHERE story_date <= ?", [d]).fetchall():
        if kind == "project" or (kind == "file" and not project):
            for s in json.loads(skills or "[]"):
                x = rows.setdefault(s, {"skill": s, "learning_min": 0, "doing_min": 0, "days": set()})
                x["doing_min"] += round((sec or 0) / 60)
                x["days"].add(dd)
    for dd, sec, skills in con.execute("SELECT story_date, active_sec, skills FROM silver_learning_topics WHERE story_date <= ?", [d]).fetchall():
        for s in json.loads(skills or "[]"):
            x = rows.setdefault(s, {"skill": s, "learning_min": 0, "doing_min": 0, "days": set()})
            x["learning_min"] += round((sec or 0) / 60)
            x["days"].add(dd)
    out = [{"skill": k, "learning_min": v["learning_min"], "doing_min": v["doing_min"], "days": len(v["days"]),
            "today": d in v["days"]} for k, v in rows.items()]
    return sorted(out, key=lambda x: (-(x["learning_min"] + x["doing_min"]), x["skill"]))[:16]


def phone_work_sec(con, d: date) -> int:
    work = {"com.github.android", "com.slack", "com.google.android.gm", "com.microsoft.office.outlook", "com.microsoft.teams",
            "com.atlassian.android.jira.core", "notion.id"}
    rows = con.execute(f"SELECT app_key, sum(duration_sec) FROM silver_activity_timeline WHERE story_date = ? AND {PHONE_SQL} GROUP BY 1", [d]).fetchall()
    return int(sum(sec for app, sec in rows if (app or "").lower() in work))


__all__ = ["app_name", "android"]
