"""Settings and health for the app (M2): the app never edits pipestory.toml or
opens DuckDB itself; it calls these through the CLI (`pipestory config show|save|
reset`, `llm-check --json`, `llm-models`, `health`, `cloud-preview`,
`cloud-approve`, `secret`) and gets JSON back.

pipestory.toml is written UTF-8 without BOM, atomically, after validation, with
a .bak of the previous file. Keys the app does not know are kept."""

from __future__ import annotations

import json
import os
import re
import shutil
import tomllib
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path

from . import i18n
from .config import Config, ConfigError, Paths, chrome_user_data_dir, parse_toml
from .i18n import t
from .narrator.providers import PROVIDER_KEYS, migrate_llm
from .timeutil import Tz, parse_day_start

DEFAULT_HOTKEY = "Ctrl+Alt+N"
_HOTKEY_MODS = ("Ctrl", "Alt", "Shift", "Super")
_R_HOTKEY_KEY = re.compile(r"^(?:[A-Z0-9]|F(?:[1-9]|1\d|2[0-4])|Space)$")


def clean_hotkey(s: str) -> str | None:
    """"ctrl+alt+n" -> "Ctrl+Alt+N" (modifiers in a fixed order); None when it is not a usable
    system-wide shortcut: it needs Ctrl, Alt or Win plus one letter, digit, F-key or Space."""
    parts = [p.strip() for p in str(s or "").split("+")]
    if len(parts) < 2:
        return None
    key = parts[-1]
    key = "Space" if key.lower() == "space" else key.upper()
    mods = {p.capitalize() if p.lower() != "ctrl" else "Ctrl" for p in parts[:-1]}
    if not mods <= set(_HOTKEY_MODS) or not mods & {"Ctrl", "Alt", "Super"} or len(mods) != len(parts) - 1 or not _R_HOTKEY_KEY.match(key):
        return None
    return "+".join([m for m in _HOTKEY_MODS if m in mods] + [key])


LIST_KEYS = [
    "passive_apps",
    "passive_title_patterns",
    "denylist_apps",
    "denylist_domains",
    "denylist_title_patterns",
    "work_allowlist_domains",
    "internal_hostnames",
]
PROFILE_KEYS = ["name", "role", "city", "weekly_goal", "inside_jokes", "avoid_topics"]
VOICES = ["roast", "coach", "noir"]  # plus the owner's souls (souls.py)
PROVIDERS = ["ollama", "openai_compatible", "anthropic", "none", "fake"]  # = narrator.providers.PROVIDERS
R_ENV = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
R_DOMAIN = re.compile(r"^[A-Za-z0-9*?._-]+$")


# --------------------------------------------------------------- reading ---


def defaults() -> dict:
    c = Config()
    v = {f.name: getattr(c, f.name) for f in fields(c) if f.name != "load_warnings"}
    v["profile"] = {"name": "", "role": "data engineer", "city": "", "weekly_goal": "", "inside_jokes": [], "avoid_topics": []}
    v["llm"] = default_llm()
    v["narrator"] = {"default_voice": "roast", "id_register": "auto"}
    v["notify"] = {"toast": True}
    v["app"] = {"autostart": True, "morning_time": "08:30", "nudge": True, "nudge_time": "21:00", "autostart_asked": False}
    v["voice"] = {"enabled": True, "max_minutes": 10, "whisper_model": "small", "keep_audio_days": 30}
    v["screenshots"] = {"enabled": False, "max_per_day": 200, "polaroid_filter": True, "exclude_apps": [], "exclude_title_patterns": [], "ocr_to_storyteller": "local_only",
                       "keep_unchosen_days": 0, "keep_chosen_days": 0}
    v["language"] = {"app": "auto", "stories": "same"}
    v["quicknote"] = {"enabled": True, "hotkey": DEFAULT_HOTKEY}  # 0.24
    v["modes"] = {"show_balance": True, "learning_domains": []}  # M7
    v["music"] = {"pc": True, "phone": False, "counts": "music", "show": "story", "always_channels": [], "never_channels": []}  # 0.15
    v["health"] = {"phone": False}  # sleep and steps from the phone (health.py)
    v["calendar"] = {"on": False, "calendars": [], "location": False}  # Google Calendar (calendar.py)
    v["boss"] = {"enabled": True}  # weekly boss fight (boss.py)
    v["moments"] = {"enabled": True, "never_apps": []}  # moments of the day (moments.py)
    return v


