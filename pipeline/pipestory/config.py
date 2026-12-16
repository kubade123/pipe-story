"""`pipestory.toml` (PRD §10): the keys M1/M2 need, with defaults when the file
or a key is missing. Paths: `%LOCALAPPDATA%\\PipeStory`, overridable with
PIPESTORY_HOME."""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .timeutil import Clock, Tz, parse_day_start


def default_home() -> Path:
    """The built-in data folder. It always holds `location.json` (the pointer)."""
    lad = os.environ.get("LOCALAPPDATA")
    if lad:
        return Path(lad) / "PipeStory"
    return Path.home() / ".local" / "share" / "PipeStory"


def location_file() -> Path:
    return default_home() / "location.json"


def read_location() -> dict:
    """`location.json` ({"home": "D:/PipeStory", "previous": "<old folder>"}), or {}.
    Written by Settings > Storage > Move data folder; the desktop app, the collector
    and the sync tool read the same file (see storage.py)."""
    try:
        d = json.loads(location_file().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


class DataFolderMissing(Exception):
    """location.json points to a folder that is not there (a drive that was unplugged,
    a folder that was renamed). Nothing may create a new empty data folder instead."""

    def __init__(self, path: Path):
        super().__init__(str(path))
        self.path = path


def data_home() -> Path:
    """PIPESTORY_HOME wins; then the folder in location.json; else the default.
    Raises DataFolderMissing when location.json names a folder that does not exist."""
    env = os.environ.get("PIPESTORY_HOME")
    if env:
        return Path(env)
    h = read_location().get("home")
    if isinstance(h, str) and h.strip():
        p = Path(h)
        if p.resolve() == default_home().resolve() or p.is_dir():
            return p
        raise DataFolderMissing(p)
    return default_home()


def chrome_user_data_dir() -> Path:
    env = os.environ.get("PIPESTORY_CHROME_USER_DATA")
    if env:
        return Path(env)
    lad = os.environ.get("LOCALAPPDATA")
    if lad:
        return Path(lad) / "Google" / "Chrome" / "User Data"
    return Path.home() / ".config" / "google-chrome"


@dataclass
class Config:
    timezone: str = "system"
    day_start: str = "04:00"
    idle_threshold_seconds: int = 300
    passive_apps: list[str] = field(default_factory=lambda: ["Zoom.exe", "ms-teams.exe"])
    passive_title_patterns: list[str] = field(default_factory=lambda: ["YouTube", "Netflix"])
    denylist_apps: list[str] = field(default_factory=list)
    denylist_domains: list[str] = field(default_factory=list)
    denylist_title_patterns: list[str] = field(default_factory=list)
    work_allowlist_domains: list[str] = field(default_factory=lambda: ["github.com", "stackoverflow.com", "docs.*"])
    internal_hostnames: list[str] = field(default_factory=list)
    retention_bronze_days: int = 30
    app_categories: dict[str, str] = field(default_factory=dict)
    domain_categories: dict[str, str] = field(default_factory=dict)
    stories_dir: str = ""
    profile: dict = field(default_factory=dict)
    llm: dict = field(default_factory=dict)
    narrator: dict = field(default_factory=dict)
    notify: dict = field(default_factory=dict)
    app: dict = field(default_factory=dict)
    voice: dict = field(default_factory=dict)
    screenshots: dict = field(default_factory=dict)
    modes: dict = field(default_factory=dict)  # M7: [modes] show_balance, learning_domains
    music: dict = field(default_factory=dict)  # 0.15 [music]: pc, phone, counts, show, always/never_channels (music.py)
    health: dict = field(default_factory=dict)  # [health] phone: sleep and steps (health.py)
    calendar: dict = field(default_factory=dict)  # [calendar] on, calendars, location (calendar.py)
    boss: dict = field(default_factory=dict)  # [boss] enabled (boss.py)
    moments: dict = field(default_factory=dict)  # [moments] enabled, never_apps (moments.py)
    quicknote: dict = field(default_factory=dict)  # 0.24 [quicknote] enabled, hotkey (the global quick-note shortcut)
    language: dict = field(default_factory=dict)  # [language] app = "auto"|code, stories = "same"|code (docs/I18N.md)
    load_warnings: list = field(default_factory=list, repr=False, compare=False)

    @property
    def clock(self) -> Clock:
        return Clock(Tz.parse(self.timezone), parse_day_start(self.day_start))

    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        c = cls()
        for k, f in c.__dataclass_fields__.items():
            if k not in d or k == "load_warnings":
                continue
            v, want = d[k], type(getattr(c, k))
            if want is list and isinstance(v, str):
                v = [v]  # a single pattern written without [ ]
            if want in (list, dict, str) and not isinstance(v, want):
                raise ConfigError(f"In pipestory.toml, `{k}` should be a {_KIND[want]}, but it is {v!r}.")
            if want is int and (isinstance(v, bool) or not isinstance(v, int)):
                raise ConfigError(f"In pipestory.toml, `{k}` should be a whole number, but it is {v!r}.")
            setattr(c, k, v)
        try:
            c.clock  # validate
        except ValueError as e:
            raise ConfigError(f"In pipestory.toml: {e}.") from e
        return c

    @classmethod
    def load(cls, home: Path) -> "Config":
        p = home / "pipestory.toml"
        try:
            raw = p.read_bytes()
        except FileNotFoundError:
            return cls()
        except OSError as e:
            raise ConfigError(f"Cannot read {p}: {e}.") from e
        warnings: list[str] = []
        c = cls.from_dict(parse_toml(raw, p, warnings))
        c.load_warnings = warnings
        return c


_KIND = {list: 'list like ["a", "b"]', dict: "[section]", str: 'text in quotes, like "value"'}


class ConfigError(Exception):
    """A problem in pipestory.toml, worded for the owner."""


# "C:\Users\..." written with single backslashes inside "double quotes" is invalid TOML
# (\U starts an escape). Notepad users do this; repair those values and say so.
_WIN_PATH = re.compile(r'"([A-Za-z]:\\[^"\n]*|\\\\[^"\n]*)"')


def _fix_windows_paths(text: str) -> str:
    def fix(m):
        v = m.group(1)
        if "'" in v or ("\\\\" in v and not v.startswith("\\\\")):
            return m.group(0)  # already escaped properly ("C:\\\\Users"), keep
        return "'" + v + "'"

    return _WIN_PATH.sub(fix, text)


_FENCE = re.compile(r"^\s*(```|~~~)[\w-]*\s*$")
_POS = re.compile(r"\(at line (\d+), column (\d+)\)")


def decode_toml_bytes(raw: bytes, path) -> tuple[str, str]:
    """-> (text, encoding label). UTF-8 with/without BOM, UTF-16 LE/BE with BOM
    (Windows PowerShell 5.1 `>` / Out-File default), else a clear error."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="strict"), "UTF-8 with BOM"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "UTF-16"
    if len(raw) >= 4 and raw[1:2] == b"\x00" and raw[3:4] == b"\x00":
        return raw.decode("utf-16-le", errors="replace"), "UTF-16 LE (no BOM)"
    if len(raw) >= 4 and raw[0:1] == b"\x00" and raw[2:3] == b"\x00":
        return raw.decode("utf-16-be", errors="replace"), "UTF-16 BE (no BOM)"
    try:
        return raw.decode("utf-8"), "UTF-8"
    except UnicodeDecodeError as e:
        raise ConfigError(
            f"{path} is not saved as UTF-8 (byte {e.start}). Open it in Notepad, choose File > Save As, set Encoding to UTF-8 and save."
        ) from e


# Invisible and "smart" characters that word processors, web pages and chat apps
# put into copied text. TOML rejects them, usually at line 1, column 1.
_INVISIBLE = {0xFEFF: None, 0x200B: None, 0x200C: None, 0x200D: None, 0x2060: None, 0x00AD: None, 0x0000: None}
_SPACES = {0x00A0: " ", 0x2007: " ", 0x202F: " ", 0x2002: " ", 0x2003: " ", 0x2009: " ", 0x3000: " "}
_QUOTES = {0x201C: '"', 0x201D: '"', 0x201E: '"', 0x2033: '"', 0x2018: "'", 0x2019: "'", 0x201A: "'", 0x2032: "'"}


def normalize_text(text: str) -> tuple[str, list[str]]:
    fixed = []
    for table, label in ((_INVISIBLE, "invisible characters"), (_SPACES, "non-breaking spaces"), (_QUOTES, "curly quotes")):
        t2 = text.translate(table)
        if t2 != text:
            fixed.append(label)
            text = t2
    t2 = text.replace("\r\n", "\n").replace("\r", "\n")
    return t2, fixed


def parse_toml(raw: bytes, path: Path | str = "pipestory.toml", warnings: list | None = None) -> dict:
    """Read pipestory.toml as written by Notepad or PowerShell 5.1: UTF-8 with or
    without BOM, UTF-16 with BOM, Windows paths in double quotes, and Markdown
    fence lines (```toml) pasted from the docs, which are ignored with a warning."""
    warnings = warnings if warnings is not None else []
    text, enc = decode_toml_bytes(raw, path)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("\ufeff"):
        text = text[1:]
    if enc != "UTF-8":
        warnings.append(f"{path} is saved as {enc}; that works, but plain UTF-8 is safest.")
    lines = text.split("\n")
    fences = [i + 1 for i, ln in enumerate(lines) if _FENCE.match(ln)]
    if fences:
        warnings.append(
            f"Ignored line(s) {', '.join(map(str, fences))} with three backticks (```) in {path}: they were copied from the guide. "
            "You can delete them."
        )
        text = "\n".join("" if _FENCE.match(ln) else ln for ln in lines)
    cleaned, fixed = normalize_text(text)
    # Try the file as written first; curly quotes or NBSP inside a value are legal.
    # "C:\temp" would silently become C:<tab>emp, so the Windows-path repair goes first.
    attempts = [(_fix_windows_paths(text), []), (text, [])]
    if fixed:
        attempts += [(_fix_windows_paths(cleaned), fixed), (cleaned, fixed)]
    first_error = None
    for candidate, used in attempts:
        try:
            out = tomllib.loads(candidate)
        except tomllib.TOMLDecodeError as e:
            first_error = first_error or (e, candidate)
            continue
        if used:
            warnings.append(f"Cleaned {', '.join(used)} in {path} (usually from copying text out of a web page or document).")
        return out
    e, _ = first_error
    raise ConfigError(explain_toml_error(e, text, path)) from e


