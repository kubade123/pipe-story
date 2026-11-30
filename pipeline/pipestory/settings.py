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

from .config import Config, ConfigError, Paths, chrome_user_data_dir, parse_toml
from .timeutil import Tz, parse_day_start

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
VOICES = ["roast", "coach", "noir"]
PROVIDERS = ["ollama", "openai_compatible", "anthropic", "none", "fake"]
R_ENV = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
R_DOMAIN = re.compile(r"^[A-Za-z0-9*?._-]+$")


# --------------------------------------------------------------- reading ---


def defaults() -> dict:
    c = Config()
    v = {f.name: getattr(c, f.name) for f in fields(c) if f.name != "load_warnings"}
    v["profile"] = {"name": "", "role": "data engineer", "city": "", "weekly_goal": "", "inside_jokes": [], "avoid_topics": []}
    v["llm"] = {"provider": "ollama", "model": "llama3.1:8b", "base_url": "http://localhost:11434", "api_key_env": "", "allow_cloud": False}
    v["narrator"] = {"default_voice": "roast"}
    v["notify"] = {"toast": True}
    v["app"] = {"autostart": True, "morning_time": "08:30"}
    v["voice"] = {"enabled": True, "max_minutes": 10, "whisper_model": "small", "keep_audio_days": 30}
    v["screenshots"] = {"enabled": False, "max_per_day": 200, "polaroid_filter": True, "exclude_apps": [], "exclude_title_patterns": [], "ocr_to_storyteller": "local_only"}
    return v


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
    }
    try:
        raw = parse_toml(toml.read_bytes(), toml, out["warnings"]) if toml.exists() else {}
        Config.from_dict(raw)  # type checks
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


