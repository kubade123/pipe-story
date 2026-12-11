"""I3: one runner for heavy background jobs (the story-reel renderer, clips, cloud backup).

A heavy job is a row in `heavy_jobs.json` in the data folder: a `kind`, a few `params`
and a state (queued / running / paused / done / failed). The app calls `pipestory heavy
tick` about once a minute; a tick runs the next queued job, but only when

* the owner has not paused all heavy jobs and PipeStory's privacy pause is off, and
* the PC is idle (no keyboard or mouse for `idle_minutes`) or on AC power
  (`when`: idle_or_ac (default) | idle | ac | always).

Everything a job starts runs at low priority: the tick lowers its own priority class
(Windows BELOW_NORMAL; `nice` elsewhere) and `Ctl.run_low` starts child processes (ffmpeg)
the same way. A job checks `ctl.should_stop()` between steps; when the owner pauses it, the
gate closes or the PC gets busy, `run_low` ends the child and the job goes back to its
state (paused / queued) and starts over on the next tick.

Plugging in a new kind (reel.py does this for the story reel):

    @heavy.register("reel")
    def reel(job, ctl):
        ctl.progress(10, "encoding")
        ctl.run_low(["ffmpeg", "-i", ...])        # low priority, stops when asked to
        ctl.progress(100)

then `heavy.enqueue(home, "reel", {"date": "2026-11-27"}, label="Story reel")`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

FILE = "heavy_jobs.json"
WHEN = ("idle_or_ac", "idle", "ac", "always")
DEFAULTS = {"when": "idle_or_ac", "idle_minutes": 5}
BELOW_NORMAL = 0x00004000  # Windows priority classes (creationflags)
IDLE_CLASS = 0x00000040
KEEP_DONE = 20  # finished jobs kept in the list


class Interrupted(Exception):
    """The job was asked to stop (paused, gate closed); it is put back and starts over."""


HANDLERS: dict = {}


def register(kind: str):
    def deco(fn):
        HANDLERS[kind] = fn
        return fn

    return deco


# ------------------------------------------------------------------ state --


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _path(home: Path) -> Path:
    return Path(home) / FILE


def load(home: Path) -> dict:
    try:
        d = json.loads(_path(home).read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError
    except (OSError, ValueError):
        d = {}
    d.setdefault("paused_all", False)
    d["settings"] = {**DEFAULTS, **(d.get("settings") or {})}
    d["jobs"] = [j for j in d.get("jobs") or [] if isinstance(j, dict) and j.get("id")]
    return d


def _save(home: Path, d: dict) -> None:
    p = _path(home)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    os.replace(tmp, p)


class _Lock:
    """A lock folder, so the app's pause click and a running tick never overwrite each other."""

    def __init__(self, home: Path):
        self.p = Path(home) / (FILE + ".lock")

    def __enter__(self):
        for _ in range(100):
            try:
                self.p.mkdir()
                return self
            except FileExistsError:
                try:
                    if time.time() - self.p.stat().st_mtime > 10:  # a crashed holder
                        self.p.rmdir()
                except OSError:
                    pass
                time.sleep(0.05)
        return self  # never block the owner's click for long

    def __exit__(self, *a):
        try:
            self.p.rmdir()
        except OSError:
            pass


def update(home: Path, fn) -> dict:
    """Read-modify-write the state under the lock. `fn(state)` edits it in place."""
    with _Lock(home):
        d = load(home)
        fn(d)
        done = [j for j in d["jobs"] if j["state"] in ("done", "failed")]
        for j in done[:-KEEP_DONE]:
            d["jobs"].remove(j)
        _save(home, d)
        return d


def _job(d: dict, jid: str) -> dict | None:
    return next((j for j in d["jobs"] if j["id"] == jid), None)


# -------------------------------------------------------------------- api --


def enqueue(home: Path, kind: str, params: dict | None = None, label: str = "") -> dict:
    job = {"id": uuid.uuid4().hex[:10], "kind": kind, "label": label or kind, "params": params or {}, "state": "queued", "pct": None, "step": "", "error": "", "created": _now(), "updated": _now()}
    update(home, lambda d: d["jobs"].append(job))
    return job


