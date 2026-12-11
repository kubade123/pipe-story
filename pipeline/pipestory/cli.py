"""Command line: `pipestory run|episode|episodes|report|ops --date YYYY-MM-DD|today|yesterday`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from datetime import date, timedelta

from . import __version__, db
from .i18n import t
from .config import Config, ConfigError, DataFolderMissing, Paths, data_home
from .timeutil import parse_utc


def resolve_date(s: str, home) -> date:
    cfg = Config.load(home)
    today = cfg.clock.today()
    v = s.strip().lower()
    if v == "today":
        return today
    if v == "yesterday":
        return today - timedelta(days=1)
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise SystemExit(f"--date must be YYYY-MM-DD, today or yesterday (got {s!r})")


def cmd_ops(home, d: date) -> int:
    con = db.connect(Paths(home).db)
    try:
        runs = con.execute(
            "SELECT run_id, step, status, rows_in, rows_out, message FROM ops_pipeline_runs WHERE story_date = ? AND run_id = "
            "(SELECT run_id FROM ops_pipeline_runs WHERE story_date = ? ORDER BY started_at DESC LIMIT 1) ORDER BY started_at",
            [d, d],
        ).fetchall()
        if not runs:
            print(f"no pipeline runs recorded for {d}")
            return 1
        print(f"ops_pipeline_runs for {d} (run {runs[0][0]}):")
        for _, step, st, ri, ro, msg in runs:
            print(f"  {step:<24} {st:<7} in={ri:<6} out={ro:<6} {msg or ''}")
        dq = con.execute(
            "SELECT check_name, status, value, threshold, detail FROM ops_data_quality WHERE story_date = ? AND run_id = "
            "(SELECT run_id FROM ops_data_quality WHERE story_date = ? ORDER BY checked_at DESC LIMIT 1) ORDER BY check_name",
            [d, d],
        ).fetchall()
        print("data quality:")
        for c, st, v, th, det in dq:
            print(f"  {c:<28} {st:<5} value={v} threshold={th} {det}")
        counts = {
            t: con.execute(f"SELECT count(*) FROM {t} WHERE story_date = ?", [d]).fetchone()[0]
            for t in db.PARTITIONED
        }
        print("rows for this day:")
        for t, n in counts.items():
            print(f"  {t:<26} {n}")
        return 0
    finally:
        con.close()


def _episode_args(sp, with_force=True):
    sp.add_argument("--voice", help="narrator voice: roast, coach, noir or the file name of one of your storytellers (default: [narrator] default_voice, else roast)")
    sp.add_argument("--no-toast", action="store_true", help="do not show the Windows toast")
    sp.add_argument("--approve-cloud", action="store_true", help="approve sending the logged payload to the configured cloud LLM (asked once)")


def cmd_new_episode(home, a) -> int:
    from .newepisode import build_new

    now = parse_utc(a.now) if a.now else None
    res = build_new(home, now, voice=a.voice, log=lambda *x: print(*x, file=sys.stderr), toast=not a.no_toast, approve_cloud=a.approve_cloud,
                    progress=lambda e: print("progress " + json.dumps(e), flush=True))
    _out(res)
    return 0 if res.get("ok") else 1


def cmd_episode(home, d: date, a) -> int:
    from .narrator.engine import EpisodeError, build_episode

    log = (lambda *x: print(*x, file=sys.stderr)) if a.json else print
    try:
        res = build_episode(home, d, voice=a.voice, force=a.force, approve_cloud=a.approve_cloud, log=log, toast=not a.no_toast, part=a.part, depth=getattr(a, "depth", None) or "standard")
    except EpisodeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.json:
        sys.stdout.write(json.dumps(res.doc) + "\n")  # ASCII-only: safe in any console code page
    return 0


def _out(obj) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")  # ASCII JSON: safe in every console code page


def _stdin_json() -> dict:
    raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode()
    text = raw.decode("utf-8-sig").strip()
    return json.loads(text) if text else {}


def cmd_config_json(home, action: str) -> int:
    from . import settings

    if action == "show":
        _out(settings.show(home))
        return 0
    if action == "reset":
        _out(settings.reset(home))
        return 0
    try:
        values = _stdin_json()
    except ValueError as e:
        _out({"ok": False, "errors": {"_": f"the app sent settings that are not JSON ({e})"}})
        return 2
    res = settings.save(home, values)
    _out(res)
    return 0 if res["ok"] else 2


def cmd_soul(home, a) -> int:
    """Storytellers the owner writes (docs/SOULS.md); JSON in and out for the app."""
    from . import i18n, souls

    lang = i18n.ui_lang()
    if a.action == "list":
        _out({"souls": souls.list_all(home, lang), "folder": str(souls.folder(home))})
        return 0
    if a.action == "show":
        try:
            _out({"ok": True, "soul": souls.builtin(a.slug, lang).as_dict() if a.slug in souls.BUILTIN else souls.load(home, a.slug).as_dict()})
            return 0
        except (KeyError, OSError, ValueError) as e:
            _out({"ok": False, "message": str(e).strip("'")})
            return 2
    if a.action == "duplicate":
        try:
            _out({"ok": True, "soul": souls.duplicate(home, a.slug, lang)})
            return 0
        except (KeyError, OSError, ValueError) as e:
            _out({"ok": False, "message": str(e).strip("'")})
            return 2
    if a.action == "delete":
        res = souls.delete(home, a.slug or "")
        _out(res)
        return 0 if res["ok"] else 2
    if a.action == "import":
        if a.path:
            res = souls.import_file(home, Path(a.path))
        else:
            raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode()
            res = souls.import_file(home, text=raw.decode("utf-8-sig", errors="replace"))
        _out(res)
        return 0 if res["ok"] else 2
    if a.action == "export":
        try:
            _out(souls.export_file(home, a.slug, Path(a.path) if a.path else None))
            return 0
        except (KeyError, OSError) as e:
            _out({"ok": False, "message": str(e).strip("'")})
            return 2
    try:
        data = _stdin_json()
    except ValueError as e:
        _out({"ok": False, "errors": {"_": f"not JSON ({e})"}})
        return 2
    if a.action == "save":
        res = souls.save(home, data, a.slug)
        _out(res)
        return 0 if res["ok"] else 2
    if a.action == "preview":
        from .narrator.engine import preview_episode

        d = resolve_date(a.date, home) if a.date else None
        res = preview_episode(home, data, d, log=lambda *x: print(*x, file=sys.stderr))
        _out(res)
        return 0 if res["ok"] else 2
    return 2


def cmd_style(home, a) -> int:
    """Write like me (docs/I18N.md): the owner's own way of talking, local only."""
    from . import i18n, style
    from .scrub import Scrubber

    cfg = Config.load(home)
    lang = a.lang or i18n.story_language(cfg)
    if a.action == "show":
        raw = style.load(home, lang)
        name = (cfg.profile or {}).get("name")
        st = style.for_prompt(home, lang, Scrubber(cfg.internal_hostnames), [name] if name else []) if raw else None
        _out({"lang": lang, "text": raw or "", "card": st["card"] if st else None, "excerpts": st["excerpts"] if st else [],
              "off_for": style.off_for(home), "path": str(style.path(home, lang))})
        return 0
    if a.action == "transcripts":
        from .notes import listing

        out = []
        today = cfg.clock.today()
        from datetime import timedelta as _td

        for i in range(0, 30):
            for n in listing(home, cfg, today - _td(days=i)):
                if n.get("text") and len(out) < 10:
                    out.append({"date": n["story_date"], "time": n["time"], "kind": n["kind"], "text": n["text"]})
        _out({"transcripts": out})
        return 0
    if a.action == "save":
        raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode()
        _out(style.save(home, lang, raw.decode("utf-8-sig", errors="replace")))
        return 0
    if a.action == "delete":
        _out(style.save(home, lang, ""))
        return 0
    if a.action == "toggle":
        _out({"off_for": style.set_for(home, a.voice or "", not a.off)})
        return 0
    if a.action == "preview":
        from .narrator.engine import preview_episode

        res = preview_episode(home, None, None, log=lambda *x: print(*x, file=sys.stderr), voice=a.voice)
        _out(res)
        return 0 if res["ok"] else 2
    return 2


