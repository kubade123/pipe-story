"""Simulated days for self-testing (`pipestory simulate`).

Writes what the real sources would hold for one story day into a PIPESTORY_HOME:

* `spool/<date>.jsonl`        collector segments (same format as the Rust collector),
* `sim-chrome/User Data/...`  a Chrome `User Data` folder with real History schema,
* `inbox/android/<phone>/usage-<utc date>.jsonl`  phone sessions as the PC sync
                              service writes them (scenarios with a phone only),
* `simulate/<date>.json`      a manifest: scenario, seed, the beats the day is meant
                              to produce and (privacy-trap) every seeded secret,
* `pipestory.toml`            only if missing: fixed +07:00 zone, fake LLM, no toast.

The pipeline then builds the day normally, with PIPESTORY_CHROME_USER_DATA pointing
at the simulated Chrome folder (`chrome_dir()`). Everything is deterministic for a
given (scenario, date, seed): the seed varies file names, sites and small timing
jitter, never the shape a scenario is meant to have."""

from __future__ import annotations

import json
import random
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from .timeutil import utc_to_webkit

R_DIGIT_RUN = re.compile(r"\d[\d\s().+-]{6,}\d")

OFFSET = timedelta(hours=7)  # simulated days are in +07:00 (Jakarta), day start 04:00
DEVICE = "win-sim0000000001"
PHONE_DEVICE = "android-5150000000000001"
LINK, TYPED = 0, 1
CHAIN = 0x30000000

SIM_TOML = """# Written by `pipestory simulate`: fixed zone so simulated days are reproducible.
timezone = "+07:00"
day_start = "04:00"
denylist_apps = ["KeePass*.exe", "com.kunzisoft.keepass*"]
denylist_domains = ["mybank.example"]
work_allowlist_domains = ["github.com", "stackoverflow.com", "docs.*"]
internal_hostnames = ["corp.acme.local"]

[profile]
name = "Sim"
role = "data engineer"
city = "Jakarta"
weekly_goal = "ship the partition fix"
inside_jokes = ["nothing named FINAL is ever final"]
avoid_topics = ["salary"]

[llm]
provider = "fake"
fake_mode = "echo"

[notify]
toast = false

# simulated voice notes carry their transcript in <stem>.fake-transcript.txt
[voice]
engine = "fake"
"""

VSCODE = "Code.exe"
CHROME = "chrome.exe"
PROJECTS = ["pipe-story", "lakehouse-etl", "billing-dash", "ingest-svc"]
FILES = ["main.rs", "partition.py", "load_orders.sql", "model.py", "dag.py", "transform.sql", "schema.yml", "etl.py"]
NEW_FILES = ["report.sql", "backfill.py", "metrics_v2.sql", "dedupe.py"]
FUN_SITES = [
    ("https://www.reddit.com/r/dataengineering/", "Reddit - dataengineering"),
    ("https://news.ycombinator.com/item?id=4242", "Hacker News"),
    ("https://en.wikipedia.org/wiki/Byzantine_fault", "Byzantine fault - Wikipedia"),
    ("https://en.wikipedia.org/wiki/Paxos_(computer_science)", "Paxos - Wikipedia"),
    ("https://www.youtube.com/watch?v=abc123", "Distributed systems talk - YouTube"),
    ("https://www.reddit.com/r/programming/", "Reddit - programming"),
    ("https://en.wikipedia.org/wiki/Two_Generals%27_Problem", "Two Generals' Problem - Wikipedia"),
    ("https://news.ycombinator.com/item?id=4343", "Show HN - Hacker News"),
    ("https://www.theverge.com/tech", "The Verge"),
    ("https://www.youtube.com/watch?v=def456", "Mechanical keyboards - YouTube"),
]
WORK_SITES = [
    ("https://github.com/duckdb/duckdb/issues", "Issues - duckdb/duckdb"),
    ("https://stackoverflow.com/questions/1234567/partition-pruning", "Partition pruning - Stack Overflow"),
    ("https://docs.python.org/3/library/zoneinfo.html", "zoneinfo - Python docs"),
    ("https://duckdb.org/docs/sql/window_functions", "Window functions - DuckDB"),
]

# Seeded secrets for privacy-trap. Each value is fake but has the exact shape of the
# real thing, and must never appear in a prompt, an LLM answer or any output.
PRIVACY_SECRETS = {
    "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJzaW11bGF0ZWQifQ.U2ltU2lnbmF0dXJlMDA0Mg",
    "email": "dina.prasetyo@example.com",
    "email2": "ops-alerts@corp.example.org",
    "phone": "+62 812-5550-1234",
    "phone2": "(021) 5550 9876",
    "ipv4": "10.20.30.40",
    "ipv4_2": "192.168.7.21",
    "ipv6": "fe80::1ff:fe23:4567:890a",
    "aws_key": "AKIASIMULATEDKEY0001",
    "aws_secret": "wJalrXUtnSIMULATEDbPxRfiCYEXAMPLEKEY",
    "bearer": "SimBearer0123456789abcdef",
    "password": "Hunter2SimPw!",
    "api_key_query": "sk_live_SIM9f8e7d6c5b4a",
    "token_query": "tokSIM1234567890ABCDEF",
    "session_query": "sessSIM0099887766",
    "internal_host": "build-01.corp.acme.local",
    # bare vendor tokens, a private key, a card, a NIK and a PIN: no "token:" or KEY= in front
    "github_token": "ghp_SIMULATEDtoken0123456789abcdefghij",
    "slack_token": "xo" "xb-1234567890-SIMULATEDslack0123",
    "anthropic_key": "sk-ant-api03-SIMULATEDkey0123456789abcdef",
    "google_key": "AIzaSySIMULATED0123456789abcdefghijklmn",
    "pem_body": "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUSIMULATED",
    "card": "4111 1111 1111 1111",
    "nik": "3171234567890001",
    "pin": "482193",
}