def set_paused(home: Path, jid: str, paused: bool) -> dict:
    def f(d):
        j = _job(d, jid)
        if j and j["state"] in ("queued", "paused", "running"):
            j["state"] = "paused" if paused else "queued"
            j["updated"] = _now()

    return update(home, f)


def pause_all(home: Path, paused: bool) -> dict:
    return update(home, lambda d: d.__setitem__("paused_all", bool(paused)))


def remove(home: Path, jid: str) -> dict:
    def f(d):
        d["jobs"] = [j for j in d["jobs"] if j["id"] != jid or j["state"] == "running"]

    return update(home, f)


def configure(home: Path, when: str | None = None, idle_minutes: int | None = None) -> dict:
    def f(d):
        if when in WHEN:
            d["settings"]["when"] = when
        if idle_minutes is not None and 0 <= int(idle_minutes) <= 24 * 60:
            d["settings"]["idle_minutes"] = int(idle_minutes)

    return update(home, f)


def view(home: Path, idle=None, ac=None) -> dict:
    """What the Jobs list shows: the state plus why nothing is running right now."""
    d = load(home)
    ok, why = gate(home, d, (idle or system_idle_seconds)(), (ac or on_ac_power)())
    d["blocked"] = "" if ok else why
    return d


# ------------------------------------------------------------------- gate --