def cmd_llm_stdin(home, a, llm_cfg: dict | None = None) -> int:
    """llm-check / llm-models for the app, optionally on unsaved form values."""
    from .narrator.providers import LLMSettings, ProviderError, check, list_models

    try:
        llm = _stdin_json() if a.stdin else dict(llm_cfg or {})
        if isinstance(llm.get("llm"), dict):
            llm = llm["llm"]
        s = LLMSettings.from_config(llm)
    except (ValueError, ProviderError) as e:
        _out({"ok": False, "code": 1, "message": str(e), "models": []})
        return 1
    if a.cmd == "llm-models":
        ok, models, msg = list_models(s)
        _out({"ok": ok, "models": models, "message": msg})
        return 0 if ok else 1
    code, msg = check(s)
    _out({"ok": code == 0, "code": code, "message": msg, "provider": s.provider, "model": s.model, "base_url": s.base_url, "is_cloud": s.is_cloud})
    return code


def cmd_secret(a) -> int:
    from .secrets import SecretStoreError, delete_secret, get_secret, set_secret

    try:
        if a.action == "set":
            raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode()
            set_secret(a.provider, raw.decode("utf-8-sig").strip())
            _out({"ok": True, "stored": True})
        elif a.action == "delete":
            _out({"ok": True, "stored": False, "deleted": delete_secret(a.provider)})
        else:
            _out({"ok": True, "stored": bool(get_secret(a.provider))})
        return 0
    except SecretStoreError as e:
        _out({"ok": False, "message": str(e)})
        return 1


def cmd_cloud_preview(home, cfg) -> int:
    from .narrator.engine import EpisodeError, PromptLog, build_input, cloud_approved, default_voice, episode_number, system_prompt, user_message, load_schema
    from .narrator.providers import LLMSettings, make_provider

    s = LLMSettings.from_config(cfg.llm)
    paths = Paths(home)
    res = {"provider": s.provider, "model": s.model, "base_url": s.base_url, "is_cloud": s.is_cloud, "approved": cloud_approved(paths, s), "date": None, "payload": None, "message": ""}
    if not paths.db.exists():
        res["message"] = "Build a day first: the preview shows the exact data of your newest day."
        _out(res)
        return 0
    con = db.connect(paths.db)
    try:
        row = con.execute("SELECT max(story_date) FROM gold_daily_metrics").fetchone()
        if not row or not row[0]:
            res["message"] = "Build a day first: the preview shows the exact data of your newest day."
            _out(res)
            return 0
        d = row[0]
        voice = default_voice(cfg)
        inp = build_input(con, cfg, d, voice, episode_number(con, d))
    except EpisodeError as e:
        res["message"] = str(e)
        _out(res)
        return 0
    finally:
        con.close()
    system, _ = system_prompt(voice)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user_message(inp)}]
    prov = make_provider(s)
    payload = {"provider": s.provider, "model": s.model, "endpoint": prov.endpoint, "leaves_this_pc": s.is_cloud, "request": prov.request_body(messages, load_schema())}
    p = PromptLog(paths, d, voice).write("preview", payload)
    res.update({"date": d.isoformat(), "payload": payload, "payload_file": str(p)})
    _out(res)
    return 0


def cmd_cloud_approve(home, cfg) -> int:
    from .narrator.engine import record_approval
    from .narrator.providers import LLMSettings

    s = LLMSettings.from_config(cfg.llm)
    paths = Paths(home)
    logs = sorted(paths.prompt_logs.glob("*/*-preview.json")) if paths.prompt_logs.exists() else []
    record_approval(paths, s, logs[-1] if logs else Path("(preview in the app)"))
    _out({"ok": True, "approved": True, "provider": s.provider, "base_url": s.base_url})
    return 0


def cmd_config_check(home, cfg: Config) -> int:
    from .narrator.engine import default_voice
    from .narrator.providers import LLMSettings, ProviderError

    p = Paths(home)
    toml = home / "pipestory.toml"
    print(f"settings file: {toml}" + ("" if toml.exists() else " (not created yet: defaults in use)"))
    print(f"  timezone={cfg.timezone} day_start={cfg.day_start} ({cfg.clock.tz.label()})")
    prof = cfg.profile or {}
    print(f"  profile: name={prof.get('name') or '-'} role={prof.get('role') or '-'} city={prof.get('city') or '-'} weekly_goal={prof.get('weekly_goal') or '-'}")
    print(f"  narrator voice: {default_voice(cfg)}")
    print(f"  stories folder: {p.stories(cfg)}")
    print(f"  work domains: {', '.join(cfg.work_allowlist_domains)}")
    try:
        s = LLMSettings.from_config(cfg.llm)
    except ProviderError as e:
        print(f"problem: {e}")
        return 3
    print(f"  llm: provider={s.provider} model={s.model} base_url={s.base_url or '-'} allow_cloud={str(s.allow_cloud).lower()}")
    print("ok: pipestory.toml is valid" + (f" ({len(cfg.load_warnings)} note(s) above)" if cfg.load_warnings else ""))
    return 0


def cmd_episodes(home, as_json: bool) -> int:
    from .narrator.engine import write_index

    con = db.connect(Paths(home).db)
    try:
        p = write_index(con, Paths(home))
    finally:
        con.close()
    data = json.loads(p.read_text(encoding="utf-8"))
    if as_json:
        sys.stdout.write(json.dumps(data) + "\n")
    else:
        for e in data["episodes"]:
            print(f"  ep{e['episode_no']:<4} {e['story_date']}  {e['voice']:<6} {e['validation_status']:<9} {e['title']}")
        if not data["episodes"]:
            print("no episodes yet")
    return 0


