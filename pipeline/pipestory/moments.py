"""Moments (PRD "Pilar 1: Moments"): the day's 2-3 best little scenes, each its own object.

A moment is a time range of one story day with a kind (best, funny, comeback,
late_night, gaming, learned, starred), a short title and a caption from the
storyteller, the media that show it (screenshots and cards of the episode, the
owner's own pictures, a voice-note snippet, the song that was playing), a score and
a state (auto, starred, discarded).

Picking is deterministic (DATA_MODEL rule 7: facts are computed, words are
generated): fixed rules over silver/gold tables that already exist score candidates
and keep up to MAX_PER_DAY of different kinds. The storyteller only writes `title`
and `caption` (one call a day, only when the facts changed); its words pass the same
fact checker as episodes, else the built-in template words are used.

Privacy: a moment is never made from a sensitive app or site (health, money, private
chat; built in), a denylisted one, or one the owner marked "never make moments from
this app" (`[moments] never_apps`). A funny moment is dropped if such an app or site
shows up at all in its time range. Nothing new is recorded.

Files (the app and the phone read files, never DuckDB):
  moments/<date>.json      the day's moments with their state (rebuilt by `build_day`;
                           states and owner-added moments survive a rebuild)
  moments/decisions.jsonl  every star / discard / add, append-only (to learn later
                           what the owner likes)
The day's episode documents carry a copy (`doc["moments"]`, auto + starred only) so
the phone gets them with the episode.

Read API for later pages (library, story reel, meme card): `list_moments`, `get`, `day`.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from . import i18n
from .config import Config, Paths
from .patterns import app_matches, domain_matches, title_matches
from .story import app_name, files_in, fmt_dur, minutes
from .timeutil import fmt_utc, parse_utc

KINDS = ("best", "funny", "comeback", "late_night", "gaming", "learned", "starred")
STATES = ("auto", "starred", "discarded")
MAX_PER_DAY = 3
MIN_SCORE = 40
MAX_MEDIA = 4
SCHEMA_VERSION = 1

# --- rules (docs/NARRATOR.md "Moments") ---------------------------------------
BEST_ARC_MIN = 45 * 60  # a long focus arc ...
BEST_SIGNAL_SLACK = timedelta(minutes=20)  # ... closed by a push/deploy/tests near its end
STORM_WINDOW = timedelta(minutes=5)
STORM_SWITCHES = 20  # >= 20 app switches inside 5 minutes
YT_RETURNS = 9  # YouTube opened 9x while on the same file
VILLAIN_DAYS = 5  # the same villain on 5 days of the last 7
SLEEP_LATE_HOUR = 1  # "tidur cepet" said, still active after 01:00 (before the day ends)
COMEBACK_AWAY = timedelta(minutes=45)
COMEBACK_FOCUS = 40 * 60
COMEBACK_GAP = timedelta(minutes=30)
LATE_MIN = 20  # minutes after 23:00
GAME_MIN = 20 * 60
LEARN_WEB_SEC = 10 * 60

R_LAUGH = re.compile(r"\b(anjir+|anjay|anjrit|wkwk\w*|haha\w*|hehe\w*|ngakak|gila+|lol|lmao|lmfao)\b", re.I)
R_SLEEP = re.compile(
    r"\b(tidur (cepet|cepat|awal)|bobo (cepet|cepat)|(gue|gua|gw|aku|saya) (mau )?tidur (cepet|cepat)|"
    r"sleep early|early night|go to bed early|in bed by (ten|eleven|10|11))\b", re.I)
SCENE = timedelta(minutes=30)  # a moment is a scene, not an afternoon
RABBIT_PAGES = 12
SIGNAL_WORDS = {"push": "git push", "deploy": "deploy", "tests": "test run"}

# Never a moment, whatever the settings say: health, money and private chats.
SENSITIVE_APPS = [
    "whatsapp*.exe", "telegram*.exe", "signal*.exe", "messenger*.exe", "line*.exe", "keepass*", "1password*", "bitwarden*",
    "com.whatsapp*", "org.telegram*", "org.thoughtcrime.securesms", "com.facebook.orca", "jp.naver.line*", "com.discord",
    "com.bca*", "id.co.bri*", "id.bmri*", "src.com.bni", "com.bni*", "id.co.bankbkemobile*", "com.btpn*", "com.jago*", "id.dana",
    "com.gojek.gopay*", "ovo.id", "com.shopeepay*", "com.paypal*", "com.halodoc*", "com.alodokter*", "com.google.android.apps.fitness",
    "com.samsung.android.app.health*", "com.myfitnesspal*", "com.flo*", "com.clue*", "org.iggymedia.periodtracker",
]  # fmt: skip
SENSITIVE_DOMAINS = [
    "web.whatsapp.com", "web.telegram.org", "messenger.com", "*.messenger.com", "mail.google.com", "outlook.live.com",
    "*bank*", "klikbca.com", "*.klikbca.com", "paypal.com", "*.paypal.com", "halodoc.com", "*.halodoc.com", "alodokter.com",
    "*.alodokter.com", "webmd.com", "*.webmd.com", "mayoclinic.org", "*.mayoclinic.org", "*.mychart.*", "pajak.go.id", "*.pajak.go.id",
]  # fmt: skip
SENSITIVE_TITLES = ["whatsapp", "telegram", "bank", "rekening", "saldo", "diagnos", "dokter", "klinik", "rumah sakit", "hospital"]
GAMES = [
    "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe", "riotclientservices.exe", "valorant*.exe", "leagueoflegends.exe",
    "league of legends.exe", "minecraft*.exe", "javaw.exe", "robloxplayerbeta.exe", "genshinimpact.exe", "dota2.exe", "cs2.exe",
    "fortnite*.exe", "eldenring.exe", "battle.net.exe", "overwatch.exe", "rocketleague.exe", "eafc*.exe", "fifa*.exe", "pubg*.exe",
    "com.mobile.legends", "com.tencent.ig", "com.garena.game.*", "com.dts.freefire*", "com.miHoYo.*", "com.hoyoverse.*", "com.supercell.*",
    "com.roblox.client", "com.mojang.minecraftpe", "com.activision.callofduty.shooter", "com.king.*", "com.ea.gp.*",
]  # fmt: skip


# ------------------------------------------------------------------ files --


def folder(home: Path) -> Path:
    return Path(home) / "moments"


def day_file(home: Path, d: date | str) -> Path:
    return folder(home) / f"{d if isinstance(d, str) else d.isoformat()}.json"


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(p: Path, obj) -> None:
    from .modes.common import atomic_json  # noqa: PLC0415

    atomic_json(p, obj)


def _now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def log_decision(home: Path, m: dict, action: str) -> None:
    """Append one decision (star, discard, add, ...) with what the moment was made of."""
    row = {"at": _now(), "action": action, "moment_id": m.get("moment_id"), "story_date": m.get("story_date"), "kind": m.get("kind"),
           "pattern": (m.get("facts") or {}).get("pattern"), "signals": m.get("signals", []), "score": m.get("score"), "words": m.get("words")}
    p = folder(home) / "decisions.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


# --------------------------------------------------------------- settings --


def settings(cfg: Config) -> dict:
    m = dict(getattr(cfg, "moments", None) or {})
    return {"enabled": bool(m.get("enabled", True)), "never_apps": [str(x) for x in (m.get("never_apps") or []) if isinstance(x, str) and x.strip()]}


class Privacy:
    """Is an app, site or window title off limits for moments?"""

    def __init__(self, cfg: Config):
        s = settings(cfg)
        self.apps = SENSITIVE_APPS + list(cfg.denylist_apps or []) + s["never_apps"]
        self.domains = SENSITIVE_DOMAINS + list(cfg.denylist_domains or [])
        self.titles = SENSITIVE_TITLES + list(cfg.denylist_title_patterns or [])

    def app(self, key: str | None) -> bool:
        return bool(key) and app_matches(self.apps, key)

    def domain(self, dom: str | None) -> bool:
        return bool(dom) and domain_matches(self.domains, dom)

    def title(self, t: str | None) -> bool:
        return bool(t) and title_matches(self.titles, t)


# ------------------------------------------------------------- candidates --


class Day:
    """What the rules read for one story day (loaded once)."""

    def __init__(self, con, cfg: Config, home: Path, d: date):
        from .sources import android  # noqa: PLC0415
        from .sources.android import PC_SQL, PHONE_SQL  # noqa: PLC0415

        self.con, self.cfg, self.home, self.d = con, cfg, Path(home), d
        self.tz = cfg.clock.tz
        self.bounds = cfg.clock.bounds(d)
        android.load_labels(con)
        q = ("SELECT start_utc, end_utc, app_key, title_scrubbed, state, duration_sec, device_id FROM silver_activity_timeline "
             "WHERE story_date = ? AND {} ORDER BY start_utc, segment_id")
        self.pc = con.execute(q.format(PC_SQL), [d]).fetchall()
        self.phone = con.execute(q.format(PHONE_SQL), [d]).fetchall()
        self.active = [r for r in self.pc if r[4] == "active"]
        self.visits = con.execute("SELECT visit_utc, domain FROM bronze_chrome_visits WHERE story_date = ?", [d]).fetchall()
        self.arcs = con.execute("SELECT arc_id, start_utc, end_utc, primary_app, switch_count, active_sec FROM silver_focus_arcs "
                                "WHERE story_date = ? ORDER BY start_utc", [d]).fetchall()
        self.beats = con.execute("SELECT beat_id, beat_type, start_utc, end_utc, receipts, strength FROM silver_story_beats "
                                 "WHERE story_date = ? ORDER BY seq", [d]).fetchall()
        self.signals = _signals(con, d)
        self.notes = con.execute("SELECT note_id, recorded_utc, transcript_scrubbed, story_date FROM silver_voice_insights "
                                 "WHERE story_date BETWEEN ? AND ? ORDER BY recorded_utc", [d - timedelta(days=1), d]).fetchall()

    def hm(self, t: datetime) -> str:
        return self.tz.to_local(t).strftime("%H:%M")

    def local_hour(self, t: datetime) -> int:
        return self.tz.to_local(t).hour


def _signals(con, d: date) -> list[dict]:
    out = []
    for name, first_local, sig in con.execute(
        "SELECT name, first_local, signals FROM silver_work_items WHERE story_date = ? AND kind = 'signal' ORDER BY first_local", [d]
    ).fetchall():
        s = json.loads(sig or "{}")
        out.append({"type": name, "time": first_local, "project": s.get("project")})
    return out


def _cand(day: Day, kind: str, s: datetime, e: datetime, score: int, facts: dict, signals: list[str], beat_id: str | None = None) -> dict:
    e = max(e, s)
    return {"kind": kind, "start_utc": s, "end_utc": e, "start": day.hm(s), "end": day.hm(e), "score": int(score), "facts": facts,
            "signals": signals, "beat_id": beat_id}


def _local_to_utc(day: Day, hm: str, ref: datetime) -> datetime:
    """'10:44' on the story day -> UTC (the nearest such clock time to ref)."""
    loc = day.tz.to_local(ref)
    h, m = int(hm[:2]), int(hm[3:5])
    t = loc.replace(hour=h, minute=m, second=0, microsecond=0)
    best = min((t + timedelta(days=k) for k in (-1, 0, 1)), key=lambda x: abs(x - loc))
    return day.tz.from_local(best)


def find_best(day: Day) -> list[dict]:
    out = []
    used_arcs: set[str] = set()
    for sig in day.signals:
        if sig["type"] not in ("push", "deploy", "tests") or not sig.get("time"):
            continue
        for a in day.arcs:
            t = _local_to_utc(day, sig["time"], a[2])
            if a[5] >= BEST_ARC_MIN and a[2] - BEST_SIGNAL_SLACK <= t <= a[2] + BEST_SIGNAL_SLACK and a[0] not in used_arcs:
                used_arcs.add(a[0])
                facts = {"pattern": f"focus_then_{sig['type']}", "signal": SIGNAL_WORDS[sig["type"]], "signal_time": sig["time"],
                         "focus": fmt_dur(a[5]), "app": app_name(a[3])}
                if sig.get("project"):
                    facts["project"] = sig["project"]
                bonus = {"deploy": 12, "push": 8, "tests": 6}[sig["type"]] + min(minutes(a[5]) // 15, 12)
                # the scene: the last half hour of the arc up to the push
                out.append(_cand(day, "best", max(a[1], t - SCENE), t, 70 + bonus, facts, ["long_focus", sig["type"]]))
    for eid, title, kind, first in day.con.execute(
        "SELECT entry_id, title, kind, evidence FROM gold_portfolio_entries WHERE story_date = ?", [day.d]
    ).fetchall():
        ev = json.loads(first or "{}") if isinstance(first, str) else {}
        span = ev.get("first_local"), ev.get("last_local")
        ref = day.bounds[0] + timedelta(hours=8)
        s = _local_to_utc(day, span[0], ref) if span[0] else None
        e = _local_to_utc(day, span[1], ref) if span[1] else s
        if s is None and day.active:
            s = e = day.active[-1][1]
        if s is None:
            continue
        out.append(_cand(day, "best", s, e or s, 85, {"pattern": "portfolio", "item": str(title)[:80], "portfolio_kind": kind}, ["portfolio"]))
    for bid, btype, s, e, rec, strength in day.beats:
        if btype != "breakthrough":
            continue
        r = json.loads(rec or "{}")
        if r.get("new_file"):
            facts = {"pattern": "new_file", "file": r["new_file"], "app": r.get("app"), "time_on_file": r.get("time_on_file")}
            out.append(_cand(day, "best", s, e, 55 + min(int(r.get("time_on_file_min") or 0) // 10, 15), facts, ["breakthrough"], bid))
    return out


def find_funny(day: Day) -> list[dict]:
    out = []
    # 1. a switch storm: >= 20 app switches inside 5 minutes
    act = [r for r in day.active if r[2]]
    best = None
    j = 0
    for i in range(1, len(act)):
        while act[i][0] - act[j][0] > STORM_WINDOW:
            j += 1
        sw = sum(1 for k in range(max(j, 1), i + 1) if (act[k][2] or "").lower() != (act[k - 1][2] or "").lower())
        if sw >= STORM_SWITCHES and (best is None or sw > best[0]):
            best = (sw, act[j][0], act[i][1], {a[2] for a in act[j:i + 1]})
    if best:
        sw, s, e, apps = best
        names = [app_name(a) for a, _ in Counter(r[2] for r in act if s <= r[0] <= e).most_common(3)]
        out.append(_cand(day, "funny", s, e, 60 + min(sw - STORM_SWITCHES, 20), {"pattern": "switch_storm", "switches": sw, "minutes": 5, "apps": names},
                         ["switch_storm"]) | {"_apps": sorted(apps)})
    # 2. YouTube again and again while on the same file
    cur_file, entries, first_t, last_t, in_yt = None, Counter(), {}, {}, False
    for r in day.active:
        t = (r[3] or "")
        is_yt = "youtube" in t.lower() and (r[2] or "").lower() in ("chrome.exe", "msedge.exe", "firefox.exe")
        if is_yt and not in_yt and cur_file:
            entries[cur_file] += 1
            first_t.setdefault(cur_file, r[0])
            last_t[cur_file] = r[1]
        in_yt = is_yt
        fs = files_in(t)
        if fs and not is_yt:
            cur_file = fs[0]
    for f, n in entries.most_common(1):
        if n >= YT_RETURNS:
            out.append(_cand(day, "funny", first_t[f], last_t[f], 62 + min(n - YT_RETURNS, 15) * 2, {"pattern": "youtube_returns", "returns": n, "file": f},
                             ["youtube_returns"]))
    # 3. the same villain again: on 5 of the last 7 days
    for cid, name, first, last in day.con.execute(
        "SELECT cast_id, display_name, first_utc, last_utc FROM silver_cast_appearances WHERE story_date = ? AND role = 'villain'", [day.d]
    ).fetchall():
        n = day.con.execute("SELECT count(DISTINCT story_date) FROM silver_cast_appearances WHERE cast_id = ? AND role = 'villain' "
                            "AND story_date BETWEEN ? AND ?", [cid, day.d - timedelta(days=6), day.d]).fetchone()[0]
        if n >= VILLAIN_DAYS and first and last:
            out.append(_cand(day, "funny", first, min(last, first + timedelta(hours=2)), 50 + (n - VILLAIN_DAYS) * 5,
                             {"pattern": "villain_again", "villain": name, "days_this_week": int(n)}, ["villain_again"]) | {"_apps": [cid.split(":", 1)[-1]]})
    # 4. "gua tidur cepet" in a note, still active after 01:00
    promise = next(((nid, t, txt) for nid, t, txt, _sd in day.notes if txt and R_SLEEP.search(txt) and t < day.bounds[1]), None)
    if promise:
        late = [r for r in day.pc + day.phone if r[4] == "active" and r[1] > promise[1] and r[0] < day.bounds[1]
                and SLEEP_LATE_HOUR <= day.local_hour(r[1]) < 4]
        if late:
            last = max(r[1] for r in late)
            said = R_SLEEP.search(promise[2]).group(0)
            out.append(_cand(day, "funny", late[0][0], last, 75, {"pattern": "sleep_promise", "said": said, "said_at": day.hm(promise[1]),
                             "still_active_at": day.hm(last)}, ["sleep_promise", "own_words"]) | {"_note": (promise[0], said)})
    # 5. the owner laughed in a note
    for nid, t, txt, sd in day.notes:
        if sd != day.d or not txt:
            continue
        m = R_LAUGH.search(txt)
        if m:
            snip = _snippet(txt, m)
            out.append(_cand(day, "funny", t, t, 58, {"pattern": "laughed", "said": snip, "at": day.hm(t)}, ["laughter", "own_words"])
                       | {"_note": (nid, m.group(0))})
            break
    return out


def find_rabbit_hole(day: Day) -> list[dict]:
    """funny: a browsing rabbit hole with many pages (the spiral beat)."""
    out = []
    for bid, btype, s, e, rec, strength in day.beats:
        r = json.loads(rec or "{}")
        if btype == "spiral" and int(r.get("pages") or 0) >= RABBIT_PAGES:
            facts = {"pattern": "rabbit_hole", "pages": int(r["pages"]), "sites": int(r.get("sites") or 0), "duration": r.get("duration")}
            out.append(_cand(day, "funny", s, e, 48 + min(int(r["pages"]) - RABBIT_PAGES, 20), facts, ["rabbit_hole"], bid))
    return out


def find_longest_focus(day: Day) -> list[dict]:
    """best, when nothing better: the day's longest focus arc (45 min or more)."""
    if not day.arcs:
        return []
    a = max(day.arcs, key=lambda a: a[5])
    if a[5] < BEST_ARC_MIN:
        return []
    facts = {"pattern": "longest_focus", "focus": fmt_dur(a[5]), "app": app_name(a[3])}
    return [_cand(day, "best", a[1], min(a[2], a[1] + SCENE), 44 + min(minutes(a[5]) // 30, 6), facts, ["long_focus"])]


def _snippet(text: str, m: re.Match, n: int = 90) -> str:
    """The sentence around a match, at most n characters."""
    parts = re.split(r"(?<=[.!?])\s+", text)
    pos = 0
    for p in parts:
        if pos <= m.start() < pos + len(p) + 1:
            return p.strip()[:n]
        pos += len(p) + 1
    return text[max(0, m.start() - 40): m.start() + 50].strip()


def find_comeback(day: Day) -> list[dict]:
    out = []
    for bid, btype, s, e, rec, strength in day.beats:
        if btype not in ("interlude", "spiral"):
            continue
        if btype == "interlude" and e - s < COMEBACK_AWAY:
            continue
        nxt = next((a for a in day.arcs if e - timedelta(minutes=1) <= a[1] <= e + COMEBACK_GAP and a[5] >= COMEBACK_FOCUS), None)
        if not nxt:
            continue
        r = json.loads(rec or "{}")
        facts = {"pattern": f"after_{'break' if btype == 'interlude' else 'rabbit_hole'}", "then_focus": fmt_dur(nxt[5]), "app": app_name(nxt[3]),
                 "back_at": day.hm(nxt[1])}
        if btype == "interlude":
            facts["away"] = r.get("duration")
        else:
            facts["rabbit_hole"] = r.get("duration")
            if r.get("pages"):
                facts["pages"] = r["pages"]
        out.append(_cand(day, "comeback", nxt[1], min(nxt[2], nxt[1] + SCENE), 55 + min(minutes(nxt[5]) // 15, 15), facts, ["comeback"], bid))
    return out


def find_late_night(day: Day) -> list[dict]:
    out = []
    for bid, btype, s, e, rec, strength in day.beats:
        if btype != "post_credits":
            continue
        r = json.loads(rec or "{}")
        m = int(r.get("after_23_min") or 0)
        if m >= LATE_MIN:
            facts = {"pattern": "after_23", "after_23": r.get("after_23_time"), "last_activity": r.get("last_activity"), "apps": (r.get("apps") or [])[:2]}
            out.append(_cand(day, "late_night", s, e, 45 + min(m // 10, 20), facts, ["late_night"], bid))
    return out


def find_gaming(day: Day) -> list[dict]:
    games = GAMES + [k for k, v in (day.cfg.app_categories or {}).items() if str(v).lower() in ("game", "games", "gaming")]
    per: Counter = Counter()
    span: dict = {}
    for r in day.pc + day.phone:
        if r[4] == "active" and r[2] and app_matches(games, r[2]):
            per[r[2]] += int(r[5] or 0)
            s, e = span.get(r[2], (r[0], r[1]))
            span[r[2]] = (min(s, r[0]), max(e, r[1]))
    out = []
    for app, sec in per.most_common(1):
        if sec >= GAME_MIN:
            s, e = span[app]
            out.append(_cand(day, "gaming", s, e, 50 + min(minutes(sec) // 15, 20), {"pattern": "played", "game": app_name(app), "played": fmt_dur(sec)},
                             ["gaming"]) | {"_apps": [app]})
    return out


def find_learned(day: Day) -> list[dict]:
    out = []
    for topic, kind, source, sec, first in day.con.execute(
        "SELECT topic, kind, source, active_sec, first_local FROM silver_learning_topics WHERE story_date = ? ORDER BY active_sec DESC", [day.d]
    ).fetchall():
        if not first:
            continue
        s = _local_to_utc(day, first, day.bounds[0] + timedelta(hours=12))
        if kind == "note":
            out.append(_cand(day, "learned", s, s, 60, {"pattern": "said_learned", "topic": str(topic)[:90]}, ["learned_note", "own_words"]))
        elif sec >= LEARN_WEB_SEC:
            out.append(_cand(day, "learned", s, s + timedelta(seconds=sec), 42 + min(sec // 600, 10),
                             {"pattern": "read_up", "topic": str(topic)[:90], "time": fmt_dur(sec), "where": source}, ["learned_web"]) | {"_domains": [source]})
    return out


def find_starred(day: Day) -> list[dict]:
    from . import lookback  # noqa: PLC0415

    acts = set(lookback.stars_for(day.home, day.d)["acts"])
    out = []
    for bid, btype, s, e, rec, strength in day.beats:
        if bid in acts:
            out.append(_cand(day, "starred", s, e, 100, {"pattern": "starred_act", "beat": btype}, ["owner_star"], bid))
    return out


FINDERS = (find_best, find_longest_focus, find_funny, find_rabbit_hole, find_comeback, find_late_night, find_gaming, find_learned, find_starred)


def candidates(con, cfg: Config, home: Path, d: date) -> list[dict]:
    """Every moment the rules see in day d, privacy-checked and scored (not yet picked)."""
    day = Day(con, cfg, home, d)
    priv = Privacy(cfg)
    out = []
    for fn in FINDERS:
        for c in fn(day):
            if private(day, priv, c):
                continue
            out.append(c)
    return out


def involved(day: Day, c: dict) -> tuple[Counter, set[str], list[str]]:
    """(seconds per app key, domains, titles) in the moment's time range (min. 1 minute)."""
    s, e = c["start_utc"], max(c["end_utc"], c["start_utc"] + timedelta(minutes=1))
    per: Counter = Counter()
    titles = []
    for r in day.pc + day.phone:
        ov = (min(r[1], e) - max(r[0], s)).total_seconds()
        if ov > 0 and r[2]:
            per[r[2]] += int(ov)
            if r[3]:
                titles.append(r[3])
    doms = {dm for t, dm in day.visits if s <= t <= e and dm}
    for a in c.get("_apps", []):
        per[a] += 60
    doms |= set(c.get("_domains", []))
    return per, doms, titles


def private(day: Day, priv: Privacy, c: dict) -> bool:
    """True when the moment touches a sensitive / denied / never-moments app or site.
    Funny moments: any presence. Others: a minute or more of it, or it is in the facts."""
    per, doms, titles = involved(day, c)
    strict = c["kind"] == "funny"
    for app, sec in per.items():
        if priv.app(app) and (strict or sec >= 60):
            return True
    if any(priv.domain(dm) for dm in doms):
        return True
    if any(priv.title(t) for t in titles) and strict:
        return True
    blob = json.dumps(c["facts"], ensure_ascii=False).lower()
    if any(priv.app(a) for a in c.get("_apps", [])) or any(priv.title(x) for x in [blob]):
        return True
    return False


def pick(cands: list[dict], n: int = MAX_PER_DAY) -> list[dict]:
    """The best-scoring candidates, one per kind, not overlapping much, above MIN_SCORE."""
    out: list[dict] = []
    for c in sorted(cands, key=lambda c: (-c["score"], c["start_utc"])):
        if len(out) >= n:
            break
        if c["score"] < MIN_SCORE or any(o["kind"] == c["kind"] for o in out):
            continue
        if any(_overlap(o, c) > 0.6 for o in out):
            continue
        out.append(c)
    return sorted(out, key=lambda c: c["start_utc"])


def _overlap(a: dict, b: dict) -> float:
    """Intersection over union of the two time ranges (same instant = 1)."""
    inter = (min(a["end_utc"], b["end_utc"]) - max(a["start_utc"], b["start_utc"])).total_seconds()
    union = (max(a["end_utc"], b["end_utc"]) - min(a["start_utc"], b["start_utc"])).total_seconds()
    if union <= 0:
        return 1.0 if a["start_utc"] == b["start_utc"] else 0.0
    return max(0.0, inter) / union


def moment_id(d: date, c: dict) -> str:
    return f"{d.isoformat()}-{c['kind']}-{c['start'].replace(':', '')}"


# ------------------------------------------------------------------ media --


def _dm(hm: str, day_start: str) -> int:
    from .myphotos import day_minute  # noqa: PLC0415

    return day_minute(hm, day_start)


def media_for(home: Path, cfg: Config, d: date, c: dict, docs: list[dict], priv: Privacy, notes_by_id: dict) -> list[dict]:
    """Up to MAX_MEDIA pictures (episode screenshots/cards of the beats it overlaps, the
    owner's own pictures taken in it), a voice-note snippet and the song playing then."""
    from . import myphotos  # noqa: PLC0415

    ds = cfg.day_start
    s0, e0 = _dm(c["start"], ds), max(_dm(c["end"], ds), _dm(c["start"], ds))
    s, e = s0 - 5, e0 + 5  # the owner's pictures: a little slack
    out: list[dict] = []
    beats = {b["beat_id"]: b for doc in docs for b in doc.get("beats", [])}
    pics: list[dict] = []
    for doc in docs:
        for p in doc.get("photos", []):
            b = beats.get(p.get("beat_id"), {})
            if p.get("app") and priv.app(p["app"]):
                continue
            bs, be = b.get("start"), b.get("end")
            # a beat that starts inside the moment (or the moment's own beat)
            hit = p.get("beat_id") == c.get("beat_id") or (bs and (s0 <= _dm(bs, ds) < e0 or (s0 == e0 and _dm(bs, ds) == s0)))
            if hit:
                pics.append(p)
    mine = []
    try:
        for p in myphotos.placed(home, cfg, d):
            hm = (p.get("taken_local") or "")[11:16]
            if (hm and s <= _dm(hm, ds) <= e) or (c.get("beat_id") and p.get("beat_id") == c["beat_id"]):
                mine.append({"beat_id": p.get("beat_id") or "", "kind": "mine", "source": "mine", "time": hm, "big": "", "lines": [],
                             "caption": p.get("caption") or "", "image": p["file"], "photo_id": p["photo_id"], "animated": bool(p.get("animated"))})
    except Exception:  # noqa: BLE001 - a broken manifest never blocks moments
        mine = []
    # the owner's pictures first, then screenshots, then cards
    order = {"mine": 0, "shot": 1}
    seen = set()
    for p in sorted(mine + pics, key=lambda p: order.get(p.get("kind"), 2)):
        key = p.get("photo_id") or p.get("shot_id") or f"{p.get('beat_id')}/{p.get('kind')}"
        if key in seen:
            continue
        seen.add(key)
        out.append({"type": "photo", "photo": p})
        if len(out) >= MAX_MEDIA:
            break
    note = c.get("_note")
    if note and note[0] in notes_by_id:
        n = notes_by_id[note[0]]
        a, b = _snippet_range(n, note[1])
        out.append({"type": "voice", "note_id": note[0], "from_sec": a, "to_sec": b, "quote": (c["facts"].get("said") or "")[:120]})
    song = _song(home, cfg, c)
    if song:
        out.append({"type": "song"} | song)
    return out


def _snippet_range(n: dict, word: str) -> tuple[float, float]:
    """Seconds of the note around the word (whole note when it has no word timing)."""
    words = (n.get("transcript") or {}).get("words") or []
    w0 = word.lower()
    for w in words:
        if w0 in str(w.get("w", "")).lower():
            return max(0.0, round(float(w["start"]) - 3, 1)), round(float(w["end"]) + 3, 1)
    return 0.0, float(n.get("duration_sec") or 0)


def _song(home: Path, cfg: Config, c: dict) -> dict | None:
    from . import music  # noqa: PLC0415

    if music.settings(cfg)["show"] == "off":
        return None
    con = c.get("_con")
    if con is None:
        return None
    r = con.execute(
        "SELECT title, artist FROM silver_music_tracks WHERE story_date = ? AND is_music AND start_utc <= ? AND end_utc >= ? "
        "ORDER BY listened_sec DESC LIMIT 1", [c["_d"], c["end_utc"], c["start_utc"]]).fetchone()
    return {"title": r[0], "artist": r[1]} if r else None


# ------------------------------------------------------------------ words --

WORDS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["moments"],
    "properties": {
        "moments": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["moment_id", "title", "caption"],
                "properties": {
                    "moment_id": {"type": "string"},
                    "title": {"type": "string", "minLength": 2, "maxLength": 60},
                    "caption": {"type": "string", "minLength": 8, "maxLength": 240},
                },
            },
        }
    },
}
# heavy swearing and insults: never in a caption (light "anjir", "wkwk", "gila" are fine)
R_HARSH = re.compile(r"\b(anjing|bangsat|bajingan|kontol|memek|ngentot|goblok|tolol|bego|idiot|stupid|fuck\w*|shit\w*|bitch|asshole|bodoh|babi)\b", re.I)


def voice_lang_register(home: Path, cfg: Config, d: date, docs: list[dict] | None = None) -> tuple[str, str, str | None]:
    """The day's storyteller, language and Indonesian register: the same as the day's episode
    (its document's language; the register the episode engine picks), so a moment never
    talks differently from the episode it sits on."""
    from .modes.common import language, voice_of_day  # noqa: PLC0415
    from .narrator.engine import episode_register, owner_style  # noqa: PLC0415

    docs = _docs(home, d) if docs is None else docs
    voice = next((str(doc["voice"]) for doc in docs if doc.get("voice")), None) or voice_of_day(home, cfg, d)
    lang = next((str(doc["language"]) for doc in docs if doc.get("language")), None) or language(cfg)
    try:
        st = owner_style(home, cfg, voice, lang)
    except Exception:  # noqa: BLE001 - no style sample is fine
        st = None
    return voice, lang, episode_register(cfg, home, voice, lang, st)


def words_input(cfg: Config, d: date, picked: list[dict], voice: str, lang: str, reg: str | None = None) -> dict:
    prof = cfg.profile or {}
    return {
        "mode": "moments", "story_date": d.isoformat(), "voice": voice, "language": lang, **({"register": reg} if reg else {}),
        "profile": {"avoid_topics": [w for w in (prof.get("avoid_topics") or []) if isinstance(w, str)]},
        "moments": [{"moment_id": m["moment_id"], "kind": m["kind"], "start": m["start"], "end": m["end"], "facts": m["facts"]} for m in picked],
    }


def check_words(words: dict, inp: dict) -> list[str]:
    from .modes.common import id_errors, text_errors  # noqa: PLC0415
    from .narrator.facts import register_errors  # noqa: PLC0415

    items = words.get("moments") or []
    ids = {m["moment_id"] for m in inp["moments"]}
    errs = id_errors(items, "moment_id", ids, "moments")
    if len({i.get("moment_id") for i in items}) < len(ids):
        errs.append(f"write every moment: {sorted(ids)}")
    errs += text_errors(words, inp)
    errs += register_errors({"moments": [{"title": it.get("title") or "", "caption": it.get("caption") or ""} for it in items]}, inp)
    for i, it in enumerate(items):
        for k in ("title", "caption"):
            if R_HARSH.search(it.get(k) or ""):
                errs.append(f"moments[{i}].{k}: no harsh swearing or insults")
    return errs


def template_words(m: dict, lang: str, reg: str | None = None) -> dict:
    """Built-in words for one moment (story.moments.<pattern>), from its facts only, in the
    episode's register (the Indonesian text is aku/kamu; gue/lo through the episode's conversion)."""
    f = dict(m["facts"])
    pat = f.get("pattern", m["kind"])
    params = {k: (", ".join(v) if isinstance(v, list) else v) for k, v in f.items() if v is not None}
    params |= {"start": m["start"], "end": m["end"]}
    for k in ("focus", "away", "then_focus", "played", "after_23", "time", "rabbit_hole", "time_on_file", "duration"):
        if isinstance(params.get(k), str):
            params[k] = i18n.localize_duration(params[k], lang, "long")
    key = f"story.moments.t.{pat}"
    title = i18n.t(f"{key}.title", lang, **params)
    caption = i18n.t(f"{key}.caption", lang, **params)
    if title.startswith("story.moments") or "{" in title + caption:  # a pattern without words: the kind's generic ones
        title = i18n.t(f"story.moments.kind.{m['kind']}", lang)
        caption = i18n.t("story.moments.t.generic.caption", lang, start=m["start"], end=m["end"])
    out = {"title": title[:60], "caption": caption[:240]}
    if lang == "id" and reg == "gue-lo":
        from .narrator.template import to_gue_lo  # noqa: PLC0415

        # the owner's quoted words stay exactly as said
        out = {k: "".join(x if i % 2 else to_gue_lo(x) for i, x in enumerate(re.split(r'("[^"]*")', v))) for k, v in out.items()}
    return out


def write_words(home: Path, cfg: Config, d: date, picked: list[dict], voice: str, lang: str, log, reg: str | None = None) -> tuple[dict[str, dict], dict]:
    """moment_id -> {title, caption}; and how they were written (status, model)."""
    from .modes.common import write_words as ask  # noqa: PLC0415

    if not picked:
        return {}, {"status": "none"}
    inp = words_input(cfg, d, picked, voice, lang, reg)
    w = ask(Paths(home), cfg, d, "moments", inp, WORDS_SCHEMA, check_words, log=log)
    meta = {"status": w.status, "model": w.model, "provider": w.provider, "prompt_version": w.prompt_version}
    if w.fallback_reason:
        meta["fallback_reason"] = w.fallback_reason[:200]
    if w.words:
        return {it["moment_id"]: {"title": it["title"].strip(), "caption": it["caption"].strip()} for it in w.words["moments"]}, meta
    return {m["moment_id"]: template_words(m, lang, reg) for m in picked}, meta


def fake(inp: dict) -> dict:
    """The fake storyteller's answer (tests): the template words."""
    return {"moments": [{"moment_id": m["moment_id"], **template_words(m, inp.get("language", "en"), inp.get("register"))} for m in inp["moments"]]}


# ------------------------------------------------------------------ build --


def _public(m: dict) -> dict:
    return {k: (fmt_utc(v) if isinstance(v, datetime) else v) for k, v in m.items() if not k.startswith("_")}


def _docs(home: Path, d: date) -> list[dict]:
    folder_ = Paths(home).episodes
    out = []
    for p in sorted(folder_.glob(f"{d.isoformat()}*.json")):
        if p.stem == d.isoformat() or re.fullmatch(rf"{d.isoformat()}-p\d+", p.stem):
            doc = _read(p, None)
            if doc:
                out.append(doc)
    return out


def build_day(home: Path, d: date, con=None, log=print, force: bool = False) -> dict:
    """Pick the day's moments, have their words written (only when the facts changed),
    keep the owner's stars/discards and added moments, save, and copy them into the
    day's episode documents. Returns the day file's content."""
    from . import db  # noqa: PLC0415

    home = Path(home)
    cfg = Config.load(home)
    if not settings(cfg)["enabled"]:
        return {"story_date": d.isoformat(), "moments": [], "disabled": True}
    own = con is None
    con = con or db.connect(Paths(home).db)
    try:
        cands = candidates(con, cfg, home, d)
        for c in cands:
            c["_con"], c["_d"] = con, d
        picked = pick([c for c in cands if c["kind"] != "starred"])
        starred = [c for c in cands if c["kind"] == "starred"]
        prev = _read(day_file(home, d), {})
        prev_by_id = {m["moment_id"]: m for m in prev.get("moments", [])}
        for c in picked + starred:
            c["moment_id"] = moment_id(d, c)
        # owner-added moments survive even if the act star is gone from the rules' view
        keep_user = [m for m in prev.get("moments", []) if m.get("added_by") == "owner" and m["moment_id"] not in {c["moment_id"] for c in starred}]
        docs = _docs(home, d)
        voice, lang, reg = voice_lang_register(home, cfg, d, docs)
        fhash = hashlib.sha256(json.dumps([[c["moment_id"], c["facts"]] for c in picked] + [voice, lang, reg], sort_keys=True,
                                          ensure_ascii=False).encode()).hexdigest()[:16]
        if not force and prev.get("facts_hash") == fhash and all(c["moment_id"] in prev_by_id for c in picked):
            words = {c["moment_id"]: {"title": prev_by_id[c["moment_id"]]["title"], "caption": prev_by_id[c["moment_id"]]["caption"]} for c in picked}
            meta = prev.get("words_meta", {})
        else:
            words, meta = write_words(home, cfg, d, picked, voice, lang, log, reg)
        priv = Privacy(cfg)
        from . import notes as notesmod  # noqa: PLC0415

        notes_by_id = {n["note_id"]: n for n in notesmod.scan(home, d) if not n.get("problems")}
        moments = []
        for c in picked + starred:
            m = _public(c)
            m |= {"moment_id": c["moment_id"], "story_date": d.isoformat(), "episode_ids": _episode_ids(docs, c), "voice": voice, "language": lang}
            m |= {"register": reg} if reg else {}
            w = words.get(c["moment_id"]) or template_words(c, lang, reg)
            m |= {"title": w["title"], "caption": w["caption"], "words": "template" if c["kind"] == "starred" else meta.get("status", "template")}
            if c["kind"] == "starred":
                m |= _act_words(docs, c.get("beat_id"), lang)
            m["media"] = media_for(home, cfg, d, c, docs, priv, notes_by_id)
            old = prev_by_id.get(c["moment_id"]) or {}
            m["state"] = old.get("state") or ("starred" if c["kind"] == "starred" else "auto")
            m["created_at"] = old.get("created_at") or _now()
            moments.append(m)
        # starred/discarded auto moments that the rules no longer pick are kept as they were (the owner decided)
        now_ids = {m["moment_id"] for m in moments}
        kept = [m for m in prev.get("moments", []) if m["moment_id"] not in now_ids and (m.get("state") in ("starred", "discarded"))]
        out = {"v": SCHEMA_VERSION, "story_date": d.isoformat(), "built_at": _now(), "facts_hash": fhash, "words_meta": meta,
               "moments": sorted(moments + [m for m in kept + keep_user if m["moment_id"] not in now_ids], key=lambda m: (m["start"], m["kind"]))}
        out["moments"] = _dedupe(out["moments"])
        _write(day_file(home, d), out)
        patch_episodes(home, d, out, con)
        log(f"  moments {d}: {', '.join(m['kind'] for m in out['moments']) or 'none'} [{meta.get('status')}]")
        return out
    finally:
        if own:
            con.close()


def _dedupe(ms: list[dict]) -> list[dict]:
    seen, out = set(), []
    for m in ms:
        if m["moment_id"] not in seen:
            seen.add(m["moment_id"])
            out.append(m)
    return out


def _episode_ids(docs: list[dict], c: dict) -> list[str]:
    out = []
    for doc in docs:
        if any(b.get("beat_id") == c.get("beat_id") for b in doc.get("beats", [])) or (doc.get("part") or 1) == 1 and not doc.get("window_utc"):
            out.append(doc.get("episode_id") or doc["story_date"])
            continue
        w = doc.get("window_utc") or {}
        if w.get("start") and parse_utc(w["start"]) <= c["start_utc"] < parse_utc(w["end"]):
            out.append(doc.get("episode_id"))
    return out


def _act_words(docs: list[dict], beat_id: str | None, lang: str) -> dict:
    for doc in docs:
        for a in doc.get("acts", []):
            if a.get("beat_id") == beat_id:
                para = (a.get("paragraphs") or [""])[0]
                return {"title": (a.get("heading") or i18n.t("story.moments.kind.starred", lang))[:60], "caption": para[:240]}
    return {}


def shown(ms: list[dict]) -> list[dict]:
    """What a page shows: auto and starred moments (starred first within a day's order)."""
    return [m for m in ms if m.get("state") != "discarded"]


def patch_episodes(home: Path, d: date, dayobj: dict, con=None) -> int:
    """Copy the day's shown moments into every stored episode document of the day (so the
    phone gets them with the episode); no re-narration."""
    from . import db  # noqa: PLC0415
    from .narrator.engine import _atomic_write, write_index  # noqa: PLC0415

    paths = Paths(home)
    ms = shown(dayobj.get("moments", []))
    own = con is None
    con = con or db.connect(paths.db)
    changed = 0
    try:
        for part, ej in con.execute("SELECT part, episode_json FROM gold_episodes WHERE story_date = ? AND mode = 'story' ORDER BY part", [d]).fetchall():
            doc = json.loads(ej)
            if doc.get("moments") == ms:
                continue
            doc["moments"] = ms
            js = json.dumps(doc, ensure_ascii=False, indent=1)
            con.execute("UPDATE gold_episodes SET episode_json = ? WHERE story_date = ? AND mode = 'story' AND part = ?", [js, d, part])
            eid = doc.get("episode_id") or d.isoformat()
            _atomic_write(paths.episodes / f"{eid}.json", js)
            if doc.get("voice"):
                _atomic_write(paths.episodes / "voices" / f"{eid}.{doc['voice']}.json", js)
            changed += 1
        if changed:
            write_index(con, paths)
    finally:
        if own:
            con.close()
    return changed


# ------------------------------------------------------------ read API ----


def day(home: Path, d: date | str, include_discarded: bool = False) -> list[dict]:
    ms = _read(day_file(home, d), {}).get("moments", [])
    return ms if include_discarded else shown(ms)


def list_moments(home: Path, start: date | None = None, end: date | None = None, kinds: list[str] | None = None,
                 states: list[str] | None = None) -> list[dict]:
    """Moments of [start, end] (inclusive, either open), newest first, filtered by kind/state.
    Default states: auto and starred."""
    states = states or ["auto", "starred"]
    out = []
    f = folder(home)
    for p in sorted(f.glob("????-??-??.json"), reverse=True) if f.exists() else []:
        try:
            dd = date.fromisoformat(p.stem)
        except ValueError:
            continue
        if (start and dd < start) or (end and dd > end):
            continue
        for m in sorted(_read(p, {}).get("moments", []), key=lambda m: m.get("start", ""), reverse=True):
            if (not kinds or m.get("kind") in kinds) and m.get("state", "auto") in states:
                out.append(m)
    return out


def get(home: Path, mid: str) -> dict | None:
    """One moment with its media, by id (`YYYY-MM-DD-<kind>-HHMM`)."""
    d = mid[:10]
    return next((m for m in _read(day_file(home, d), {}).get("moments", []) if m.get("moment_id") == mid), None)


def _save_day(home: Path, d: str, obj: dict) -> None:
    _write(day_file(home, d), obj)
    try:
        patch_episodes(home, date.fromisoformat(d), obj)
    except Exception:  # noqa: BLE001 - the moments file is the truth; the copy catches up on the next build
        pass


def set_state(home: Path, mid: str, state: str) -> dict:
    """The owner's star / discard (`buang`) / back to auto."""
    if state not in STATES:
        return {"ok": False, "message": f"state must be one of {', '.join(STATES)}"}
    d = mid[:10]
    obj = _read(day_file(home, d), {})
    hit = next((m for m in obj.get("moments", []) if m.get("moment_id") == mid), None)
    if not hit:
        return {"ok": False, "message": f"no moment {mid}"}
    hit["state"] = state
    hit["decided_at"] = _now()
    _save_day(home, d, obj)
    log_decision(home, hit, state)
    return {"ok": True, "moment": hit, "moments": shown(obj["moments"])}


def add_from_beat(home: Path, d: date, beat_id: str) -> dict:
    """The owner makes an act a moment (kind 'starred', the act's own heading and words, no storyteller call)."""
    cfg = Config.load(home)
    docs = _docs(home, d)
    beat = next((b for doc in docs for b in doc.get("beats", []) if b.get("beat_id") == beat_id), None)
    if not beat:
        return {"ok": False, "message": f"no act {beat_id} on {d}"}
    _, lang, reg = voice_lang_register(home, cfg, d, docs)
    c = {"kind": "starred", "start": beat.get("start") or "00:00", "end": beat.get("end") or beat.get("start") or "00:00", "score": 100,
         "facts": {"pattern": "starred_act", "beat": beat.get("type")}, "signals": ["owner_star"], "beat_id": beat_id}
    c["moment_id"] = moment_id(d, c)
    words = _act_words(docs, beat_id, lang) or template_words(c, lang, reg)
    from . import notes as notesmod  # noqa: PLC0415

    m = dict(c) | {"story_date": d.isoformat(), "episode_ids": [doc.get("episode_id") for doc in docs if any(b.get("beat_id") == beat_id for b in doc.get("beats", []))],
                   "language": lang, "words": "template", "state": "starred", "added_by": "owner", "created_at": _now()} | words
    m["media"] = media_for(home, cfg, d, c, docs, Privacy(cfg), {n["note_id"]: n for n in notesmod.scan(home, d) if not n.get("problems")})
    obj = _read(day_file(home, d), {"v": SCHEMA_VERSION, "story_date": d.isoformat(), "moments": []})
    obj["moments"] = sorted([x for x in obj.get("moments", []) if x["moment_id"] != m["moment_id"]] + [m], key=lambda x: (x["start"], x["kind"]))
    _save_day(home, d.isoformat(), obj)
    log_decision(home, m, "add")
    return {"ok": True, "moment": m, "moments": shown(obj["moments"])}


def drop_beat(home: Path, d: date, beat_id: str) -> dict:
    """The act's star is gone: its owner-made moment goes too."""
    obj = _read(day_file(home, d), {"moments": []})
    gone = [m for m in obj.get("moments", []) if m.get("beat_id") == beat_id and m.get("kind") == "starred"]
    obj["moments"] = [m for m in obj.get("moments", []) if m not in gone]
    if gone:
        _save_day(home, d.isoformat(), obj)
        for m in gone:
            log_decision(home, m, "remove")
    return {"ok": True, "removed": len(gone), "moments": shown(obj.get("moments", []))}


__all__ = ["KINDS", "STATES", "build_day", "candidates", "pick", "day", "list_moments", "get", "set_state", "add_from_beat", "drop_beat", "Privacy"]


# ------------------------------------------------------------------- meme --
# F1 "Meme card": top/bottom text for a moment's picture, written by the storyteller in the day's
# language and register, checked like captions, with built-in words as the fallback. The image is
# drawn by the app; `photo_safety` says which pictures may be shown as they are.

MEME_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["top", "bottom"],
    "properties": {"top": {"type": "string", "minLength": 2, "maxLength": 48}, "bottom": {"type": "string", "minLength": 2, "maxLength": 48}},
}


def meme_input(cfg: Config, m: dict, voice: str, lang: str, reg: str | None = None) -> dict:
    inp = words_input(cfg, date.fromisoformat(m["story_date"]), [m], voice, lang, reg)
    inp["mode"] = "meme"
    inp["moments"][0] |= {"title": m.get("title", ""), "caption": m.get("caption", "")}
    return inp


R_ID_WORDS = re.compile(r"\b(yang|aja|nggak|gak|kok|banget|udah|sudah|lagi|doang|dan|ini|itu|tapi|buat|sama|dengan|kamu|lo|gue|aku)\b", re.I)
R_EN_WORDS = re.compile(r"\b(the|and|is|was|this|that|with|your|you|just|but|for|then|again)\b", re.I)


def language_errors(words: dict, lang: str) -> list[str]:
    """Both lines are in the day's language: an English day takes no Indonesian words, an Indonesian day no run of English function words."""
    errs = []
    for k in ("top", "bottom"):
        v = re.sub(r'"[^"]*"', " ", words.get(k) or "")
        if lang == "en" and R_ID_WORDS.search(v):
            errs.append(f"{k}: write in English, the language of this day")
        if lang == "id" and len({m.lower() for m in R_EN_WORDS.findall(v)}) >= 2:
            errs.append(f"{k}: write in Indonesian, the language of this day")
    return errs


def check_meme(words: dict, inp: dict) -> list[str]:
    """Same rules as captions (facts, avoided topics, register, no harsh words) plus: nothing the scrubber would change."""
    from .modes.common import text_errors  # noqa: PLC0415
    from .narrator.facts import register_errors  # noqa: PLC0415
    from .scrub import Scrubber  # noqa: PLC0415

    errs = text_errors(words, inp) + register_errors({"meme": [{"top": words.get("top") or "", "bottom": words.get("bottom") or ""}]}, inp)
    errs += language_errors(words, inp.get("language", "en"))
    sc = Scrubber()
    for k in ("top", "bottom"):
        v = words.get(k) or ""
        if R_HARSH.search(v):
            errs.append(f"{k}: no harsh swearing or insults")
        if sc.scrub_text(v) != v:
            errs.append(f"{k}: no emails, numbers or secrets")
        if len(v) > 48:
            errs.append(f"{k}: at most 48 characters")
    return errs


def clip(s: str, n: int) -> str:
    """At most n characters, cut at a word with '…' (never mid-word; one long word is cut inside)."""
    s = " ".join((s or "").split())
    if len(s) <= n:
        return s
    head = s[: n - 1]
    sp = head.rfind(" ")
    return (head[:sp] if sp > n // 3 else head).rstrip(" .,;:!?-") + "…"


def template_meme(m: dict, lang: str, reg: str | None = None) -> dict:
    """Built-in meme words: the card's title on top, a line per kind below (story.moments.meme.<kind>)."""
    out = {"top": clip(m.get("title") or i18n.t(f"story.moments.kind.{m['kind']}", lang), 48), "bottom": clip(i18n.t(f"story.moments.meme.{m['kind']}", lang), 48)}
    if lang == "id" and reg == "gue-lo":
        from .narrator.template import to_gue_lo  # noqa: PLC0415

        out = {k: to_gue_lo(v) for k, v in out.items()}
    return out


def fake_meme(inp: dict) -> dict:
    return template_meme(inp["moments"][0], inp.get("language", "en"), inp.get("register"))


def photo_safety(home: Path, cfg: Config, m: dict) -> dict[str, bool]:
    """photo key (shot_id / photo_id / beat_id) -> may it be shown as it is on a meme?
    A screenshot is unsafe when its stored OCR text has anything the scrubber changes (emails, phone
    numbers, tokens ...) or was redacted at capture, or when its OCR record is missing. The app then
    draws a plain background instead. The owner's own pictures and cards are fine."""
    from . import photos  # noqa: PLC0415
    from .scrub import Scrubber  # noqa: PLC0415

    shots = {s.get("shot_id"): s for s in photos.scan(home, m["story_date"])}
    sc = Scrubber(cfg.internal_hostnames)
    out: dict[str, bool] = {}
    for x in m.get("media", []):
        if x.get("type") != "photo":
            continue
        p = x["photo"]
        if p.get("kind") != "shot":
            out[p.get("photo_id") or p.get("beat_id") or ""] = True
            continue
        out[p.get("shot_id") or ""] = shot_safe(shots.get(p.get("shot_id")), sc)
    return out


def shot_safe(s: dict | None, sc) -> bool:
    """May this screenshot record's picture be shown as it is (meme card, story reel)?"""
    if not s:
        return False
    text = " ".join((s.get("ocr_text") or "").split())
    return not int(s.get("ocr_redactions") or 0) and sc.scrub_text(text) == text


def meme(home: Path, mid: str, regen: bool = False, log=lambda *a: None) -> dict:
    """Words and picture safety for a moment's meme. Cached in moments/memes.json until `regen`."""
    m = get(home, mid)
    if not m:
        return {"ok": False, "message": f"no moment {mid}"}
    cfg = Config.load(home)
    cache_p = folder(home) / "memes.json"
    cache = _read(cache_p, {})
    words = None if regen else cache.get(mid)
    if not words:
        from .modes.common import write_words as ask  # noqa: PLC0415

        d = date.fromisoformat(m["story_date"])
        voice, lang, reg = voice_lang_register(home, cfg, d)
        inp = meme_input(cfg, m, voice, lang, reg)
        w = ask(Paths(home), cfg, d, "meme", inp, MEME_SCHEMA, check_meme, log=log)
        if w.words:
            words = {"top": w.words["top"].strip(), "bottom": w.words["bottom"].strip(), "source": "narrator"}
        else:
            words = template_meme(m, lang, reg) | {"source": "template"}
        cache[mid] = words
        _write(cache_p, cache)
    return {"ok": True, "moment_id": mid, **words, "photos": photo_safety(home, cfg, m)}


def save_meme_png(home: Path, mid: str, b64: str) -> dict:
    """"Save meme": the PNG the app drew, into <data folder>/exports/memes/ (like posters)."""
    import base64  # noqa: PLC0415
    import binascii  # noqa: PLC0415

    try:
        raw = base64.b64decode(b64.strip().split(",", 1)[-1], validate=False)
    except (binascii.Error, ValueError) as e:
        return {"ok": False, "message": f"not a PNG: {e}"}
    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) > 25_000_000:
        return {"ok": False, "message": "not a PNG"}
    safe = "".join(c for c in mid if c.isalnum() or c in "-_")[:60] or "moment"
    out = Path(home) / "exports" / "memes" / f"meme-{safe}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(raw)
    return {"ok": True, "path": str(out)}