def default_llm() -> dict:
    """[llm] with each provider's own table (0.10.1, narrator/providers.py)."""
    return {
        "provider": "ollama",
        "allow_cloud": False,
        "ollama": {"base_url": "http://localhost:11434", "model": "llama3.1:8b"},
        "openai_compatible": {"base_url": "http://localhost:20128/v1", "model": "", "api_key_env": ""},
        "anthropic": {"model": "claude-haiku-5-5", "effort": "medium", "api_key_env": "", "base_url": ""},
    }


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def show(home: Path) -> dict:
    """Everything the Settings page needs, also when the file is broken."""
    from .narrator.engine import cloud_approved  # noqa: PLC0415
    from .narrator.providers import DEFAULTS, LLMSettings  # noqa: PLC0415
    from .secrets import get_secret  # noqa: PLC0415

    paths = Paths(home)
    toml = home / "pipestory.toml"
    out = {
        "path": str(toml),
        "exists": toml.exists(),
        "data_home": str(home),
        "ok": True,
        "error": None,
        "warnings": [],
        "values": defaults(),
        "provider_defaults": DEFAULTS,
        "languages": i18n.languages(),
        "system_language": i18n.system_language(),
    }
    try:
        raw = parse_toml(toml.read_bytes(), toml, out["warnings"]) if toml.exists() else {}
        Config.from_dict(raw)  # type checks
        if isinstance(raw.get("llm"), dict):
            raw = raw | {"llm": migrate_llm(raw["llm"])}  # 0.10.0 files: flat [llm] keys
        out["values"] = _merge(out["values"], raw)
    except ConfigError as e:
        out["ok"], out["error"] = False, str(e)
    except OSError as e:
        out["ok"], out["error"] = False, f"Cannot read {toml}: {e}"
    v = out["values"]
    cfg = Config.from_dict({k: v[k] for k in v if k in Config.__dataclass_fields__}) if out["ok"] else Config()
    out["stories_dir_effective"] = str(paths.stories(cfg))
    p = v["llm"].get("provider", "ollama")
    out["api_key_stored"] = {prov: bool(get_secret(prov)) for prov in ("openai_compatible", "anthropic")}
    try:
        s = LLMSettings.from_config(v["llm"])
        out["cloud"] = {"is_cloud": s.is_cloud, "approved": cloud_approved(paths, s)}
    except Exception:  # noqa: BLE001
        out["cloud"] = {"is_cloud": p in ("openai_compatible", "anthropic"), "approved": False}
    return out


# ------------------------------------------------------------ validation ---


def _clean_list(v) -> list[str]:
    if isinstance(v, str):
        v = [x for x in re.split(r"[\n,]", v)]
    return [str(x).strip() for x in (v or []) if str(x).strip()]


def _clean_domain(d: str) -> str:
    d = re.sub(r"^[a-z]+://", "", d.strip().lower())
    return d.split("/")[0]