def validate(values: dict) -> tuple[dict, dict[str, str]]:
    """UI values -> (clean values, {field: message}). Field names are dotted."""
    v = _merge(defaults(), values or {})
    err: dict[str, str] = {}
    tz = str(v.get("timezone") or "system").strip()
    try:
        Tz.parse(tz)
    except ValueError:
        err["timezone"] = 'Use "system", "UTC" or an offset like +07:00.'
    v["timezone"] = tz
    ds = str(v.get("day_start") or "04:00").strip()
    try:
        parse_day_start(ds)
    except ValueError:
        err["day_start"] = "Use a time like 04:00 (24-hour clock)."
    v["day_start"] = ds
    for k in LIST_KEYS:
        v[k] = _clean_list(v.get(k))
    for k in ("denylist_domains", "work_allowlist_domains", "internal_hostnames"):
        v[k] = [_clean_domain(x) for x in v[k]]
        bad = [x for x in v[k] if not R_DOMAIN.match(x)]
        if bad:
            err[k] = f"Not a domain: {', '.join(bad[:3])}. Write it like github.com or *.example.com."
    sd = str(v.get("stories_dir") or "").strip()
    if sd and not (re.match(r"^[A-Za-z]:[\\/]", sd) or sd.startswith(("/", "\\\\", "~", "%"))):
        err["stories_dir"] = r"Use a full folder path, like C:\Users\you\Documents\Obsidian\PipeStory, or leave it empty."
    v["stories_dir"] = sd
    prof = v.get("profile") or {}
    for k in ("name", "role", "city", "weekly_goal"):
        prof[k] = str(prof.get(k) or "").strip()
        if len(prof[k]) > 200:
            err[f"profile.{k}"] = "Keep this under 200 characters."
    for k in ("inside_jokes", "avoid_topics"):
        prof[k] = _clean_list(prof.get(k))
    v["profile"] = {k: prof[k] for k in PROFILE_KEYS} | {k: x for k, x in prof.items() if k not in PROFILE_KEYS}
    nar = v.get("narrator") or {}
    if nar.get("default_voice") not in VOICES:
        err["narrator.default_voice"] = "Choose Roast, Coach or Noir."
    app = dict(v.get("app") or {})
    app["autostart"] = bool(app.get("autostart", True))
    mt = str(app.get("morning_time") or "08:30").strip()
    try:
        parse_day_start(mt)
    except ValueError:
        err["app.morning_time"] = "Use a time like 08:30 (24-hour clock)."
    app["morning_time"] = mt
    v["app"] = app
    vo = dict(v.get("voice") or {})
    vo["enabled"] = bool(vo.get("enabled", True))
    if vo.get("whisper_model") not in ("tiny", "base", "small"):
        err["voice.whisper_model"] = "Choose tiny, base or small."
    try:
        kd = int(vo.get("keep_audio_days", 30))
        if not 1 <= kd <= 3650:
            raise ValueError
        vo["keep_audio_days"] = kd
    except (TypeError, ValueError):
        err["voice.keep_audio_days"] = "Use a number of days from 1 to 3650."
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
        err["screenshots.max_per_day"] = "Use a number from 1 to 500."
    sh["exclude_apps"] = _clean_list(sh.get("exclude_apps"))
    sh["exclude_title_patterns"] = _clean_list(sh.get("exclude_title_patterns"))
    if sh.get("ocr_to_storyteller", "local_only") not in ("local_only", "allowed", "never"):
        err["screenshots.ocr_to_storyteller"] = "Choose local_only, allowed or never."
    v["screenshots"] = sh
    llm = dict(v.get("llm") or {})
    prov = str(llm.get("provider") or "ollama")
    if prov not in PROVIDERS:
        err["llm.provider"] = "Choose a storyteller from the list."
    url = str(llm.get("base_url") or "").strip().rstrip("/")
    if prov in ("ollama", "openai_compatible"):
        if not re.match(r"^https?://[^\s/]+", url):
            err["llm.base_url"] = "Use an address like http://localhost:11434 (Ollama) or http://localhost:20128/v1 (9router)."
        if not str(llm.get("model") or "").strip():
            err["llm.model"] = "Choose or type a model name."
    if prov == "anthropic" and url and not url.startswith("https://"):
        err["llm.base_url"] = "Leave empty for the official Claude API."
    env = str(llm.get("api_key_env") or "").strip()
    if env and not R_ENV.match(env):
        err["llm.api_key_env"] = "An environment variable name has only letters, digits and _ (for example ANTHROPIC_API_KEY)."
    llm.update({"provider": prov, "base_url": url, "model": str(llm.get("model") or "").strip(), "api_key_env": env})
    llm["allow_cloud"] = bool(llm.get("allow_cloud"))
    eff = str(llm.get("effort") or "").strip().lower()
    if eff and eff not in ("low", "medium", "high", "xhigh", "max"):
        err["llm.effort"] = "Choose low, medium, high, xhigh or max."
    llm["effort"] = eff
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
    clean, errors = validate(values)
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
    # the app owns these keys: a cleared field must not come back from the old file
    known_llm = {"provider", "model", "base_url", "api_key_env", "allow_cloud", "effort"}
    merged["llm"] = {k: x for k, x in (existing.get("llm") or {}).items() if k not in known_llm} | clean["llm"]
    text = to_toml(merged)
    tomllib.loads(text)  # never write something we cannot read back
    Config.from_dict(tomllib.loads(text))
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
    write_atomic(toml, to_toml({k: d[k] for k in ("timezone", "day_start", "work_allowlist_domains", "profile", "llm", "narrator", "app", "voice", "screenshots")}))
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
        checks.append(_check("settings", "Settings file", "ok", "pipestory.toml is valid" if (home / "pipestory.toml").exists() else "defaults in use (no settings saved yet)"))
    except ConfigError as e:
        checks.append(_check("settings", "Settings file", "fail", str(e), "Open Settings and fix the field, or use Reset to defaults (a backup is kept)."))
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
                t = datetime.fromisoformat(last.replace("Z", "+00:00"))
                mins = int((datetime.now(timezone.utc) - t).total_seconds() // 60)
                age = f", last change {mins} min ago"
                st = "ok" if mins <= 60 else "warn"
            except ValueError:
                pass
        checks.append(_check("today_data", "Today's activity", st, f"{n} segment(s) recorded today{age}", "" if st == "ok" else "Is the collector running? Start it above."))
    else:
        checks.append(_check("today_data", "Today's activity", "fail", "nothing recorded yet today", "Start the collector and use the PC for a few minutes."))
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
            checks.append(_check("chrome", "Chrome history", "warn", f"{len(profs)} profile(s), cannot open: {', '.join(unreadable)}", "Close and reopen Chrome, then check again."))
        else:
            checks.append(_check("chrome", "Chrome history", "ok", f"{len(profs)} Chrome profile(s) found"))
    else:
        checks.append(_check("chrome", "Chrome history", "warn", "no Chrome profile found", "Only Chrome is supported in this version; other browsers are not counted."))
    # storyteller
    try:
        s = LLMSettings.from_config(cfg.llm)
        code, msg = check(s)
        fix = {0: "", 1: "Open Settings > Storyteller and use Test connection.", 2: "Pull or choose the model (see the message).", 3: "Turn on 'Allow cloud' in Settings > Storyteller, or choose Ollama."}.get(code, "")
        checks.append(_check("llm", "Storyteller (LLM)", "ok" if code == 0 else "warn" if code in (2, 3) else "fail", msg, fix))
    except ProviderError as e:
        checks.append(_check("llm", "Storyteller (LLM)", "fail", str(e), "Open Settings > Storyteller."))
    # screenshots (M5)
    from .photos import scan, shot_cfg  # noqa: PLC0415

    sc = shot_cfg(cfg)
    if sc.get("enabled"):
        n = len(scan(home, today))
        checks.append(_check("screenshots", "Screenshots", "ok", f"on: {n} candidate(s) today (blurred and filtered on this PC; 3-6 kept per episode)"))
    else:
        checks.append(_check("screenshots", "Screenshots", "ok", "off (optional; Settings > Screenshots or the tray)"))
    # last pipeline run and episodes
    checks.append(_last_run(paths))
    return {"data_home": str(home), "today": today.isoformat(), "checks": checks}


def _last_run(paths: Paths) -> dict:
    if not paths.db.exists():
        return _check("last_run", "Last episode build", "warn", "no day built yet", "Use 'Build today's episode'.")
    try:
        import duckdb  # noqa: PLC0415

        con = duckdb.connect(str(paths.db), read_only=True)
    except Exception:  # noqa: BLE001 - locked by a running build
        return _check("last_run", "Last episode build", "warn", "a build is running right now", "Wait for it to finish, then check again.")
    try:
        r = con.execute(
            "SELECT story_date, run_id, max(ended_at), sum(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), "
            "string_agg(CASE WHEN status = 'failed' THEN step END, ', ') FROM ops_pipeline_runs "
            "WHERE run_id = (SELECT run_id FROM ops_pipeline_runs ORDER BY started_at DESC LIMIT 1) GROUP BY 1, 2"
        ).fetchone()
        ep = None
        try:
            ep = con.execute("SELECT story_date, episode_no, title, validation_status FROM gold_episodes ORDER BY story_date DESC LIMIT 1").fetchone()
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        return _check("last_run", "Last episode build", "warn", f"cannot read the build history ({type(e).__name__})")
    finally:
        con.close()
    if not r:
        return _check("last_run", "Last episode build", "warn", "no day built yet", "Use 'Build today's episode'.")
    d, _, ended, failed, steps = r
    when = ended.strftime("%Y-%m-%d %H:%M UTC") if ended else "?"
    epi = f"; newest episode {ep[1]} ({ep[0]}): {ep[2]} [{ep[3]}]" if ep else ""
    if failed:
        return _check("last_run", "Last episode build", "fail", f"day {d} built {when} with failed step(s): {steps}{epi}", "Build again; if it keeps failing, send logs\\pipeline.log.")
    return _check("last_run", "Last episode build", "ok", f"day {d} built {when}{epi}")