def explain_toml_error(e: Exception, text: str, path) -> str:
    msg = _POS.sub("", str(e)).strip()
    m = _POS.search(str(e))
    line_no, col = (int(m.group(1)), int(m.group(2))) if m else (None, None)
    lines = text.split("\n")  # like TOML: only \n ends a line (not U+2028 etc.)
    bad = lines[line_no - 1] if line_no and line_no <= len(lines) else ""
    where = f"line {line_no}, column {col}" if line_no else "somewhere"
    fix = "Check that line against the examples in TESTING-M2.md."
    st = bad.strip()
    if "\\" in bad:
        fix = "Write Windows paths with forward slashes (C:/Users/...) or inside 'single quotes'."
    elif st.startswith("[") and not st.endswith("]"):
        fix = "A section name needs a closing bracket, like [llm]."
    elif "=" in st and st.split("=", 1)[1].strip()[:1].isalpha() and st.split("=", 1)[1].strip() not in ("true", "false"):
        fix = 'Text values need double quotes, like provider = "ollama".'
    elif "=" not in st and st and not st.startswith(("[", "#")):
        fix = "Each setting needs the form name = value. Delete stray text, or put # in front to make it a comment."
    shown = f"\n    line {line_no}: {bad.strip()[:120]}\n    exact characters: {ascii(bad[:120])}" if bad else ""
    return f"{path} has a mistake at {where}: {msg}.{shown}\n  Fix: {fix}"


@dataclass
class Paths:
    home: Path

    @property
    def db(self) -> Path:
        return self.home / "pipestory.duckdb"

    @property
    def spool(self) -> Path:
        return self.home / "spool"

    @property
    def reports(self) -> Path:
        return self.home / "reports"

    @property
    def device_id_file(self) -> Path:
        return self.home / "device_id"

    @property
    def episodes(self) -> Path:
        """Episode JSON for the app: index.json, YYYY-MM-DD.json, voices/."""
        return self.home / "episodes"

    @property
    def prompt_logs(self) -> Path:
        return self.home / "logs" / "prompts"

    @property
    def cloud_approval(self) -> Path:
        return self.home / "cloud_approval.json"

    def stories(self, cfg: "Config") -> Path:
        s = (cfg.stories_dir or "").strip()
        return Path(os.path.expandvars(os.path.expanduser(s))) if s else self.home / "stories"