def validate(values: dict, home: Path | None = None) -> tuple[dict, dict[str, str]]:
    """UI values -> (clean values, {field: message}). Field names are dotted."""
    values = dict(values or {})
    if isinstance(values.get("llm"), dict):  # flat [llm] keys (older apps, scripts) before the defaults' tables
        values["llm"] = migrate_llm(values["llm"])
    v = _merge(defaults(), values)
    err: dict[str, str] = {}
    tz = str(v.get("timezone") or "system").strip()
    try:
        Tz.parse(tz)
    except ValueError:
        err["timezone"] = t("cli.err.timezone")
    v["timezone"] = tz
    ds = str(v.get("day_start") or "04:00").strip()
    try:
        parse_day_start(ds)
    except ValueError:
        err["day_start"] = t("cli.err.time", example="04:00")
    v["day_start"] = ds
    for k in LIST_KEYS:
        v[k] = _clean_list(v.get(k))
    for k in ("denylist_domains", "work_allowlist_domains", "internal_hostnames"):
        v[k] = [_clean_domain(x) for x in v[k]]
        bad = [x for x in v[k] if not R_DOMAIN.match(x)]
        if bad:
            err[k] = t("cli.err.domain", list=", ".join(bad[:3]))
    sd = str(v.get("stories_dir") or "").strip()
    if sd and not (re.match(r"^[A-Za-z]:[\\/]", sd) or sd.startswith(("/", "\\\\", "~", "%"))):
        err["stories_dir"] = t("cli.err.stories_dir")
    v["stories_dir"] = sd
    prof = v.get("profile") or {}
    for k in ("name", "role", "city", "weekly_goal"):
        prof[k] = str(prof.get(k) or "").strip()
        if len(prof[k]) > 200:
            err[f"profile.{k}"] = t("cli.err.max_chars", n=200)
    for k in ("inside_jokes", "avoid_topics"):
        prof[k] = _clean_list(prof.get(k))
    v["profile"] = {k: prof[k] for k in PROFILE_KEYS} | {k: x for k, x in prof.items() if k not in PROFILE_KEYS}
    nar = v.get("narrator") or {}
    from .souls import exists as soul_exists  # noqa: PLC0415

    if nar.get("default_voice") not in VOICES and not soul_exists(home, str(nar.get("default_voice") or "")):
        err["narrator.default_voice"] = t("cli.err.voice")
    if str(nar.get("id_register") or "auto") not in ("auto", "aku-kamu", "gue-lo"):
        err["narrator.id_register"] = t("cli.err.choose_list")
    app = dict(v.get("app") or {})
    app["autostart"] = bool(app.get("autostart", True))
    mt = str(app.get("morning_time") or "08:30").strip()
    try:
        parse_day_start(mt)
    except ValueError:
        err["app.morning_time"] = t("cli.err.time", example="08:30")
    app["morning_time"] = mt
    app["nudge"] = bool(app.get("nudge", True))
    app["autostart_asked"] = bool(app.get("autostart_asked", False))  # 0.17: asked once, on Home
    nt = str(app.get("nudge_time") or "21:00").strip()
    try:
        parse_day_start(nt)
    except ValueError:
        err["app.nudge_time"] = t("cli.err.time", example="21:00")
    app["nudge_time"] = nt
    v["app"] = app
    vo = dict(v.get("voice") or {})
    vo["enabled"] = bool(vo.get("enabled", True))
    if vo.get("whisper_model") not in ("tiny", "base", "small"):
        err["voice.whisper_model"] = t("cli.err.whisper_model")
    try:
        kd = int(vo.get("keep_audio_days", 30))
        if not 1 <= kd <= 3650:
            raise ValueError
        vo["keep_audio_days"] = kd
    except (TypeError, ValueError):
        err["voice.keep_audio_days"] = t("cli.err.keep_days")
    try:
        rd = int(v.get("retention_bronze_days", 30))
        if not 1 <= rd <= 3650:
            raise ValueError
        v["retention_bronze_days"] = rd
    except (TypeError, ValueError):
        err["retention_bronze_days"] = t("cli.err.keep_days")
    try:
        vo["max_minutes"] = max(1, min(10, int(vo.get("max_minutes", 10))))
    except (TypeError, ValueError):
        vo["max_minutes"] = 10
    v["voice"] = vo
    sh = dict(v.get("screenshots") or {})
    sh["enabled"] = bool(sh.get("enabled", False))
    sh["polaroid_filter"] = bool(sh.get("polaroid_filter", True))
    try:
        mp = int(sh.get("max_per_day", 200))
        if not 1 <= mp <= 500:
            raise ValueError
        sh["max_per_day"] = mp
    except (TypeError, ValueError):
        err["screenshots.max_per_day"] = t("cli.err.range", lo=1, hi=500)
    for k in ("keep_unchosen_days", "keep_chosen_days"):  # 0 = delete right after the episode / keep forever
        try:
            n = int(sh.get(k, 0) or 0)
            if not 0 <= n <= 3650:
                raise ValueError
            sh[k] = n
        except (TypeError, ValueError):
            err[f"screenshots.{k}"] = t("cli.err.range", lo=0, hi=3650)
    sh["exclude_apps"] = _clean_list(sh.get("exclude_apps"))
    sh["exclude_title_patterns"] = _clean_list(sh.get("exclude_title_patterns"))
    if sh.get("ocr_to_storyteller", "local_only") not in ("local_only", "allowed", "never"):
        err["screenshots.ocr_to_storyteller"] = t("cli.err.choose_list")
    v["screenshots"] = sh
    lg = dict(v.get("language") or {})
    codes = i18n.available()
    lg["app"] = str(lg.get("app") or "auto").strip().lower()
    lg["stories"] = str(lg.get("stories") or "same").strip().lower()
    if lg["app"] != "auto" and lg["app"] not in codes:
        err["language.app"] = t("cli.err.language", list=", ".join(["auto", *codes]))
    if lg["stories"] != "same" and lg["stories"] not in codes:
        err["language.stories"] = t("cli.err.language", list=", ".join(["same", *codes]))
    v["language"] = lg
    mo = dict(v.get("modes") or {})  # M7: Balance tab on/off, extra learning sites
    mo["show_balance"] = bool(mo.get("show_balance", True))
    mo["learning_domains"] = _clean_list(mo.get("learning_domains"))
    bad = [x for x in mo["learning_domains"] if not R_DOMAIN.match(x)]
    if bad:
        err["modes.learning_domains"] = f"Not a site name: {bad[0]} (use names like docs.example.com or *.example.org)."
    v["modes"] = mo
    mu = dict(v.get("music") or {})  # 0.15: the episode's soundtrack (music.py)
    mu["pc"] = bool(mu.get("pc", True))
    mu["phone"] = bool(mu.get("phone", False))
    mu["counts"] = str(mu.get("counts") or "music").strip().lower()
    if mu["counts"] not in ("music", "everything"):
        err["music.counts"] = t("cli.err.choose_list")
    mu["show"] = str(mu.get("show") or "story").strip().lower()
    if mu["show"] not in ("story", "list", "off"):
        err["music.show"] = t("cli.err.choose_list")
    for k in ("always_channels", "never_channels"):
        mu[k] = [x[:120] for x in _clean_list(mu.get(k))]
    v["music"] = mu
    v["health"] = {"phone": bool((v.get("health") or {}).get("phone", False))}
    ca = v.get("calendar") or {}
    v["calendar"] = {"on": bool(ca.get("on", False)), "calendars": _clean_list(ca.get("calendars")), "location": bool(ca.get("location", False))}
    v["boss"] = {"enabled": bool((v.get("boss") or {}).get("enabled", True))}
    mm = dict(v.get("moments") or {})
    v["moments"] = {"enabled": bool(mm.get("enabled", True)), "never_apps": [x[:120] for x in _clean_list(mm.get("never_apps"))]}
    qn = dict(v.get("quicknote") or {})  # 0.24: the system-wide quick-note shortcut
    qn["enabled"] = bool(qn.get("enabled", True))
    hk = clean_hotkey(qn.get("hotkey") or DEFAULT_HOTKEY)
    if hk is None:
        err["quicknote.hotkey"] = t("cli.err.hotkey")
        hk = str(qn.get("hotkey") or DEFAULT_HOTKEY)
    qn["hotkey"] = hk
    v["quicknote"] = qn
    llm = migrate_llm(v.get("llm") or {})
    prov = str(llm.get("provider") or "ollama")
    if prov not in PROVIDERS:
        err["llm.provider"] = t("cli.err.provider")
    # every provider's own table is cleaned; only the selected one can block saving (an
    # Anthropic user is never asked for an Ollama address, and the other way round)
    for p in ("ollama", "openai_compatible", "anthropic"):
        tb = dict(llm.get(p) or {}) if isinstance(llm.get(p), dict) else {}
        for k in PROVIDER_KEYS:
            if k in tb:
                tb[k] = str(tb[k] or "").strip()
        if "base_url" in tb:
            tb["base_url"] = tb["base_url"].rstrip("/")
        if "effort" in tb:
            tb["effort"] = tb["effort"].lower()
        if p == prov:
            url, env, eff = tb.get("base_url", ""), tb.get("api_key_env", ""), tb.get("effort", "")
            if p in ("ollama", "openai_compatible"):
                if not re.match(r"^https?://[^\s/]+", url):
                    err["llm.base_url"] = t("cli.err.base_url")
                if not tb.get("model"):
                    err["llm.model"] = t("cli.err.model")
            if p == "anthropic" and url and not url.startswith("https://"):
                err["llm.base_url"] = t("cli.err.anthropic_url")
            if env and not R_ENV.match(env) and p in ("openai_compatible", "anthropic"):
                err["llm.api_key_env"] = t("cli.err.env_name")
            if eff and eff not in ("low", "medium", "high", "xhigh", "max") and p == "anthropic":
                err["llm.effort"] = t("cli.err.choose_list")
        llm[p] = {k: x for k, x in tb.items() if x not in ("", None)}
    llm["provider"] = prov
    llm["allow_cloud"] = bool(llm.get("allow_cloud"))
    for k in [k for k in llm if llm[k] in ("", None)]:
        del llm[k]
    v["llm"] = llm
    return v, err