def cmd_simulate(home, a) -> int:
    import os

    from . import simulate as sim

    if a.scenario == "list":
        for name in sim.SCENARIOS:
            print(name)
        return 0
    try:
        d = date.fromisoformat(a.date)
        m = sim.simulate(home, a.scenario, d, a.seed, phone=not a.no_phone)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"simulated {m['scenario']} for {m['story_date']} (seed {m['seed']}): {m['segments']} segments, {m['chrome_visits']} Chrome visits, "
          f"{m['screen_min']} min on screen, {m['first_local']}-{m['last_local']}")
    print(f"  expected beats: {', '.join(m['beats_required'])}" + (f"; never: {', '.join(m['beats_forbidden'])}" if m["beats_forbidden"] else ""))
    print(f"  spool:  {m['spool']}")
    print(f"  chrome: {m['chrome_user_data']}  (build with PIPESTORY_CHROME_USER_DATA set to this folder)")
    if not a.build:
        return 0
    from .run import run

    os.environ["PIPESTORY_CHROME_USER_DATA"] = m["chrome_user_data"]
    code = run(home, d, force=True, chrome_dir=Path(m["chrome_user_data"]), ep_opts={"toast": False})
    con = db.connect(Paths(home).db)
    try:
        probs = sim.check_day(con, m)
    finally:
        con.close()
    for pr in probs:
        print(f"  problem: {pr}")
    print("beats as expected" if not probs else f"{len(probs)} problem(s) with the simulated day")
    return code or (4 if probs else 0)


def cmd_notes(home, a) -> int:
    from . import notes

    cfg = Config.load(home)
    if a.action == "delete":
        ok = notes.delete(home, a.id or "")
        _out({"ok": ok})
        return 0 if ok else 1
    d = resolve_date(a.date, home) if a.date else None
    if a.action == "list":
        d = d or cfg.clock.today()
        if getattr(a, "days", None):
            # 0.9 Notes page: every note of the last N story days, newest day first
            from datetime import timedelta  # noqa: PLC0415

            days = max(1, min(int(a.days), 366))
            out = []
            for i in range(days):
                out.extend(notes.listing(home, cfg, d - timedelta(days=i)))
            _out({"date": d.isoformat(), "days": days, "notes": out})
            return 0
        _out({"date": d.isoformat(), "notes": notes.listing(home, cfg, d)})
        return 0
    if a.action == "add":
        if not d:
            print("error: --date is required", file=sys.stderr)
            return 2
        text = None
        if a.kind == "text":
            raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode()
            text = raw.decode("utf-8-sig")
        try:
            n = notes.add(home, d, a.kind, text=text, audio=a.audio, duration_sec=a.duration, stem=a.stem)
        except notes.NoteError as e:
            _out({"ok": False, "message": str(e)})
            return 2
        _out({"ok": True, "note_id": n["note_id"], "date": d.isoformat()})
        return 0
    if a.action == "transcript":
        v = notes.transcript_view(home, a.id or "")
        _out(v or {"ok": False, "message": "no such note"})
        return 0 if v else 1
    # process: progress lines for the app, JSON summary last
    res = notes.process(home, cfg, d, retime=getattr(a, "retime", None), log=lambda *x: print(*x, file=sys.stderr), progress=lambda e: print("progress " + json.dumps(e), flush=True))
    _out(res)
    return 0 if not res["errors"] else 1


def cmd_todos(home, a) -> int:
    """To-dos from notes (todos.py): list, yesterday (an episode's "Janji kemarin"), add, set, edit, delete."""
    from . import todos

    cfg = Config.load(home)
    try:
        d = resolve_date(a.date, home) if a.date else cfg.clock.today()
        due = date.fromisoformat(a.due) if a.due else None
        if a.action == "list":
            _out({"todos": todos.listing(home, a.status)})
            return 0
        if a.action == "yesterday":
            _out({"date": d.isoformat(), "todos": todos.yesterday(home, d)})
            return 0
        if a.action == "add":
            _out({"ok": True, "todo": todos.add(home, a.text or "", d, due)})
            return 0
        if a.action == "set":
            r = todos.set_status(home, a.id or "", a.status or "")
        elif a.action == "delete":
            r = todos.set_status(home, a.id or "", "dropped")
        else:
            r = todos.edit(home, a.id or "", a.text, due)
    except ValueError as e:
        _out({"ok": False, "message": str(e)})
        return 2
    _out({"ok": bool(r), "todo": r})
    return 0 if r else 1


def cmd_bets(home, a) -> int:
    """Predictions as bets (bets.py): show (yesterday's result + the score), side (agree / disagree / none)."""
    from . import bets, feedback

    cfg = Config.load(home)
    feedback.apply_inbox(home)
    try:
        if a.action == "side":
            _out({"ok": True, **bets.set_side(home, a.date or "", a.side)})
        else:
            d = resolve_date(a.date, home) if a.date else cfg.clock.today()
            _out(bets.show(home, cfg, d))
    except ValueError as e:
        _out({"ok": False, "message": str(e)})
        return 2
    return 0


def cmd_ratings(home, a) -> int:
    """Story rating (ratings.py): get, set (yes / so / no, optional --reasons a,b), summary."""
    from . import feedback, ratings

    cfg = Config.load(home)
    feedback.apply_inbox(home)
    try:
        if a.action == "summary":
            _out(ratings.summary(home, cfg.clock.today()))
        elif a.action == "set":
            why = [x for x in (a.reasons or "").split(",") if x]
            _out({"ok": True, "date": a.date, "rating": ratings.set_rating(home, a.date or "", a.rating, why)})
        else:
            _out({"date": a.date, "rating": ratings.load(home).get(a.date or "")})
    except ValueError as e:
        _out({"ok": False, "message": str(e)})
        return 2
    return 0


def cmd_voice(home, a) -> int:
    from . import notes, whisper

    model = a.model or notes.voice_cfg(Config.load(home))["whisper_model"]
    if a.action == "status":
        _out(whisper.status(home, model if model in whisper.MODELS else whisper.DEFAULT_MODEL))
        return 0
    try:
        st = whisper.setup(home, model, progress=lambda e: print("progress " + json.dumps(e), flush=True))
    except whisper.WhisperError as e:
        _out({"ready": False, "message": str(e)})
        return 1
    _out(st)
    return 0


def cmd_moments(home, a) -> int:
    """Moments of the day (moments.py): build, day, list, get, set (star/discard), add/drop an act. JSON."""
    from . import moments

    if a.action == "build":
        d = resolve_date(a.date or "yesterday", home)
        _out(moments.build_day(home, d, log=lambda *x: print(*x, file=sys.stderr), force=a.force))
    elif a.action == "day":
        d = resolve_date(a.date or "today", home)
        _out({"date": d.isoformat(), "moments": moments.day(home, d, include_discarded=a.all)})
    elif a.action == "list":
        f = resolve_date(a.date_from, home) if a.date_from else None
        t_ = resolve_date(a.date_to, home) if a.date_to else None
        _out({"moments": moments.list_moments(home, f, t_, a.kind or None, a.state or None)})
    elif a.action == "get":
        m = moments.get(home, a.id or "")
        _out({"ok": bool(m), "moment": m})
        return 0 if m else 1
    elif a.action == "set":
        r = moments.set_state(home, a.id or "", a.state[0] if a.state else "")
        _out(r)
        return 0 if r["ok"] else 1
    elif a.action == "meme":
        r = moments.meme(home, a.id or "", regen=a.force, log=lambda *x: print(*x, file=sys.stderr))
        _out(r)
        return 0 if r["ok"] else 1
    elif a.action == "meme-save":
        r = moments.save_meme_png(home, a.id or "", sys.stdin.read())
        _out(r)
        return 0 if r["ok"] else 1
    elif a.action in ("add", "drop"):
        d = resolve_date(a.date or "today", home)
        r = moments.add_from_beat(home, d, a.beat or "") if a.action == "add" else moments.drop_beat(home, d, a.beat or "")
        _out(r)
        return 0 if r["ok"] else 1
    return 0


