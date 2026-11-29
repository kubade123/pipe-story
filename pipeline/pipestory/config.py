"""`pipestory.toml` (PRD §10): the keys M1 needs, with defaults when the file
or a key is missing. Paths: `%LOCALAPPDATA%\\PipeStory`, overridable with
PIPESTORY_HOME."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .timeutil import Clock, Tz, parse_day_start


def data_home() -> Path:
    env = os.environ.get("PIPESTORY_HOME")
    if env:
        return Path(env)
    lad = os.environ.get("LOCALAPPDATA")
    if lad:
        return Path(lad) / "PipeStory"
    return Path.home() / ".local" / "share" / "PipeStory"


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

    @property
    def clock(self) -> Clock:
        return Clock(Tz.parse(self.timezone), parse_day_start(self.day_start))

    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        c = cls()
        for k in c.__dataclass_fields__:
            if k in d:
                setattr(c, k, d[k])
        c.clock  # validate
        return c

    @classmethod
    def load(cls, home: Path) -> "Config":
        p = home / "pipestory.toml"
        if not p.exists():
            return cls()
        with p.open("rb") as f:
            return cls.from_dict(tomllib.load(f))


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