# --------------------------------------------------------------- writing ---


def _toml_value(x) -> str:
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, (int, float)):
        return repr(x)
    if isinstance(x, str):
        return json.dumps(x, ensure_ascii=False)
    if isinstance(x, list):
        return "[" + ", ".join(_toml_value(i) for i in x) + "]"
    raise TypeError(f"cannot write {type(x).__name__} to TOML")


def _key(k: str) -> str:
    return k if re.match(r"^[A-Za-z0-9_-]+$", k) else json.dumps(k)


def to_toml(v: dict) -> str:
    lines = ["# PipeStory settings. Written by the PipeStory app; you can also edit it in Notepad.", ""]
    scal = {k: x for k, x in v.items() if not isinstance(x, dict)}
    tabs = {k: x for k, x in v.items() if isinstance(x, dict)}
    lines += [f"{_key(k)} = {_toml_value(x)}" for k, x in scal.items()]

    def table(name: str, d: dict):
        inner = {k: x for k, x in d.items() if not isinstance(x, dict)}
        sub = {k: x for k, x in d.items() if isinstance(x, dict)}
        lines.extend(["", f"[{name}]"] + [f"{_key(k)} = {_toml_value(x)}" for k, x in inner.items()])
        for k, x in sub.items():
            table(f"{name}.{_key(k)}", x)

    for k, d in tabs.items():
        table(_key(k), d)
    return "\n".join(lines) + "\n"


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:  # UTF-8, no BOM
        f.write(text)
    os.replace(tmp, path)