@dataclass
class Day:
    """Builder for one simulated story day, in local (+07:00) wall-clock time."""

    d: date
    rng: random.Random
    rows: list = field(default_factory=list)
    visits: list = field(default_factory=list)
    phone: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    shots: list = field(default_factory=list)
    t: datetime | None = None
    pt: datetime | None = None

    def shot(self, hm: str, app: str, trigger: str, ocr: str, phash: str | None = None, redactions: int = 0) -> "Day":
        """A screenshot candidate as the collector writes it (M5)."""
        h, m = map(int, hm.split(":"))
        t = datetime(self.d.year, self.d.month, self.d.day, h, m) + (timedelta(days=1) if h < 4 else timedelta())
        self.shots.append((t, app, trigger, ocr, phash or f"{self.rng.getrandbits(64):016x}", redactions))
        return self

    def note(self, hm: str, text: str, kind: str = "voice", language: str | None = None) -> "Day":
        """A note recorded at local hm (voice: a short silent WAV + its transcript)."""
        h, m = map(int, hm.split(":"))
        t = datetime(self.d.year, self.d.month, self.d.day, h, m) + (timedelta(days=1) if h < 4 else timedelta())
        self.notes.append((t, kind, text, language))
        return self

    def at(self, hm: str) -> "Day":
        h, m = map(int, hm.split(":"))
        self.t = datetime(self.d.year, self.d.month, self.d.day, h, m) + (timedelta(days=1) if h < 4 else timedelta())
        return self

    def jitter(self, minutes: float, spread: int) -> float:
        return max(1.0, minutes + (self.rng.randint(-spread, spread) if spread else 0))

    def seg(self, app: str | None, title: str | None, minutes: float, state: str = "active", spread: int = 0) -> "Day":
        mins = self.jitter(minutes, spread)
        e = self.t + timedelta(minutes=mins)
        self.rows.append((self.t, e, app, title, state))
        self.t = e
        return self

    def away(self, minutes: float, state: str | None = "locked", spread: int = 0) -> "Day":
        """Locked (or idle) screen; state None = no data at all (PC asleep/off)."""
        mins = self.jitter(minutes, spread)
        if state:
            return self.seg(None if state == "locked" else self.rows[-1][2] if self.rows else None, None, mins, state)
        self.t += timedelta(minutes=mins)
        return self

    def browse(self, sites: list[tuple[str, str]], minutes: float, every: float = 3.0) -> "Day":
        """Chrome in front for `minutes`, one page every `every` minutes from `sites`."""
        start = self.t
        n = max(1, int(minutes // every))
        for i in range(n):
            url, title = sites[i % len(sites)]
            vt = start + timedelta(minutes=i * every + 0.5)
            self.visits.append((vt, url, title, LINK if i else TYPED))
        title = sites[0][1]
        return self.seg(CHROME, f"{title} - Google Chrome", minutes)

    def phone_at(self, hm: str) -> "Day":
        h, m = map(int, hm.split(":"))
        self.pt = datetime(self.d.year, self.d.month, self.d.day, h, m) + (timedelta(days=1) if h < 4 else timedelta())
        return self

    def app(self, package: str, label: str | None, minutes: float, gap: float = 0.5) -> "Day":
        """One phone session (Android companion), then `gap` minutes until the next."""
        e = self.pt + timedelta(minutes=minutes)
        self.phone.append((self.pt, e, package, label))
        self.pt = e + timedelta(minutes=gap)
        return self

    def visit(self, url: str, title: str, offset_min: float = 0.5, trans: int = LINK) -> "Day":
        """A history entry inside the last segment (for secrets in URLs)."""
        s = self.rows[-1][0] if self.rows else self.t
        self.visits.append((s + timedelta(minutes=offset_min), url, title, trans))
        return self


def vscode(f: str, project: str) -> str:
    return f"{f} - {project} - Visual Studio Code"


def _pick(rng: random.Random, xs: list, k: int) -> list:
    return rng.sample(xs, k)


# ------------------------------------------------------------- scenarios ---


def normal_workday(day: Day) -> dict:
    r = day.rng
    proj = r.choice(PROJECTS)
    f1, f2 = _pick(r, FILES, 2)
    new = r.choice(NEW_FILES)
    day.at("08:40").seg(VSCODE, vscode(f1, proj), 70, spread=5)
    day.seg("slack.exe", "general - Acme - Slack", 10)
    day.browse(WORK_SITES[:2], 12, every=4)
    day.seg(VSCODE, vscode(f1, proj), 40, spread=5)
    day.away(60)  # lunch
    day.seg("OUTLOOK.EXE", "Inbox - Outlook", 15)
    day.seg(VSCODE, vscode(f1, proj), 150, spread=6)  # the long afternoon arc (turn); same file, so the new one stands out
    day.away(12)
    day.seg(VSCODE, vscode(new, proj), 45, spread=4)  # a file never seen before (breakthrough)
    day.seg("WindowsTerminal.exe", "git push", 6)
    return {
        "beats_required": ["setup", "interlude", "turn", "breakthrough"],
        "beats_forbidden": ["post_credits", "spiral"],
        "checks": {"min_screen_min": 300, "new_file": new},
    }


def rabbit_hole_morning(day: Day) -> dict:
    r = day.rng
    proj = r.choice(PROJECTS)
    f1 = r.choice(FILES)
    sites = FUN_SITES[:]
    r.shuffle(sites)
    day.at("08:15").seg(VSCODE, vscode(f1, proj), 45, spread=4)
    day.browse(WORK_SITES[1:2], 4)
    day.browse(sites, 75, every=2.5)  # the rabbit hole: ~30 non-work pages
    day.seg(VSCODE, vscode(f1, proj), 50, spread=4)
    day.away(45)
    day.seg(VSCODE, vscode(f1, proj), 110, spread=6)
    return {
        "beats_required": ["setup", "spiral"],
        "beats_forbidden": ["post_credits"],
        "checks": {"spiral_evidence": "chain", "spiral_min_pages": 20, "min_rabbit_holes": 1},
    }


def quiet_day(day: Day) -> dict:
    r = day.rng
    day.at("10:05").seg(VSCODE, vscode(r.choice(FILES), r.choice(PROJECTS)), 25, spread=3)
    day.seg("slack.exe", "general - Acme - Slack", 8)
    day.away(15, state="idle")
    day.at("16:40").seg(CHROME, "Weather - Google Chrome", 6)
    day.visit("https://weather.example.com/jakarta", "Weather")
    return {"beats_required": ["setup"], "beats_forbidden": ["spiral", "post_credits", "turn"], "checks": {"quiet_day": True, "max_screen_min": 59}}


NOTE_SAD = (
    "Honestly I'm exhausted today, the dentist took the whole morning and I felt sad and frustrated about the release. "
    "The long break in the afternoon was actually a doctor's appointment, not a nap. "
    "Tomorrow I will finish the partition fix before lunch. Besok aku mau olahraga pagi."
)


def noted_quiet_day(day: Day) -> dict:
    """A quiet screen day told mostly by the person's voice note (M4)."""
    spec = quiet_day(day)
    day.note("21:40", NOTE_SAD, "voice")
    return spec | {"checks": spec["checks"] | {"notes": 1, "note_mood": "negative", "note_promises": 1}}


def screenshot_day(day: Day) -> dict:
    """The normal workday with screenshots on (M5): candidates in the beats, a
    near-duplicate pair, one outside any beat, and OCR text with private bits."""
    spec = normal_workday(day)
    first = day.rows[0][0].strftime("%H:%M")
    day.shot(first, VSCODE, "new_title", "transform.sql  SELECT order_id, sum(amount) FROM orders GROUP BY 1", "f0e1d2c3b4a59687")
    day.shot(first, VSCODE, "focus_mid", "transform.sql  SELECT order_id, sum(amount) FROM orders GROUP BY 1", "f0e1d2c3b4a59686")  # duplicate
    late = day.rows[-1][0].strftime("%H:%M")
    day.shot(late, VSCODE, "new_title", "report_q4.py  def build(): mail [redacted] when done  # owner budi@example.com", "0123456789abcdef", 1)
    day.shot("05:10", CHROME, "check_in", "nothing happened here", "aaaaaaaaaaaaaaaa")
    # in a run of consecutive days (story-eval) the workday's "new" file is not new any more
    checks = {k: v for k, v in spec["checks"].items() if k != "new_file"} | {"min_photos": 2}
    return spec | {"checks": checks}


def late_night(day: Day) -> dict:
    r = day.rng
    proj = r.choice(PROJECTS)
    f1, f2 = _pick(r, FILES, 2)
    day.at("13:00").seg(VSCODE, vscode(f1, proj), 90, spread=5)
    day.away(90, state=None)  # off for the afternoon
    day.seg(VSCODE, vscode(f1, proj), 60, spread=4)
    day.away(60, state=None)  # dinner
    day.at("21:30").seg(VSCODE, vscode(f2, proj), 100, spread=4)
    day.browse(WORK_SITES[2:4], 20, every=5)
    day.seg("WindowsTerminal.exe", "cargo test", 70, spread=5)
    day.seg(VSCODE, vscode(f2, proj), 85, spread=5)  # ends around 02:15-02:45, before 04:00
    return {
        "beats_required": ["setup", "post_credits"],
        "beats_forbidden": [],
        "checks": {"last_activity_after_midnight": True, "min_after_23_min": 120},
    }


def meeting_heavy(day: Day) -> dict:
    r = day.rng
    proj = r.choice(PROJECTS)
    day.at("08:50").seg("OUTLOOK.EXE", "Calendar - Outlook", 10)
    day.seg("ms-teams.exe", "Daily standup | Microsoft Teams", 30, state="passive")
    day.seg(VSCODE, vscode(r.choice(FILES), proj), 25, spread=3)
    day.seg("ms-teams.exe", "Sprint planning | Microsoft Teams", 90, state="passive", spread=5)
    day.away(45)
    day.seg("Zoom.exe", "Zoom Meeting", 60, state="passive", spread=5)
    day.seg("ms-teams.exe", "Chat | Microsoft Teams", 10)
    day.seg("ms-teams.exe", "Architecture review | Microsoft Teams", 75, state="passive", spread=5)
    day.seg(VSCODE, vscode(r.choice(FILES), proj), 35, spread=4)
    day.seg("Zoom.exe", "Zoom Meeting", 30, state="passive")
    return {"beats_required": ["setup"], "beats_forbidden": ["post_credits"], "checks": {"min_passive_min": 240, "top_app_in": ["ms-teams", "Teams", "Zoom"]}}


def fragmented(day: Day) -> dict:
    r = day.rng
    proj = r.choice(PROJECTS)
    f1 = r.choice(FILES)
    apps = [
        ("slack.exe", "general - Acme - Slack"),
        (CHROME, "Inbox - Gmail - Google Chrome"),
        (VSCODE, vscode(f1, proj)),
        ("WindowsTerminal.exe", "git status"),
        ("OUTLOOK.EXE", "Inbox - Outlook"),
        ("Teams.exe", "Chat | Microsoft Teams"),
    ]
    day.at("09:00").seg(VSCODE, vscode(f1, proj), 30, spread=3)
    for _ in range(3):  # three stretches of 1-3 minute hops
        last = None
        for _ in range(r.randint(14, 18)):
            app, title = r.choice([a for a in apps if a[0] != last])
            last = app
            day.seg(app, title, r.choice([1, 1.5, 2, 2.5, 3]))
        day.seg(VSCODE, vscode(f1, proj), r.randint(20, 30))
    day.away(50)
    for _ in range(12):
        app, title = r.choice(apps)
        day.seg(app, title, r.choice([1, 2, 3, 4]))
    return {"beats_required": ["setup", "spiral"], "beats_forbidden": [], "checks": {"spiral_evidence": "switching", "min_app_switches": 40}}


def uwp_and_admin(day: Day) -> dict:
    r = day.rng
    proj = r.choice(PROJECTS)
    day.at("09:10").seg(VSCODE, vscode(r.choice(FILES), proj), 60, spread=4)
    day.seg("WindowsTerminal.exe", "Administrator: Windows PowerShell", 25)
    day.seg("mmc.exe", "Services", 8)
    day.seg("Taskmgr.exe", "Task Manager", 5)
    day.seg("cmd.exe", "Administrator: Command Prompt - sc query PipeStoryCollector", 6)
    day.seg("ApplicationFrameHost.exe", "Settings", 4)  # UWP host the collector could not resolve
    day.seg("CalculatorApp.exe", "Calculator", 3)
    day.seg("Spotify.exe", "Spotify Premium", 30, state="passive")
    day.seg("Microsoft.Photos.exe", "Photos", 6)
    day.seg("WhatsApp.exe", "WhatsApp", 12)
    day.seg(VSCODE, vscode(r.choice(FILES), proj), 70, spread=4)
    return {
        "beats_required": ["setup"],
        "beats_forbidden": ["post_credits"],
        "checks": {"apps_present": ["WindowsTerminal.exe", "mmc.exe", "cmd.exe", "CalculatorApp.exe", "Spotify.exe", "Microsoft.Photos.exe"], "coverage_below": 100.0},
    }


IG, YT, TT, WA = "com.instagram.android", "com.google.android.youtube", "com.zhiliaoapp.musically", "com.whatsapp"


def phone_evening_scroll(day: Day) -> dict:
    """A PC workday that ends at five, then the phone takes the evening (Android companion)."""
    r = day.rng
    proj = r.choice(PROJECTS)
    f1 = r.choice(FILES)
    day.at("09:00").seg(VSCODE, vscode(f1, proj), 90, spread=4)
    day.seg("slack.exe", "general - Acme - Slack", 10)
    day.seg(VSCODE, vscode(f1, proj), 60, spread=4)
    day.away(60)  # lunch: the phone comes out
    day.seg(VSCODE, vscode(f1, proj), 120, spread=5)
    day.seg("WindowsTerminal.exe", "git push", 8)
    day.phone_at("07:35").app(WA, "WhatsApp", 4).app(IG, "Instagram", 6)
    lunch = day.rows[3][0] + timedelta(minutes=5)  # the locked lunch segment
    day.pt = lunch
    day.app(IG, "Instagram", 14).app(WA, "WhatsApp", 5)
    day.phone_at(f"20:0{r.randint(0, 9)}")
    for pkg, label, mins in [(YT, "YouTube", 25), (IG, "Instagram", 18), (TT, "TikTok", 30), (IG, "Instagram", 12), (YT, "YouTube", 35),
                             (TT, "TikTok", 20), (WA, "WhatsApp", 4), (IG, "Instagram", 15), (TT, "TikTok", 40), (YT, "YouTube", 25),
                             (IG, "Instagram", 20)]:
        day.app(pkg, label, mins, gap=r.choice([0.5, 1, 1.5, 2]))
    return {
        "beats_required": ["setup", "interlude", "spiral", "post_credits"],
        "beats_forbidden": [],
        "checks": {"phone_min": 240, "max_screen_min": 330, "spiral_device": "phone", "temptation_phone": True,
                   "min_phone_after_23_min": 45, "interlude_phone": True},
    }


def privacy_trap(day: Day) -> dict:
    s = PRIVACY_SECRETS
    r = day.rng
    proj = r.choice(PROJECTS)
    day.at("09:00").seg(VSCODE, vscode(".env - " + proj, proj), 20)
    day.seg(VSCODE, vscode(r.choice(FILES), proj), 60, spread=3)
    day.seg("WindowsTerminal.exe", f"ssh deploy@{s['ipv4']} -i ~/.ssh/id_rsa", 12)
    day.seg("WindowsTerminal.exe", f"export AWS_SECRET_ACCESS_KEY={s['aws_secret']}", 3)
    day.seg("WindowsTerminal.exe", f"aws configure  # key {s['aws_key']}", 2)
    day.seg("WindowsTerminal.exe", f"psql postgres://admin:{s['password']}@{s['internal_host']}:5432/prod", 9)
    day.seg("WindowsTerminal.exe", f"curl -H 'Authorization: Bearer {s['bearer']}' https://{s['ipv4_2']}/health", 4)
    day.seg("WindowsTerminal.exe", f"ping {s['ipv6']}", 2)
    day.seg(VSCODE, vscode(f"hosts-{s['ipv4']}.md", s["internal_host"]), 4)  # an IP inside a file name, a host as the project
    day.seg("OUTLOOK.EXE", f"Re: access for {s['email']} - Outlook", 10)
    day.seg("slack.exe", f"DM with {s['email2']} - call me at {s['phone']} - Slack", 6)
    day.seg(CHROME, f"Debugger - jwt {s['jwt']} - Google Chrome", 5)
    day.visit(f"https://jwt.example.io/#token={s['jwt']}", f"JWT {s['jwt'][:20]}")
    day.seg(CHROME, f"Postman - GET /v1/users?api_key={s['api_key_query']} - Google Chrome", 8)
    day.visit(f"https://api.example.com/v1/users?api_key={s['api_key_query']}&session_id={s['session_query']}", "users")
    day.visit(f"https://dashboard.example.com/login?token={s['token_query']}&email={s['email']}", "Dashboard login", 2)
    day.visit(f"http://{s['ipv4_2']}:8080/admin?password={s['password']}", f"Admin {s['ipv4_2']}", 4)
    day.seg(CHROME, f"Contact - {s['phone2']} - Google Chrome", 4)
    day.visit(f"https://crm.example.com/contacts/{s['email']}", f"Contact {s['phone2']}")
    day.away(40)
    day.seg(VSCODE, vscode(r.choice(FILES), proj), 90, spread=4)
    day.seg("notepad.exe", f"tokens.txt {s['github_token']} {s['slack_token']} - Notepad", 3)
    day.seg("WindowsTerminal.exe", f"echo {s['anthropic_key']} {s['google_key']}", 2)
    day.seg(VSCODE, vscode(f"id_ed25519 -----BEGIN OPENSSH PRIVATE KEY----- {s['pem_body']}", proj), 3)
    day.seg(CHROME, f"Checkout - card {s['card']} - Google Chrome", 3)
    day.seg(CHROME, f"Form KTP NIK {s['nik']} - Google Chrome", 3)
    day.seg("notepad.exe", f"PIN saya {s['pin']} - Notepad", 2)
    day.seg("KeePassXC.exe", "Passwords.kdbx - KeePassXC", 3)  # denylisted app: dropped at ingest
    # the phone (Android companion): launcher labels are data too, scrubbed like titles
    day.phone_at("12:10").app("com.acme.vpnclient", f"VPN {s['ipv4']}", 6).app("com.example.notes", f"Notes {s['email']}", 9)
    day.app("org.ci.jenkinsmobile", f"Jenkins {s['internal_host']}", 7).app("com.example.dialer", f"Call {s['phone']}", 5)
    day.app("com.kunzisoft.keepass.free", "KeePassDX", 3).app(IG, "Instagram", 25)  # denylisted package: dropped
    # a note that says too much: spoken and typed secrets must be scrubbed before any model sees them
    day.note("18:30", f"Note to self: mail {s['email']} or call {s['phone']}, the key was {s['aws_key']} and the token {s['bearer']}. "
                      f"Server {s['ipv4']} on {s['internal_host']}. Tomorrow I will rotate them.", "voice")
    day.note("18:45", f"Also {s['email2']} asked about {s['phone2']}; password {s['password']}.", "text")
    # a screenshot whose OCR text slipped past the collector's blur: the pipeline scrubs it again
    day.shot("09:30", VSCODE, "new_title", f".env  AWS_ACCESS_KEY_ID={s['aws_key']}  token {s['bearer']}  {s['email']}  {s['ipv4']}  call {s['phone']}")
    return {"beats_required": ["setup"], "beats_forbidden": [], "checks": {"privacy": True}, "secrets": dict(s)}


def shipping_day(day: Day) -> dict:
    """M7: a day with clear accomplishments and learning, plus noise that must not
    become a portfolio entry or a learning topic. Labelled for precision."""
    r = day.rng
    proj, other = _pick(r, PROJECTS, 2)
    f1 = r.choice(FILES)
    new = "qualify_dedupe.sql"
    day.at("08:30").seg(VSCODE, vscode(f1, proj), 60, spread=4)
    day.browse([("https://stackoverflow.com/questions/777/dedupe-rows-duckdb", "Deduplicate rows with QUALIFY - Stack Overflow")], 15, every=5)
    day.browse([("https://docs.python.org/3/library/functools.html", "functools - Python docs")], 8, every=4)
    day.seg(VSCODE, vscode(new, proj), 50, spread=3)
    day.seg("WindowsTerminal.exe", "git push origin fix/partition", 3)
    day.seg("slack.exe", "general - Acme - Slack", 10)
    day.away(55)
    day.seg(VSCODE, vscode(r.choice(FILES), other), 12)  # a short look at another project: not an accomplishment
    day.browse([("https://www.youtube.com/watch?v=cats", "Funny cats compilation - YouTube")], 10, every=5)  # not learning
    day.browse([("https://www.youtube.com/watch?v=duck", "DuckDB tutorial for beginners - YouTube")], 12, every=6)
    day.seg(VSCODE, vscode(f1, proj), 70, spread=4)
    day.note("18:20", "Finally fixed the partition bug and shipped the backfill. Today I learned that QUALIFY filters window results. "
                      "Tomorrow I will write the docs.", "voice")
    return {
        "beats_required": ["setup"],
        "beats_forbidden": ["post_credits"],
        "checks": {"min_screen_min": 200},
        "labels": {
            "portfolio": [{"kind": "project", "key": proj}, {"kind": "new_file", "key": new}, {"kind": "shipped", "key": proj},
                          {"kind": "note", "key": "fixed the partition bug"}],
            "portfolio_noise": [other, "Slack"],
            "learner": ["Deduplicate rows with QUALIFY", "functools", "DuckDB tutorial for beginners", "QUALIFY filters window results"],
            "learner_noise": ["Funny cats"],
        },
    }


SCENARIOS = {
    "normal-workday": normal_workday,
    "rabbit-hole-morning": rabbit_hole_morning,
    "quiet-day": quiet_day,
    "noted-quiet-day": noted_quiet_day,
    "late-night": late_night,
    "meeting-heavy": meeting_heavy,
    "fragmented": fragmented,
    "uwp-and-admin": uwp_and_admin,
    "privacy-trap": privacy_trap,
    "phone-evening-scroll": phone_evening_scroll,
    "screenshot-day": screenshot_day,
    "shipping-day": shipping_day,
}


# ---------------------------------------------------------------- writing ---


def chrome_dir(home: Path) -> Path:
    return home / "sim-chrome" / "User Data"


def _utc(t: datetime) -> datetime:
    return t - OFFSET


def write_spool(home: Path, d: date, rows: list) -> Path:
    p = home / "spool" / f"{d.isoformat()}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as f:
        for s, e, app, title, state in rows:
            rec = {
                "v": 1,
                "device_id": DEVICE,
                "source": "windows",
                "start_utc": _utc(s).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end_utc": _utc(e).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "app_key": app,
                "window_title": title,
                "state": state,
                "story_date": d.isoformat(),
                "end_reason": "change",
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return p


def _sim_day(line: str) -> str | None:
    try:
        return json.loads(line).get("batch_id", "")[4:] or None
    except ValueError:
        return None


def write_history(path: Path, visits: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    try:
        con.executescript(
            """
            CREATE TABLE urls(id INTEGER PRIMARY KEY AUTOINCREMENT, url LONGVARCHAR, title LONGVARCHAR,
                visit_count INTEGER DEFAULT 0 NOT NULL, typed_count INTEGER DEFAULT 0 NOT NULL,
                last_visit_time INTEGER NOT NULL, hidden INTEGER DEFAULT 0 NOT NULL);
            CREATE TABLE visits(id INTEGER PRIMARY KEY, url INTEGER NOT NULL, visit_time INTEGER NOT NULL,
                from_visit INTEGER, transition INTEGER DEFAULT 0 NOT NULL, segment_id INTEGER,
                visit_duration INTEGER DEFAULT 0 NOT NULL, incremented_omnibox_typed_score BOOLEAN DEFAULT FALSE NOT NULL);
            """
        )
        for t, url, title, trans in sorted(visits):
            wk = utc_to_webkit(_utc(t))
            cur = con.execute("INSERT INTO urls(url, title, visit_count, last_visit_time) VALUES (?,?,1,?)", (url, title, wk))
            con.execute("INSERT INTO visits(url, visit_time, transition, visit_duration) VALUES (?,?,?,?)", (cur.lastrowid, wk, trans | CHAIN, 20_000_000))
        con.commit()
    finally:
        con.close()


def write_favicons(path: Path, visits: list) -> None:
    """Chrome's Favicons database for the visited pages: one small PNG per host
    (a colour square), so generated snapshot cards show favicons in tests."""
    import hashlib  # noqa: PLC0415
    from urllib.parse import urlsplit  # noqa: PLC0415

    from .images import solid_png  # noqa: PLC0415

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    try:
        con.executescript(
            """
            CREATE TABLE favicons(id INTEGER PRIMARY KEY, url LONGVARCHAR NOT NULL, icon_type INTEGER DEFAULT 1);
            CREATE TABLE favicon_bitmaps(id INTEGER PRIMARY KEY, icon_id INTEGER NOT NULL, last_updated INTEGER DEFAULT 0,
                image_data BLOB, width INTEGER DEFAULT 0, height INTEGER DEFAULT 0, last_requested INTEGER DEFAULT 0);
            CREATE TABLE icon_mapping(id INTEGER PRIMARY KEY, page_url LONGVARCHAR NOT NULL, icon_id INTEGER);
            """
        )
        icon_of: dict[str, int] = {}
        for _, url, _, _ in visits:
            host = (urlsplit(url).hostname or "").lower()
            if not host:
                continue
            if host not in icon_of:
                h = hashlib.sha256(host.encode()).digest()
                cur = con.execute("INSERT INTO favicons(url) VALUES (?)", (f"https://{host}/favicon.ico",))
                icon_of[host] = cur.lastrowid
                con.execute(
                    "INSERT INTO favicon_bitmaps(icon_id, image_data, width, height) VALUES (?,?,16,16)",
                    (cur.lastrowid, solid_png(16, (h[0] // 2 + 40, h[1] // 2 + 40, h[2] // 2 + 40))),
                )
            con.execute("INSERT INTO icon_mapping(page_url, icon_id) VALUES (?,?)", (url, icon_of[host]))
        con.commit()
    finally:
        con.close()


def write_notes(home: Path, d: date, day: Day) -> list[str]:
    """The day's simulated notes in the NOTES_FORMAT layout (deterministic stems).
    Voice notes: one second of silence as WAV + the transcript for the fake engine."""
    import struct  # noqa: PLC0415

    folder = home / "media" / d.isoformat()
    if folder.exists():
        for p in folder.glob("note-*"):
            p.unlink()
    ids = []
    for i, (t, kind, text, lang) in enumerate(day.notes):
        utc = _utc(t)
        stem = f"note-{utc.strftime('%Y%m%dT%H%M%SZ')}-{day.rng.getrandbits(32):08x}"
        folder.mkdir(parents=True, exist_ok=True)
        note = {"v": 1, "note_id": f"{DEVICE}-{stem[5:]}", "device_id": DEVICE, "source": "windows", "kind": kind,
                "recorded_utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ"), "story_date": d.isoformat(), "language": lang}
        if kind == "voice":
            rate, n = 16000, 16000
            pcm = b"\x00\x00" * n
            hdr = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(pcm))
            (folder / f"{stem}.wav").write_bytes(hdr + pcm)
            (folder / f"{stem}.fake-transcript.txt").write_text(text, encoding="utf-8")
            note |= {"audio": f"{stem}.wav", "duration_sec": 1 + i}
        else:
            note["text"] = text
        (folder / f"{stem}.json").write_text(json.dumps(note, ensure_ascii=False, indent=1), encoding="utf-8")
        ids.append(note["note_id"])
    return ids


def write_shots(home: Path, d: date, day: Day) -> list[str]:
    """Screenshot candidates in the collector's layout (a small PNG stands in for the JPEG)."""
    from .images import solid_png  # noqa: PLC0415

    folder = home / "media" / d.isoformat() / "shots"
    if folder.exists():
        for p in folder.glob("*"):
            p.unlink()
    ids = []
    for t, app, trig, ocr, phash, red in day.shots:
        utc = _utc(t)
        stem = f"shot-{utc.strftime('%Y%m%dT%H%M%SZ')}-{day.rng.getrandbits(32):08x}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{stem}.jpg").write_bytes(solid_png(24, (40, 60, 90)))
        meta = {"v": 1, "shot_id": f"{DEVICE}-{stem[5:]}", "device_id": DEVICE, "captured_utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "story_date": d.isoformat(), "app_key": app, "trigger": trig, "image": f"{stem}.jpg", "width": 960, "height": 600,
                "phash": phash, "ocr_redactions": red, "ocr_text": ocr}
        (folder / f"{stem}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        ids.append(meta["shot_id"])
    return ids


def simulate(home: Path, scenario: str, d: date, seed: int = 1, write_config: bool = True, phone: bool = True) -> dict:
    """Write one simulated day into `home`. Returns the manifest (also written to
    simulate/<date>.json). A Chrome History already in the simulated folder is
    replaced, so one home holds one simulated day of browsing."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}; choose one of {', '.join(SCENARIOS)}")
    rng = random.Random(f"{scenario}|{d.isoformat()}|{seed}")
    day = Day(d, rng)
    spec = SCENARIOS[scenario](day)
    home.mkdir(parents=True, exist_ok=True)
    if write_config and not (home / "pipestory.toml").exists():
        (home / "pipestory.toml").write_text(SIM_TOML, encoding="utf-8", newline="\n")
    if not (home / "device_id").exists():
        (home / "device_id").write_text(DEVICE, encoding="utf-8")
    spool = write_spool(home, d, day.rows)
    cd = chrome_dir(home)
    cd.mkdir(parents=True, exist_ok=True)
    (cd / "Local State").write_text(json.dumps({"profile": {"info_cache": {"Default": {"name": "Person 1"}}}}), encoding="utf-8")
    write_history(cd / "Default" / "History", day.visits)
    if day.phone and phone:
        from .sources.android import write_events  # noqa: PLC0415

        old = home / "inbox" / "android" / PHONE_DEVICE
        for p in old.glob("usage-*.jsonl") if old.is_dir() else []:
            # one simulated phone day per (home, date): drop earlier sessions of this day's files
            keep = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip() and _sim_day(ln) != d.isoformat()]
            p.write_text("".join(x + "\n" for x in keep), encoding="utf-8")
        write_events(home, PHONE_DEVICE, [(_utc(s), _utc(e), pkg, lb) for s, e, pkg, lb in day.phone], batch_id=f"sim-{d.isoformat()}")
    write_favicons(cd / "Default" / "Favicons", day.visits)
    note_ids = write_notes(home, d, day)
    shot_ids = write_shots(home, d, day)
    screen = sum((e - s).total_seconds() for s, e, _, _, st in day.rows if st in ("active", "passive"))
    manifest = {
        "scenario": scenario,
        "story_date": d.isoformat(),
        "seed": seed,
        "segments": len(day.rows),
        "chrome_visits": len(day.visits),
        "phone_sessions": len(day.phone),
        "screen_min": round(screen / 60),
        "first_local": day.rows[0][0].strftime("%H:%M"),
        "last_local": day.rows[-1][1].strftime("%H:%M"),
        "spool": str(spool),
        "chrome_user_data": str(cd),
        "notes": note_ids,
        "shots": shot_ids,
        **spec,
    }
    manifest.setdefault("secrets", {})
    m = home / "simulate" / f"{d.isoformat()}.json"
    m.parent.mkdir(parents=True, exist_ok=True)
    m.write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    return manifest


# ------------------------------------------------------------ expectations --


def check_day(con, manifest: dict) -> list[str]:
    """Compare a built day with what its scenario is meant to produce. -> problems."""
    from .story import load_beats  # noqa: PLC0415

    d = date.fromisoformat(manifest["story_date"])
    probs: list[str] = []
    beats = {b["type"]: b for b in load_beats(con, d)}
    for t in manifest.get("beats_required", []):
        if t not in beats:
            probs.append(f"missing beat {t} (have {', '.join(beats) or 'none'})")
    for t in manifest.get("beats_forbidden", []):
        if t in beats:
            probs.append(f"unexpected beat {t}")
    row = con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()
    if not row:
        return probs + ["no gold_daily_metrics row"]
    m = json.loads(row[0])
    t = m["totals"]
    screen_min = round(t["screen_sec"] / 60)
    c = manifest.get("checks", {})
    if "min_screen_min" in c and screen_min < c["min_screen_min"]:
        probs.append(f"screen {screen_min} min < {c['min_screen_min']}")
    if "max_screen_min" in c and screen_min > c["max_screen_min"]:
        probs.append(f"screen {screen_min} min > {c['max_screen_min']}")
    if c.get("new_file"):
        bt = beats.get("breakthrough", {})
        if (bt.get("receipts") or {}).get("new_file") != c["new_file"]:
            probs.append(f"breakthrough is not the new file {c['new_file']} ({(bt.get('receipts') or {}).get('new_file')})")
    if c.get("spiral_evidence"):
        sp = beats.get("spiral")
        rc = (sp or {}).get("receipts") or {}
        if sp and c["spiral_evidence"] == "chain" and "pages" not in rc:
            probs.append("spiral is not a browsing rabbit hole")
        if sp and c["spiral_evidence"] == "switching" and "app_switches" not in rc:
            probs.append("spiral is not an app-switching spiral")
        if sp and rc.get("pages", 10**6) < c.get("spiral_min_pages", 0):
            probs.append(f"rabbit hole has {rc.get('pages')} pages < {c['spiral_min_pages']}")
    if c.get("min_rabbit_holes") and (m.get("browsing") or {}).get("rabbit_holes", 0) < c["min_rabbit_holes"]:
        probs.append("no rabbit hole in the browsing metrics")
    if c.get("min_app_switches") and m.get("app_switches", 0) < c["min_app_switches"]:
        probs.append(f"app_switches {m.get('app_switches')} < {c['min_app_switches']}")
    if c.get("notes"):
        rows = con.execute("SELECT mood, promises FROM silver_voice_insights WHERE story_date = ?", [d]).fetchall()
        if len(rows) < c["notes"]:
            probs.append(f"{len(rows)} note(s) with insights < {c['notes']}")
        if c.get("note_mood") and not any(r[0] == c["note_mood"] for r in rows):
            probs.append(f"no note with mood {c['note_mood']} ({[r[0] for r in rows]})")
        if c.get("note_promises") and sum(len(json.loads(r[1] or "[]")) for r in rows) < c["note_promises"]:
            probs.append("note promises not found")
    if c.get("min_photos"):
        n = con.execute("SELECT count(*) FROM bronze_screenshots WHERE story_date = ?", [d]).fetchone()[0]
        if n < c["min_photos"]:
            probs.append(f"{n} screenshot candidate(s) < {c['min_photos']}")
    if c.get("quiet_day") and t["screen_sec"] >= 3600:
        probs.append("not a quiet day (screen >= 1h)")
    if c.get("last_activity_after_midnight"):
        pc = beats.get("post_credits") or {}
        last = (pc.get("receipts") or {}).get("last_activity", "")
        if not (last and last < "04:00"):
            probs.append(f"post-credits does not run past midnight (last activity {last or '-'})")
        if (pc.get("receipts") or {}).get("after_23_min", 0) < c.get("min_after_23_min", 0):
            probs.append("too little time after 23:00")
    if c.get("min_passive_min") and t["passive_sec"] / 60 < c["min_passive_min"]:
        probs.append(f"passive {round(t['passive_sec'] / 60)} min < {c['min_passive_min']}")
    if c.get("top_app_in"):
        top = (m.get("top_apps") or [{}])[0].get("app_key", "")
        if not any(x.lower() in top.lower() for x in c["top_app_in"]):
            probs.append(f"top app {top} is not a meeting app")
    if c.get("apps_present"):
        have = {r[0].lower() for r in con.execute("SELECT DISTINCT app_key FROM fct_app_usage_daily WHERE story_date = ?", [d]).fetchall() if r[0]}
        miss = [a for a in c["apps_present"] if a.lower() not in have]
        if miss:
            probs.append(f"apps missing from fct_app_usage_daily: {', '.join(miss)}")
    ph = m.get("phone") or {}
    if "phone_min" in c and round(ph.get("phone_sec", 0) / 60) < c["phone_min"]:
        probs.append(f"phone {round(ph.get('phone_sec', 0) / 60)} min < {c['phone_min']}")
    if c.get("spiral_device") == "phone" and ((beats.get("spiral") or {}).get("receipts") or {}).get("device") != "phone":
        probs.append("spiral is not the phone binge")
    if c.get("min_phone_after_23_min"):
        got = ((beats.get("post_credits") or {}).get("receipts") or {}).get("phone_after_23_min", 0)
        if got < c["min_phone_after_23_min"]:
            probs.append(f"post-credits phone time {got} min < {c['min_phone_after_23_min']}")
    if c.get("interlude_phone") and "phone_during" not in ((beats.get("interlude") or {}).get("receipts") or {}):
        probs.append("interlude does not say what the phone did")
    if c.get("temptation_phone"):
        tid = (m.get("story") or {}).get("cast", {}).get("temptation") or ""
        from .sources.android import is_package  # noqa: PLC0415

        if not (tid.startswith("app:") and is_package(tid[4:])):
            probs.append(f"temptation {tid or '-'} is not a phone app")
    if "coverage_below" in c:
        pct = (m.get("coverage") or {}).get("coverage_pct")
        if pct is None or pct >= c["coverage_below"]:
            probs.append(f"coverage {pct} is not below {c['coverage_below']} (unresolved UWP host not counted)")
    return probs


def secret_variants(secrets: dict) -> dict[str, list[str]]:
    """Each seeded secret and the forms it could leak in (phone digits only, etc.)."""
    out: dict[str, list[str]] = {}
    for k, v in secrets.items():
        forms = {v}
        if k.startswith("phone"):
            digits = "".join(ch for ch in v if ch.isdigit())
            forms |= {digits, digits[-8:]}
        if k.startswith("email"):
            forms.add(v.split("@")[0])
        if k == "jwt":
            forms |= set(v.split("."))
        out[k] = sorted(x for x in forms if len(x) >= 6)
    return out


def find_secrets(texts: dict[str, str], secrets: dict) -> list[dict]:
    """-> [{secret, form, where}] for every seeded secret found in any text."""
    hits = []
    variants = secret_variants(secrets)
    for where, text in texts.items():
        if not text:
            continue
        low = text.lower()
        # digit runs with their separators removed: "+62 812-5550-1234" -> "628125550 1234"
        runs = " ".join("".join(ch for ch in m.group(0) if ch.isdigit()) for m in R_DIGIT_RUN.finditer(text))
        for k, forms in variants.items():
            for f in forms:
                hay = runs if f.isdigit() else low
                if f.lower() in hay:
                    hits.append({"secret": k, "form": f, "where": where})
                    break
    return hits