def system_idle_seconds() -> float | None:
    """Seconds since the last keyboard or mouse input; None where we cannot tell."""
    if sys.platform != "win32":
        return None
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    return max(0, (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0


def on_ac_power() -> bool | None:
    """True when plugged in (or a desktop PC with no battery); None where we cannot tell."""
    if sys.platform != "win32":
        return None
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

    st = STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return None
    if st.ACLineStatus == 255:
        return None
    return st.ACLineStatus == 1 or st.BatteryFlag == 128  # 128: no battery


def privacy_paused(home: Path, now: datetime | None = None) -> bool:
    """PipeStory's own pause (Health > Tracking) is on: heavy jobs wait too."""
    from . import pause  # noqa: PLC0415

    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    if pause.inside(now, pause.windows(home, "pc")):
        return True
    return pause.pause_file_window(home, None, now) is not None


def gate(home: Path, d: dict, idle_s: float | None, ac: bool | None, now: datetime | None = None) -> tuple[bool, str]:
    """May a heavy job run right now? -> (yes, plain reason when not)."""
    from . import i18n  # noqa: PLC0415

    if d.get("paused_all"):
        return False, i18n.t("cli.heavy.wait_paused")
    if privacy_paused(home, now):
        return False, i18n.t("cli.heavy.wait_privacy")
    s = d["settings"]
    when = s["when"] if s["when"] in WHEN else DEFAULTS["when"]
    if when == "always":
        return True, ""
    # a probe that cannot tell (not Windows) must not block the jobs forever
    idle_ok = idle_s is None or idle_s >= 60 * int(s["idle_minutes"])
    ac_ok = ac is None or ac
    ok = {"idle": idle_ok, "ac": ac_ok, "idle_or_ac": idle_ok or ac_ok}[when]
    return ok, "" if ok else i18n.t("cli.heavy.wait_busy")


# --------------------------------------------------------------- priority --


def low_priority_flags() -> int:
    """`creationflags` for subprocess: below-normal priority, no console window."""
    return (BELOW_NORMAL | 0x08000000) if sys.platform == "win32" else 0


def lower_own_priority() -> None:
    try:
        if sys.platform == "win32":
            import ctypes  # noqa: PLC0415

            k = ctypes.windll.kernel32
            k.SetPriorityClass(k.GetCurrentProcess(), BELOW_NORMAL)
        else:
            os.nice(10)
    except (OSError, AttributeError):
        pass


# ----------------------------------------------------------------- runner --


@dataclass
class Ctl:
    home: Path
    jid: str
    stop_check: object  # () -> str: "" or the reason to stop

    def progress(self, pct: float | None = None, step: str = "") -> None:
        def f(d):
            j = _job(d, self.jid)
            if j:
                if pct is not None:
                    j["pct"] = max(0, min(100, round(float(pct), 1)))
                if step:
                    j["step"] = step
                j["updated"] = _now()

        update(self.home, f)

    def should_stop(self) -> str:
        return self.stop_check()

    def check(self) -> None:
        """Call between steps: raises Interrupted when the job must give way."""
        why = self.should_stop()
        if why:
            raise Interrupted(why)

    def run_low(self, cmd: list[str], poll: float = 0.5, on_poll=None, **kw) -> int:
        """Run a child process (ffmpeg...) at low priority; ends it when told to stop.
        `on_poll()` is called between checks (e.g. to report the child's progress)."""
        proc = subprocess.Popen(cmd, creationflags=low_priority_flags(), stdin=subprocess.DEVNULL, **kw)
        if sys.platform != "win32":
            try:
                os.setpriority(os.PRIO_PROCESS, proc.pid, 10)
            except (OSError, AttributeError):
                pass
        try:
            while True:
                try:
                    return proc.wait(timeout=poll)
                except subprocess.TimeoutExpired:
                    if on_poll:
                        on_poll()
                    why = self.should_stop()
                    if why:
                        proc.kill()
                        proc.wait()
                        raise Interrupted(why) from None
        finally:
            if proc.poll() is None:
                proc.kill()


def tick(home: Path, idle=None, ac=None, now: datetime | None = None) -> dict:
    """Run the next queued job if the gate is open. `idle` and `ac` are the probes
    (functions; tests pass fakes). -> {"ran": id|None, "state": ..., "blocked": why}"""
    from . import i18n  # noqa: PLC0415

    idle, ac = idle or system_idle_seconds, ac or on_ac_power
    d = load(home)
    ok, why = gate(home, d, idle(), ac(), now)
    nxt = next((j for j in d["jobs"] if j["state"] == "queued"), None)
    if not nxt:
        return {"ran": None, "blocked": ""}
    if not ok:
        return {"ran": None, "blocked": why}
    jid = nxt["id"]
    claimed: list = []

    def claim(s):
        j = _job(s, jid)
        if j and j["state"] == "queued":
            j["state"], j["pct"], j["step"], j["error"], j["updated"] = "running", None, "", "", _now()
            claimed.append(j)

    update(home, claim)
    if not claimed:
        return {"ran": None, "blocked": ""}
    lower_own_priority()

    def stop_check() -> str:
        """"" to go on; else why the job must give way (paused, privacy pause, PC busy)."""
        s = load(home)
        j = _job(s, jid)
        if j is None or j["state"] == "paused":
            return i18n.t("cli.heavy.wait_paused")
        okk, w = gate(home, s, idle(), ac(), now)
        return "" if okk else w

    ctl = Ctl(home, jid, stop_check)
    from . import reel  # noqa: F401, PLC0415 - registers the "reel" kind

    handler = HANDLERS.get(claimed[0]["kind"])
    end = {"state": "done"}
    try:
        if handler is None:
            raise RuntimeError(f"no heavy job of kind {claimed[0]['kind']!r}")
        handler(claimed[0], ctl)
    except Interrupted:
        end = {"state": "interrupted"}
    except Exception as e:  # noqa: BLE001 - a job's failure is its own, the runner goes on
        end = {"state": "failed", "error": f"{type(e).__name__}: {e}"[:300]}

    def finish(s):
        j = _job(s, jid)
        if not j:
            return
        if end["state"] == "interrupted":
            j["state"] = "paused" if j["state"] == "paused" else "queued"
        else:
            j["state"] = end["state"]
            j["error"] = end.get("error", "")
            if end["state"] == "done":
                j["pct"] = 100
        j["updated"] = _now()

    update(home, finish)
    return {"ran": jid, "state": end["state"], "blocked": ""}


@register("noop")
def _noop(job, ctl: Ctl) -> None:
    """A do-nothing job for tests and for trying the Jobs list: `steps` steps of `sleep` s,
    or a failure with `fail`."""
    p = job.get("params") or {}
    n = max(1, int(p.get("steps", 3)))
    for i in range(n):
        ctl.check()
        if p.get("sleep"):
            time.sleep(float(p["sleep"]))
        ctl.progress(100 * (i + 1) / n, f"{i + 1}/{n}")
    if p.get("fail"):
        raise RuntimeError(str(p["fail"]))