def save(home: Path, values: dict) -> dict:
    clean, errors = validate(values, home)
    if errors:
        return {"ok": False, "errors": errors}
    toml = home / "pipestory.toml"
    existing: dict = {}
    if toml.exists():
        try:
            existing = parse_toml(toml.read_bytes(), toml)
        except ConfigError:
            existing = {}
    merged = _merge(existing, clean)
    # the app owns these keys: a cleared field must not come back from the old file, and
    # the flat keys of 0.10.0 files are gone once each provider has its own table
    old_llm = existing.get("llm") or {}
    known = {"provider", "allow_cloud", *PROVIDER_KEYS}
    llm = {k: x for k, x in old_llm.items() if k not in known and not isinstance(x, dict)}
    for k, x in old_llm.items():  # a table the app does not know ([llm.fake]) stays
        if isinstance(x, dict) and k not in clean["llm"]:
            llm[k] = x
    for k, x in clean["llm"].items():
        if isinstance(x, dict):  # unknown keys in a provider's table stay (timeout_seconds)
            keep = old_llm.get(k) if isinstance(old_llm.get(k), dict) else {}
            llm[k] = {a: b for a, b in keep.items() if a not in PROVIDER_KEYS} | x
        else:
            llm[k] = x
    merged["llm"] = llm
    text = to_toml(merged)
    try:
        tomllib.loads(text)  # never write something we cannot read back
        Config.from_dict(tomllib.loads(text))
    except (tomllib.TOMLDecodeError, ConfigError) as e:
        # a value that only exists in pipestory.toml (no field in the app): say so, by name
        return {"ok": False, "errors": {"_file": t("cli.err.file_value", error=str(e))}}
    if toml.exists():
        shutil.copy2(toml, toml.with_name("pipestory.toml.bak"))
    write_atomic(toml, text)
    return {"ok": True, "errors": {}, "path": str(toml)}