def cmd_lookback(home, a) -> int:
    from . import lookback as lb

    log = lambda *x: print(*x, file=sys.stderr)  # noqa: E731
    try:
        if a.cmd == "star":
            d = resolve_date(a.date, home)
            res = lb.star(home, d, a.beat, on=not a.off)
            if a.beat:  # a starred act is also a moment the owner picked (moments.py)
                from . import moments

                try:
                    mres = moments.add_from_beat(home, d, a.beat) if not a.off else moments.drop_beat(home, d, a.beat)
                    res["moments"] = mres.get("moments", [])
                except Exception as e:  # noqa: BLE001 - the star itself is saved
                    print(f"moment not updated: {e}", file=sys.stderr)
            _out(res)
        elif a.cmd == "export":
            _out(lb.export(home, resolve_date(a.date_from, home), resolve_date(a.date_to, home), a.format, Path(a.out) if a.out else None))
        elif a.action == "onthisday":
            d = resolve_date(a.date or "today", home)
            _out({"date": d.isoformat(), "episodes": lb.on_this_day(home, d), "stars": lb.stars_for(home, d)})
        elif a.action == "agotoday":
            d = resolve_date(a.date or "today", home)
            _out({"date": d.isoformat(), "ago": lb.ago_today(home, d)})
        elif a.action == "periods":
            _out(lb.periods(home))
        elif a.action in ("shelf", "stars"):
            _out({"shelf": lb.shelf(home)})
        else:
            kind, key = next(((k, v) for k, v in (("week", a.week), ("month", a.month), ("year", a.year)) if v), (None, None))
            if not kind:
                print("error: give --week 2026-W48, --month 2026-11 or --year 2026", file=sys.stderr)
                return 2
            _out(lb.summary(home, kind, key, force=a.force, log=log))
    except ValueError as e:
        _out({"ok": False, "message": str(e)})
        return 2
    return 0


def cmd_search(home, a) -> int:
    """0.17 search over every episode (search.py): JSON, local only."""
    from . import search

    _out(search.search(home, " ".join(a.query), a.limit))
    return 0


def cmd_poster(home, a) -> int:
    """0.25 poster episode: `ensure` (genre + tagline of an older episode, computed on open), `save` (PNG as base64 on stdin)."""
    from . import poster

    if a.action == "ensure":
        _out(poster.ensure(home, a.id))
    else:
        _out(poster.save_png(home, a.id, sys.stdin.read()))
    return 0


def cmd_nudge(home, a) -> int:
    from .nudge import nudge
    from .timeutil import parse_utc

    log = (lambda *x: print(*x, file=sys.stderr)) if a.json else print
    res = nudge(home, parse_utc(a.now) if a.now else None, log=log, toast=not a.no_toast)
    if a.json:
        _out(res)
    else:
        print(f"nudge: {res['action']}" + (f" ({res['date']})" if res.get("date") else ""))
    return 1 if res["action"] == "failed" else 0


def cmd_stats(home, a) -> int:
    """0.11 Stats page: read-only, deterministic, no LLM (stats.py)."""
    from . import stats

    today = date.fromisoformat(a.today) if a.today else None
    d = date.fromisoformat(a.today) if a.today and a.date == "today" else resolve_date(a.date, home)
    try:
        if a.action == "export":
            from . import stats_export

            _out(stats_export.export(home, today=today))
        elif a.action == "app":
            if not a.name:
                raise ValueError("give --name")
            _out(stats.app_history(home, a.name, d, today=today))
        else:
            _out(stats.show(home, a.period, d, today=today))
    except ValueError as e:
        _out({"ok": False, "message": str(e)})
        return 2
    return 0


def cmd_modes(home, a) -> int:
    """M7: episode modes, portfolio decisions and roll-ups, learner reviews (JSON answers)."""
    from . import modes
    from .modes import learner, portfolio

    log = lambda *x: print(*x, file=sys.stderr)  # noqa: E731
    try:
        if a.cmd == "mode":
            d = resolve_date(a.date, home)
            if a.action == "list":
                _out({"date": d.isoformat(), "modes": modes.available(home, d), "all": list(modes.ALL_MODES)})
            elif a.action == "peek":  # read-only: the cached page, or null (never builds, needs no database)
                _out(modes.peek(home, d, a.mode))
            elif a.action == "show":
                _out(modes.show(home, d, a.mode, log=log))
            else:  # build / regenerate
                _out(modes.build_mode(home, d, a.mode, voice=a.voice, force=a.force or a.action == "regenerate", log=log))
        elif a.cmd == "portfolio":
            if a.action == "decide":
                d = resolve_date(a.date, home)
                edits = {}
                if a.stdin:
                    raw = sys.stdin.read().strip()
                    edits = json.loads(raw) if raw else {}
                doc = modes.show(home, d, "portfolio", log=log)
                cand = next((e for e in doc.get("entries", []) if e["candidate_id"] == a.id), None)
                if cand is None:
                    raise ValueError(f"no portfolio candidate {a.id} on {d}")
                res = portfolio.decide(home, d, a.id, a.decision, edits.get("title"), edits.get("summary"), edits.get("skills"), cand)
                from . import db
                from .config import Paths

                con = db.connect(Paths(home).db)
                try:
                    n = portfolio.sync_gold(con, home)
                finally:
                    con.close()
                modes.refresh_file(home, d, "portfolio")
                _out({"ok": True, "entry": res, "confirmed_total": n})
            elif a.action == "list":
                _out({"entries": portfolio.confirmed(home)})
            else:  # rollup
                kind, key = next(((k, v) for k, v in (("week", a.week), ("month", a.month)) if v), (None, None))
                if not kind:
                    print("error: give --week 2026-W48 or --month 2026-11", file=sys.stderr)
                    return 2
                cfg = Config.load(home)
                last = max((e["date"] for e in portfolio.confirmed(home)), default=None)
                voice = modes.voice_of_day(home, cfg, date.fromisoformat(last)) if last else modes.voice_of_day(home, cfg, date.today())
                _out(portfolio.rollup(home, cfg, kind, key, voice, modes.language(cfg), force=a.force, log=log))
        else:  # learner
            on = resolve_date(a.on or a.date or "today", home)
            if a.action == "answer":
                c = learner.answer(home, a.card, a.result, on)
                for m in ("learner",):
                    modes.refresh_file(home, on, m)
                _out({"ok": True, "card": c})
            else:
                _out({"date": on.isoformat(), "due": learner.due(home, on)})
    except (ValueError, modes.ModeError) as e:
        _out({"ok": False, "message": str(e)})
        return 2
    return 0


