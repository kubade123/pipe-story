"""Log hygiene: size-capped log files, 30-day prompt logs, and crash lines without the
owner's typed text."""

from __future__ import annotations

import shutil
from datetime import date, timedelta
from pathlib import Path

MAX_BYTES = 5 * 1024 * 1024  # rotate at ~5 MB
KEEP = 3  # pipeline.log.1 .. .3
PROMPT_DAYS = 30


def rotate(path: Path, max_bytes: int = MAX_BYTES, keep: int = KEEP) -> bool:
    """pipeline.log -> pipeline.log.1 -> .2 -> .3 (the oldest is dropped) once it is
    `max_bytes` or more. -> True when it rotated."""
    try:
        if not path.exists() or path.stat().st_size < max_bytes:
            return False
        for i in range(keep, 0, -1):
            src = path if i == 1 else path.with_name(f"{path.name}.{i - 1}")
            if src.exists():
                src.replace(path.with_name(f"{path.name}.{i}"))
        return True
    except OSError:
        return False


def prune_prompt_logs(prompt_dir: Path, today: date, days: int = PROMPT_DAYS) -> int:
    """Delete logs/prompts/<YYYY-MM-DD> folders older than `days`. Other names stay.
    -> how many were deleted."""
    if not prompt_dir.is_dir():
        return 0
    cutoff = today - timedelta(days=days)
    n = 0
    for p in prompt_dir.iterdir():
        try:
            d = date.fromisoformat(p.name)
        except ValueError:
            continue
        if d < cutoff and p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
            n += 1
    return n


def safe_argv(argv: list[str]) -> str:
    """The command and the option names, never the values: `search "my secret"` is logged
    as `search`, `storage move --to D:\\X` as `storage --to`."""
    out = argv[:1] if argv and not argv[0].startswith("-") else []
    out += [a.split("=", 1)[0] for a in argv if a.startswith("-")]
    return " ".join(out)