def set_screenshots(home: Path, on: bool) -> dict:
    """The tray's Screenshots on/off: change only that, keep everything else."""
    vals = show(home)["values"]
    vals.setdefault("screenshots", {})["enabled"] = bool(on)
    res = save(home, vals)
    return res | {"enabled": bool(on)}


def reset(home: Path) -> dict:
    """Keep a dated backup of the current file and write the defaults."""
    toml = home / "pipestory.toml"
    backup = None
    if toml.exists():
        backup = toml.with_name(f"pipestory.toml.broken-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(toml, backup)
    d = defaults()
    write_atomic(toml, to_toml({k: d[k] for k in ("timezone", "day_start", "work_allowlist_domains", "profile", "llm", "narrator", "app", "voice", "screenshots", "language", "quicknote")}))
    return {"ok": True, "path": str(toml), "backup": str(backup) if backup else None}


# ---------------------------------------------------------------- health ---


def _check(id_, label, status, detail, fix=""):
    return {"id": id_, "label": label, "status": status, "detail": detail, "fix": fix}


def health(home: Path) -> dict:
    """Pipeline-side checks for the Health page. The app adds the collector state."""
    from .narrator.providers import LLMSettings, ProviderError, check  # noqa: PLC0415

    paths = Paths(home)
    checks = []
    try:
        cfg = Config.load(home)
        checks.append(_check("settings", t("cli.health.settings"), "ok", t("cli.health.settings_ok") if (home / "pipestory.toml").exists() else t("cli.health.settings_default")))
    except ConfigError as e:
        checks.append(_check("settings", t("cli.health.settings"), "fail", str(e), t("cli.health.settings_fix")))
        cfg = Config()
    # today's data from the collector
    today = cfg.clock.today()
    spool = paths.spool / f"{today.isoformat()}.jsonl"
    if spool.exists():
        n, last = 0, None
        try:
            with spool.open("r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.strip():
                        n += 1
                        try:
                            last = json.loads(line).get("end_utc") or last
                        except ValueError:
                            pass
        except OSError:
            pass
        age = ""
        st = "ok"
        if last:
            try:
                ts = datetime.fromisoformat(last.replace("Z", "+00:00"))
                mins = int((datetime.now(timezone.utc) - ts).total_seconds() // 60)
                age = t("cli.health.last_change", n=mins)
                st = "ok" if mins <= 60 else "warn"
            except ValueError:
                pass
        checks.append(_check("today_data", t("cli.health.today"), st, t("cli.health.today_segments", count=n) + age, "" if st == "ok" else t("cli.health.today_fix_stale")))
    else:
        checks.append(_check("today_data", t("cli.health.today"), "fail", t("cli.health.today_none"), t("cli.health.today_fix")))
    # chrome history
    ud = chrome_user_data_dir()
    profs = [p for p in ud.glob("*") if (p / "History").exists()] if ud.exists() else []
    if profs:
        unreadable = []
        for p in profs:
            try:
                with open(p / "History", "rb") as f:
                    f.read(16)
            except OSError:
                unreadable.append(p.name)
        if unreadable:
            checks.append(_check("chrome", t("cli.health.chrome"), "warn", t("cli.health.chrome_unreadable", count=len(profs), list=", ".join(unreadable)), t("cli.health.chrome_fix")))
        else:
            checks.append(_check("chrome", t("cli.health.chrome"), "ok", t("cli.health.chrome_ok", count=len(profs))))
    else:
        checks.append(_check("chrome", t("cli.health.chrome"), "warn", t("cli.health.chrome_none"), t("cli.health.chrome_none_fix")))
    # storyteller
    try:
        s = LLMSettings.from_config(cfg.llm)
        code, msg = check(s)
        fix = {0: "", 1: t("cli.health.llm_fix_1"), 2: t("cli.health.llm_fix_2"), 3: t("cli.health.llm_fix_3")}.get(code, "")
        checks.append(_check("llm", t("cli.health.llm"), "ok" if code == 0 else "warn" if code in (2, 3) else "fail", msg, fix))
    except ProviderError as e:
        checks.append(_check("llm", t("cli.health.llm"), "fail", str(e), t("cli.health.llm_fix_settings")))
    # screenshots (M5)
    from .photos import scan, shot_cfg  # noqa: PLC0415

    sc = shot_cfg(cfg)
    if sc.get("enabled"):
        n = len(scan(home, today))
        checks.append(_check("screenshots", t("cli.health.shots"), "ok", t("cli.health.shots_on", count=n)))
    else:
        checks.append(_check("screenshots", t("cli.health.shots"), "ok", t("cli.health.shots_off")))
    # the morning build: did it fail, and why (I2)
    bf = _build_failure(home)
    if bf:
        checks.append(bf)
    # last pipeline run and episodes
    checks.append(_last_run(paths))
    return {"data_home": str(home), "today": today.isoformat(), "checks": checks}


def _build_failure(home: Path) -> dict | None:
    """I2: the last morning build that did not work, in plain words; the raw error is in
    `more` (collapsed in the UI) and `retry` is the day the "Try again" button builds."""
    from . import buildfail  # noqa: PLC0415

    f = buildfail.read(home)
    if not f:
        return None
    tpl = bool(f.get("template"))
    why = buildfail.plain(str(f.get("reason") or ""), template=tpl)
    c = _check("build", t("cli.health.build"), "warn" if tpl else "fail", t("cli.health.build_template" if tpl else "cli.health.build_failed", date=f["date"], count=f.get("tries", 1), why=why), t("cli.health.build_fix"))
    c["more"] = f"{f.get('at', '')}\n{f.get('reason', '')}".strip()
    c["retry"] = f["date"]
    return c


def _last_run(paths: Paths) -> dict:
    if not paths.db.exists():
        return _check("last_run", t("cli.health.last"), "warn", t("cli.health.last_none"), t("cli.health.last_none_fix"))
    try:
        import duckdb  # noqa: PLC0415

        con = duckdb.connect(str(paths.db), read_only=True)
    except Exception:  # noqa: BLE001 - locked by a running build
        return _check("last_run", t("cli.health.last"), "warn", t("cli.health.last_busy"), t("cli.health.last_busy_fix"))
    try:
        r = con.execute(
            "SELECT story_date, run_id, max(ended_at), sum(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), "
            "string_agg(CASE WHEN status = 'failed' THEN step END, ', ') FROM ops_pipeline_runs "
            "WHERE run_id = (SELECT run_id FROM ops_pipeline_runs ORDER BY started_at DESC LIMIT 1) GROUP BY 1, 2"
        ).fetchone()
        ep = None
        try:
            ep = con.execute("SELECT story_date, episode_no, title, validation_status FROM gold_episodes WHERE mode = 'story' ORDER BY story_date DESC, part DESC LIMIT 1").fetchone()
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        return _check("last_run", t("cli.health.last"), "warn", t("cli.health.last_unreadable", error=type(e).__name__))
    finally:
        con.close()
    if not r:
        return _check("last_run", t("cli.health.last"), "warn", t("cli.health.last_none"), t("cli.health.last_none_fix"))
    d, _, ended, failed, steps = r
    when = ended.strftime("%Y-%m-%d %H:%M UTC") if ended else "?"
    epi = t("cli.health.newest", n=ep[1], date=ep[0], title=ep[2], status=ep[3]) if ep else ""
    if failed:
        return _check("last_run", t("cli.health.last"), "fail", t("cli.health.last_failed", date=d, when=when, steps=steps) + epi, t("cli.health.last_failed_fix"))
    return _check("last_run", t("cli.health.last"), "ok", t("cli.health.last_ok", date=d, when=when) + epi)