def cmd_morning(home, a) -> int:
    from .morning import morning
    from .timeutil import parse_utc

    log = (lambda *x: print(*x, file=sys.stderr)) if a.json else print
    now = parse_utc(a.now) if a.now else None
    res = morning(home, now, log=log, toast=not a.no_toast)
    if a.json:
        _out(res)
    else:
        print(f"morning: {res['action']}" + (f" ({res['date']})" if res.get("date") else "") + f"; next check in {res['next_check_sec'] // 60} min")
    return 1 if res["action"] == "failed" else 0


def cmd_reel(home, a) -> int:
    """Story reel (reel.py): status, make (queue a heavy job), render (now, in this process), plan, save. JSON."""
    from . import reel

    d = resolve_date(a.date or "yesterday", home)
    try:
        if a.action == "status":
            _out(reel.status(home, d))
        elif a.action == "make":
            _out(reel.queue(home, d, why="owner"))
        elif a.action == "plan":
            inp = reel.gather(home, d)
            _out({"hash": reel.plan_hash(inp), "plans": {x: reel.make_plan(inp, x) for x in reel.ASPECTS}})
        elif a.action == "render":
            ff = reel.find_ffmpeg(home) or reel.setup_ffmpeg(home, lambda e: print("progress " + json.dumps(e), flush=True))
            _out(reel.build(home, d, ff, aspects=[a.aspect] if a.aspect else None, force=a.force))
        elif a.action == "save":
            r = reel.save(home, d, a.aspect or "9x16")
            _out(r)
            return 0 if r["ok"] else 1
    except reel.ReelError as e:
        _out({"ok": False, "message": str(e)})
        return 1
    return 0


def cmd_heavy(home, a) -> int:
    from . import heavy

    act = a.action
    if act == "tick":
        heavy.tick(home)
    elif act == "add":
        from . import i18n

        heavy.enqueue(home, a.kind, json.loads(a.params or "{}"), a.label or (i18n.t("cli.heavy.noop") if a.kind == "noop" else a.kind))
    elif act in ("pause", "resume"):
        heavy.set_paused(home, a.id or "", act == "pause")
    elif act in ("pause-all", "resume-all"):
        heavy.pause_all(home, act == "pause-all")
    elif act == "remove":
        heavy.remove(home, a.id or "")
    elif act == "config":
        heavy.configure(home, a.when, a.idle_minutes)
    _out(heavy.view(home))  # every action answers with the list
    return 0


def _utf8_streams() -> None:
    """Never crash on printing: Windows PowerShell 5.1 captures our output with a
    legacy code page. Pipes get UTF-8; anything unencodable is replaced."""
    for st in (sys.stdout, sys.stderr):
        try:
            if not st.isatty():
                st.reconfigure(encoding="utf-8", errors="replace")
            else:
                st.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def log_crash(home, argv) -> str:
    """Full traceback to logs/pipeline.log; returns where it went."""
    import traceback
    from datetime import datetime

    from .logs import rotate, safe_argv

    # the command and option names only: what the owner typed (a search) stays out of the file
    text = f"--- {datetime.now().isoformat(timespec='seconds')} pipestory {__version__} {safe_argv(argv if argv is not None else sys.argv[1:])}\n{traceback.format_exc()}\n"
    for d in ([home / "logs"] if home else []) + [Path.home()]:
        try:
            d.mkdir(parents=True, exist_ok=True)
            p = d / "pipeline.log"
            rotate(p)
            with p.open("a", encoding="utf-8") as f:
                f.write(text)
            return str(p)
        except OSError:
            continue
    return "(could not write a log file)"


def cmd_myphotos(home: Path, a, d) -> int:
    """0.13: the owner's own pictures (pipestory/myphotos.py). JSON answers; errors
    carry an i18n key in `error` for the app to translate."""
    from . import myphotos

    cfg = Config.load(home)
    try:
        if a.action == "mine":
            _out(myphotos.listing(home, cfg, d, not a.no_suggestions))
        elif a.action == "add":
            if a.gamebar:
                p = myphotos.add_gamebar(home, cfg, d, a.gamebar, a.beat)
            else:
                import base64
                import binascii

                try:
                    raw = base64.b64decode(sys.stdin.read().strip(), validate=True)
                except (binascii.Error, ValueError):
                    raise myphotos.PhotoError("ui.photos.err_not_picture") from None
                p = myphotos.add(home, cfg, d, raw, a.source, a.mtime, a.beat)
            _out({"ok": True, "photo": p})
        elif a.action == "caption":
            p = myphotos.set_caption(home, d, a.id or "", sys.stdin.read())
            _out({"ok": p is not None, **({"photo": p} if p else {"error": "ui.photos.err_gone"})})
        elif a.action == "move":
            p = myphotos.move(home, d, a.id or "", a.beat)
            _out({"ok": p is not None, **({"photo": p} if p else {"error": "ui.photos.err_gone"})})
        elif a.action == "delete":
            ok = myphotos.remove(home, d, a.id or "")
            _out({"ok": ok, **({} if ok else {"error": "ui.photos.err_gone"})})
        else:
            myphotos.dismiss(home, d, a.gamebar or "")
            _out({"ok": True})
    except myphotos.PhotoError as e:
        _out({"ok": False, "error": str(e)})
        return 2
    return 0


def cmd_storage(home: Path, a) -> int:
    from . import storage

    if a.action == "info":
        _out(storage.info(home))
        return 0
    try:
        if a.action == "delete-old":
            _out(storage.delete_old(home))
            return 0
        if not a.to:
            raise storage.MoveError("move needs --to FOLDER")

        def progress(pct: int, step: str) -> None:
            print(json.dumps({"progress": pct, "step": step}), flush=True)

        _out(storage.move(home, Path(a.to).expanduser(), progress))
        return 0
    except storage.MoveError as e:
        _out({"ok": False, "error": str(e)})
        return 2


def main(argv: list[str] | None = None) -> int:
    """Every command: no Python traceback for the owner. Known problems are
    explained in one or two sentences; anything else is logged in full."""
    _utf8_streams()
    home = None
    try:
        home = data_home()
        return _main(argv, home)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 130
    except DataFolderMissing as e:
        print(t("cli.storage.missing", path=str(e.path)), file=sys.stderr)
        return 4
    except ConfigError as e:
        print(f"Settings problem: {e}", file=sys.stderr)
        print(f"Fix pipestory.toml in {home} (or delete it to use the defaults) and try again.", file=sys.stderr)
        return 3
    except Exception as e:  # noqa: BLE001 - last line of defence
        where = log_crash(home, argv)
        print(f"PipeStory hit an unexpected problem: {type(e).__name__}: {e}", file=sys.stderr)
        print(f"The technical details are in {where}. Please send that file back with what you were doing.", file=sys.stderr)
        return 1


def _main(argv: list[str] | None, home) -> int:
    p = argparse.ArgumentParser(prog="pipestory", description="PipeStory pipeline (M2)")
    p.add_argument("--version", action="version", version=f"pipestory {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="build bronze -> silver -> gold for one story day")
    r.add_argument("--date", required=True, help="YYYY-MM-DD, today or yesterday")
    r.add_argument("--force", action="store_true", help="rebuild even if the day is already built")
    r.add_argument("--no-episode", action="store_true", help="build the data only, no episode")
    _episode_args(r)
    e = sub.add_parser("episode", help="(re)generate only the episode for one story day")
    e.add_argument("--date", required=True)
    e.add_argument("--force", action="store_true", help="regenerate even if an episode for this voice is up to date")
    e.add_argument("--part", type=int, help="the day's episode number (2 and up: an on-demand episode); default: the day's episode")
    e.add_argument("--json", action="store_true", help="print the episode JSON to stdout (logs go to stderr)")
    e.add_argument("--depth", choices=["standard", "deep"], default="standard", help="deep = the longer \"Go deeper\" cut (~10 min read; quiet days stay short)")
    _episode_args(e)
    cf = sub.add_parser("config", help="check, show, save (JSON on stdin) or reset pipestory.toml")
    cf.add_argument("action", choices=["check", "show", "save", "reset"])
    cf.add_argument("--json", action="store_true")
    lc = sub.add_parser("llm-check", help="check that the configured LLM is reachable (sends no episode data)")
    lc.add_argument("--json", action="store_true")
    lc.add_argument("--stdin", action="store_true", help="read [llm] settings to test as JSON from stdin (unsaved form values)")
    lm = sub.add_parser("llm-models", help="list the models the configured LLM endpoint offers")
    lm.add_argument("--stdin", action="store_true")
    hc = sub.add_parser("health", help="checks for the app's Health page (JSON)")
    hc.add_argument("--json", action="store_true")
    cp = sub.add_parser("cloud-preview", help="build (not send) the exact cloud payload for the newest built day")
    cp.add_argument("--json", action="store_true")
    sub.add_parser("cloud-approve", help="approve sending payloads to the configured cloud LLM")
    sc = sub.add_parser("secret", help="store the LLM API key in Windows Credential Manager (key on stdin)")
    sc.add_argument("action", choices=["set", "delete", "status"])
    sc.add_argument("--provider", required=True, choices=["openai_compatible", "anthropic"])
    ls = sub.add_parser("episodes", help="list episodes (and refresh episodes/index.json)")
    ls.add_argument("--json", action="store_true")
    rp = sub.add_parser("report", help="write (and open) the HTML report for one story day")
    rp.add_argument("--date", required=True)
    rp.add_argument("--no-open", action="store_true", help="do not open the report in a browser")
    o = sub.add_parser("ops", help="print pipeline steps, data-quality checks and row counts for one day")
    o.add_argument("--date", required=True)
    nt = sub.add_parser("notes", help="voice and text notes: add (text on stdin), list, process (transcribe + insights), delete, transcript (words + paragraphs of one note)")
    nt.add_argument("action", choices=["add", "list", "process", "delete", "transcript"])
    nt.add_argument("--date", help="story date (YYYY-MM-DD, today, yesterday)")
    nt.add_argument("--kind", choices=["voice", "text"], default="text")
    nt.add_argument("--stem", help="voice: the note-<...> name the app gave the audio file")
    nt.add_argument("--audio", help="voice: audio file name in media/<date>/")
    nt.add_argument("--duration", type=int, help="voice: seconds")
    nt.add_argument("--id", help="delete / transcript: note_id")
    nt.add_argument("--retime", help="process: note_id of an older voice note to transcribe again for word timing")
    nt.add_argument("--json", action="store_true")
    nt.add_argument("--days", type=int, help="list: every note of the last N story days (the Notes page)")
    td = sub.add_parser("todos", help="to-dos from your notes: list, yesterday (Janji kemarin), add, set (done/open), edit, delete (JSON)")
    td.add_argument("action", choices=["list", "yesterday", "add", "set", "edit", "delete"])
    td.add_argument("--date", help="yesterday: the episode day; add: the day it was made (default today)")
    td.add_argument("--id")
    td.add_argument("--text")
    td.add_argument("--due", help="add / edit: due day YYYY-MM-DD (default: the next story day)")
    td.add_argument("--status", help="list: only open/done; set: open, done or dropped")
    bt = sub.add_parser("bets", help="predictions as bets: show (yesterday's result + score), side (agree / disagree / none) (JSON)")
    bt.add_argument("action", choices=["show", "side"])
    bt.add_argument("--date", help="show: the episode day; side: the day whose prediction it is")
    bt.add_argument("--side", help="side: agree, disagree or none")
    rt = sub.add_parser("ratings", help="'Kerasa kayak hari gua?': get, set (yes/so/no/none), summary (JSON)")
    rt.add_argument("action", choices=["get", "set", "summary"])
    rt.add_argument("--date")
    rt.add_argument("--rating", help="set: yes, so, no or none")
    rt.add_argument("--reasons", help="set: comma list of too_long, wrong_fact, not_funny, too_shallow, other")
    sg = sub.add_parser("storage", help="the data folder: info (sizes, retention), move --to FOLDER (progress lines), delete-old")
    sg.add_argument("action", choices=["info", "move", "delete-old"])
    sg.add_argument("--to", help="move: the new data folder (must be empty or new)")
    vo = sub.add_parser("voice", help="the local speech model: status, or setup (download whisper.cpp + model, progress lines)")
    vo.add_argument("action", choices=["status", "setup"])
    vo.add_argument("--model", help="tiny, base or small (default: [voice] whisper_model)")
    ss = sub.add_parser("screenshots", help="turn screenshots on or off (the tray), or show the setting")
    ss.add_argument("action", choices=["on", "off", "status"])
    ph = sub.add_parser("photos", help="screenshots of a day: list, remove one (Remove photo); the owner's own pictures (mine, add, caption, move, delete, dismiss)")
    ph.add_argument("action", choices=["list", "remove", "mine", "add", "caption", "move", "delete", "dismiss"])
    ph.add_argument("--date", required=True)
    ph.add_argument("--shot", help="remove: shot_id")
    ph.add_argument("--id", help="caption/move/delete: photo_id of one of the owner's pictures")
    ph.add_argument("--beat", help="add/move: put the picture next to this act (beat_id); move without it: back to by-time")
    ph.add_argument("--source", default="file", help="add: file, drop or paste (the picture's bytes come base64-encoded on stdin)")
    ph.add_argument("--mtime", type=float, help="add: the file's time (seconds since 1970) when the picture has no EXIF time")
    ph.add_argument("--gamebar", help="add/dismiss: the name of a suggested Xbox Game Bar capture")
    ph.add_argument("--no-suggestions", action="store_true", help="mine: skip the Game Bar folder")
    lb = sub.add_parser("lookback", help="looking back: onthisday, periods, summary (week/month/year), shelf")
    lb.add_argument("action", choices=["onthisday", "agotoday", "periods", "summary", "shelf", "stars"])
    lb.add_argument("--date")
    lb.add_argument("--week")
    lb.add_argument("--month")
    lb.add_argument("--year")
    lb.add_argument("--force", action="store_true")
    st = sub.add_parser("star", help="star (or --off: unstar) an episode or one act (--beat) for the proud-moments shelf")
    st.add_argument("--date", required=True)
    st.add_argument("--beat")
    st.add_argument("--off", action="store_true")
    mo_ = sub.add_parser("moments", help="moments of the day: build, day, list (--from/--to/--kind/--state), get --id, set --id --state, add/drop --beat (JSON)")
    mo_.add_argument("action", choices=["build", "day", "list", "get", "set", "add", "drop", "meme", "meme-save"])
    mo_.add_argument("--date")
    mo_.add_argument("--from", dest="date_from")
    mo_.add_argument("--to", dest="date_to")
    mo_.add_argument("--kind", action="append", help="best, funny, comeback, late_night, gaming, learned, starred (repeatable)")
    mo_.add_argument("--state", action="append", help="auto, starred, discarded (set: the new state)")
    mo_.add_argument("--id")
    mo_.add_argument("--beat")
    mo_.add_argument("--all", action="store_true", help="day: include discarded moments")
    mo_.add_argument("--force", action="store_true", help="build: write the words again; meme: new words")
    ex = sub.add_parser("export", help="export a date range as a PDF book or a Markdown/JSON archive")
    ex.add_argument("--from", dest="date_from", required=True)
    ex.add_argument("--to", dest="date_to", required=True)
    ex.add_argument("--format", choices=["pdf", "md", "json"], default="pdf")
    ex.add_argument("--out", help="folder (default: <data folder>/exports)")
    md = sub.add_parser("mode", help="episode modes (data, portfolio, learner, balance): show (built on first open), build, regenerate, list")
    md.add_argument("action", choices=["show", "peek", "build", "regenerate", "list"])
    md.add_argument("--date", required=True)
    md.add_argument("--mode", default="data", choices=["story", "data", "portfolio", "learner", "balance"])
    md.add_argument("--voice", help="default: the voice of the day's story")
    md.add_argument("--force", action="store_true")
    md.add_argument("--json", action="store_true", help="(answers are always JSON)")
    pf = sub.add_parser("portfolio", help="portfolio: decide (confirm/reject/undo a candidate), list confirmed entries, rollup a week/month")
    pf.add_argument("action", choices=["decide", "list", "rollup"])
    pf.add_argument("--date")
    pf.add_argument("--id", help="decide: the candidate id")
    pf.add_argument("--decision", choices=["confirm", "reject", "undo"], default="confirm")
    pf.add_argument("--stdin", action="store_true", help='decide: edits as JSON on stdin {"title", "summary", "skills"}')
    pf.add_argument("--week")
    pf.add_argument("--month")
    pf.add_argument("--force", action="store_true")
    ln = sub.add_parser("learner", help="review questions: due (on a story day), answer one (remembered/forgot/skip)")
    ln.add_argument("action", choices=["due", "answer"])
    ln.add_argument("--date")
    ln.add_argument("--on", help="the story day the answer is given on (default: --date or today)")
    ln.add_argument("--card")
    ln.add_argument("--result", choices=["remembered", "forgot", "skip"])
    ne = sub.add_parser("new-episode", help="build an episode of today since the last one (the Home button); JSON answer")
    ne.add_argument("--json", action="store_true")
    ne.add_argument("--now", help="pretend it is this UTC time (tests), e.g. 2026-11-28T09:00:00Z")
    _episode_args(ne)
    mo = sub.add_parser("morning", help="the morning trigger: build yesterday's episode if it is due and missing (JSON with --json)")
    mo.add_argument("--json", action="store_true")
    mo.add_argument("--now", help="pretend it is this UTC time (tests), e.g. 2026-11-28T02:00:00Z")
    mo.add_argument("--no-toast", action="store_true")
    rl = sub.add_parser("reel", help="story reel of a day (30-60 s MP4, 9:16 + 16:9): status, make (queue it), render (now), plan, save (JSON)")
    rl.add_argument("action", choices=["status", "make", "render", "plan", "save"])
    rl.add_argument("--date")
    rl.add_argument("--aspect", choices=["9x16", "16x9"])
    rl.add_argument("--force", action="store_true", help="render: even when it is up to date")
    rl.add_argument("--json", action="store_true")
    hv = sub.add_parser("heavy", help="heavy background jobs (low priority, only when idle or plugged in): list, tick, add, pause, resume, pause-all, resume-all, remove, config (JSON)")
    hv.add_argument("action", choices=["list", "tick", "add", "pause", "resume", "pause-all", "resume-all", "remove", "config"])
    hv.add_argument("--id", help="the job (pause, resume, remove)")
    hv.add_argument("--kind", default="noop", help="add: the job kind")
    hv.add_argument("--label", default="", help="add: the name shown in the list")
    hv.add_argument("--params", default="{}", help="add: JSON parameters of the job")
    hv.add_argument("--when", choices=["idle_or_ac", "idle", "ac", "always"], help="config: when jobs may run")
    hv.add_argument("--idle-minutes", type=int, help="config: minutes without input that count as idle")
    hv.add_argument("--json", action="store_true")
    bs = sub.add_parser("build-status", help="did the last morning build fail? (JSON; Home shows a \"Try again\" button)")
    bs.add_argument("--json", action="store_true")
    nu = sub.add_parser("nudge", help="the daily 'your story for today is ready' notification: build today's episode if needed, notify once (JSON with --json)")
    nu.add_argument("--json", action="store_true")
    nu.add_argument("--now", help="pretend it is this UTC time (tests)")
    nu.add_argument("--no-toast", action="store_true")
    sub.add_parser("resume", help="the 'pick up where you left off' card: the last hour of the last active day (JSON, local only)")
    se = sub.add_parser("search", help="search all episodes: title, story, apps, photo captions, notes and transcripts (JSON)")
    se.add_argument("query", nargs="+")
    se.add_argument("--limit", type=int, default=30)
    po = sub.add_parser("poster", help="poster episode: ensure (genre of an older episode, JSON), save (PNG as base64 on stdin -> exports/posters)")
    po.add_argument("action", choices=["ensure", "save"])
    po.add_argument("--id", required=True, help="episode id: YYYY-MM-DD or YYYY-MM-DD-pN")
    so = sub.add_parser("soul", help="your own storytellers: list, show, save (JSON on stdin), delete, duplicate, import, export, preview (JSON on stdin)")
    so.add_argument("action", choices=["list", "show", "save", "delete", "duplicate", "import", "export", "preview"])
    so.add_argument("--slug", help="the storyteller's file name (show, save over, delete, duplicate, export)")
    so.add_argument("--path", help="import/export: the .md file")
    so.add_argument("--date", help="preview: the day to rewrite (default: the newest day with an episode)")
    sub.add_parser("languages", help="the languages PipeStory speaks (JSON)")
    pk = sub.add_parser("pick", help="Settings pickers: apps and websites to choose from (recorded, installed, phone; JSON, local only)")
    pk.add_argument("action", choices=["sources"])
    pk.add_argument("--today", default=None, help="the story day the last 90 days end on (tests)")
    pk.add_argument("--no-installed", action="store_true", help="leave out the programs installed on this PC")
    pk.add_argument("--no-icons", action="store_true", help="no icons for installed programs")
    sa = sub.add_parser("stats", help="Stats page: screen time of a day/week/month (PC + phone) with a written summary, or one app's history (JSON, local only)")
    sa.add_argument("action", choices=["show", "app", "export"], help="export: write the recent pages for the paired phone")
    sa.add_argument("--period", choices=["day", "week", "month"], default="day")
    sa.add_argument("--date", default="today", help="YYYY-MM-DD, today or yesterday (any day inside the week or month)")
    sa.add_argument("--name", help="app: the app's name as the Stats page shows it")
    sa.add_argument("--today", default=None, help="the story day that counts as today (tests)")
    sy = sub.add_parser("style", help="Write like me: show, save (text on stdin), delete, transcripts (recent notes), preview (an episode in your style)")
    sy.add_argument("action", choices=["show", "save", "delete", "transcripts", "preview", "toggle"])
    sy.add_argument("--off", action="store_true", help="toggle: this storyteller does not borrow your style")
    sy.add_argument("--lang", help="language of the sample (default: the story language)")
    sy.add_argument("--voice", help="preview: roast, coach, noir or a storyteller (default: the default voice)")
    sm = sub.add_parser("simulate", help="write a simulated day (spool + Chrome history) into PIPESTORY_HOME for self-tests")
    sm.add_argument("--scenario", required=True, help="scenario name, or 'list'")
    sm.add_argument("--date", default="2026-11-27", help="YYYY-MM-DD story date (default 2026-11-27)")
    sm.add_argument("--seed", type=int, default=1)
    sm.add_argument("--build", action="store_true", help="also build the day (pipeline + episode) and check its beats")
    sm.add_argument("--no-phone", action="store_true", help="PC part only: the phone sessions come from a real phone (Android emulator test)")
    a = p.parse_args(argv)
    if a.cmd == "simulate":
        return cmd_simulate(home, a)
    if a.cmd == "config" and a.action in ("show", "save", "reset"):
        return cmd_config_json(home, a.action)
    if a.cmd == "secret":
        return cmd_secret(a)
    if a.cmd == "morning":
        return cmd_morning(home, a)
    if a.cmd == "nudge":
        return cmd_nudge(home, a)
    if a.cmd == "heavy":
        return cmd_heavy(home, a)
    if a.cmd == "reel":
        return cmd_reel(home, a)
    if a.cmd == "build-status":
        from . import buildfail

        f = buildfail.read(home)
        _out({"failure": f and f | {"why": buildfail.plain(str(f.get("reason") or ""), template=bool(f.get("template")))}})
        return 0
    if a.cmd == "resume":
        from . import resume

        _out(resume.build(home))
        return 0
    if a.cmd == "search":
        return cmd_search(home, a)
    if a.cmd == "poster":
        return cmd_poster(home, a)
    if a.cmd == "soul":
        return cmd_soul(home, a)
    if a.cmd == "style":
        return cmd_style(home, a)
    if a.cmd == "languages":
        from . import i18n

        _out({"languages": i18n.languages(), "system": i18n.system_language(), "app": i18n.ui_lang()})
        return 0
    if a.cmd == "pick":
        from . import pick

        _out(pick.sources(home, date.fromisoformat(a.today) if a.today else None, installed=not a.no_installed, icons=not a.no_icons))
        return 0
    if a.cmd == "notes":
        return cmd_notes(home, a)
    if a.cmd == "todos":
        return cmd_todos(home, a)
    if a.cmd == "bets":
        return cmd_bets(home, a)
    if a.cmd == "ratings":
        return cmd_ratings(home, a)
    if a.cmd == "stats":
        return cmd_stats(home, a)
    if a.cmd in ("lookback", "star", "export"):
        return cmd_lookback(home, a)
    if a.cmd == "moments":
        return cmd_moments(home, a)
    if a.cmd in ("mode", "portfolio", "learner"):
        return cmd_modes(home, a)
    if a.cmd == "screenshots":
        from . import photos, settings

        if a.action == "status":
            _out(photos.shot_cfg(Config.load(home)))
            return 0
        res = settings.set_screenshots(home, a.action == "on")
        _out(res)
        return 0 if res["ok"] else 2
    if a.cmd == "photos":
        from . import photos

        d = resolve_date(a.date, home)
        if a.action == "remove":
            _out(photos.remove_and_patch(home, d, a.shot or ""))
            return 0
        if a.action in ("mine", "add", "caption", "move", "delete", "dismiss"):
            return cmd_myphotos(home, a, d)
        _out({"date": d.isoformat(), "shots": [{k: s.get(k) for k in ("shot_id", "captured_utc", "app_key", "trigger", "image", "ocr_redactions")} for s in photos.scan(home, d)]})
        return 0
    if a.cmd == "voice":
        return cmd_voice(home, a)
    if a.cmd == "storage":
        return cmd_storage(home, a)
    if a.cmd == "health":
        from .settings import health

        _out(health(home))
        return 0
    if a.cmd in ("llm-check", "llm-models") and getattr(a, "stdin", False):
        return cmd_llm_stdin(home, a)
    cfg = Config.load(home)  # a settings problem stops here with a plain message
    for w in cfg.load_warnings:
        print(f"note: {w}", file=sys.stderr)
    if a.cmd == "config":
        return cmd_config_check(home, cfg)
    if a.cmd == "episodes":
        return cmd_episodes(home, a.json)
    if a.cmd == "new-episode":
        return cmd_new_episode(home, a)
    if a.cmd == "llm-models":
        return cmd_llm_stdin(home, a, cfg.llm)
    if a.cmd == "cloud-preview":
        return cmd_cloud_preview(home, cfg)
    if a.cmd == "cloud-approve":
        return cmd_cloud_approve(home, cfg)
    if a.cmd == "llm-check" and a.json:
        return cmd_llm_stdin(home, a, cfg.llm)
    if a.cmd == "llm-check":
        from .narrator.providers import LLMSettings, ProviderError, check

        try:
            s = LLMSettings.from_config(cfg.llm)
        except ProviderError as e:
            print(f"llm: {e}")
            return 1
        code, msg = check(s)
        where = "leaves this PC" if s.is_cloud else "local"
        print(f"llm: provider={s.provider} model={s.model} base_url={s.base_url or '-'} ({where}, allow_cloud={str(s.allow_cloud).lower()})")
        print(("ok: " if code == 0 else "problem: ") + msg)
        return code
    d = resolve_date(a.date, home)
    if a.cmd == "run":
        from .run import run

        opts = {"voice": a.voice, "toast": not a.no_toast, "approve_cloud": a.approve_cloud}
        return run(home, d, force=a.force, episode=not a.no_episode, ep_opts=opts)
    if a.cmd == "episode":
        return cmd_episode(home, d, a)
    if a.cmd == "report":
        from .report import write_report

        out = write_report(home, d, open_it=not a.no_open)
        print(f"report written: {out}")
        return 0
    if a.cmd == "ops":
        return cmd_ops(home, d)
    return 2


if __name__ == "__main__":
    sys.exit(main())
