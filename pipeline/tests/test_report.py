import re
from datetime import date

from pipestory.cli import main
from pipestory.run import run

D = date(2026, 11, 27)


def test_report_is_self_contained(home):
    run(home, D, log=lambda *_: None)
    assert main(["report", "--date", "2026-11-27", "--no-open"]) == 0
    out = home / "reports" / "2026-11-27.html"
    html = out.read_text(encoding="utf-8")
    assert html.startswith("<!doctype html>")
    # no external resources of any kind
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", html, re.I)
    assert "@import" not in html and "<script" not in html.lower() and "<link" not in html.lower()
    # sections the owner checks
    for s in ("Day strip", "App leaderboard", "Focus arcs", "Browse chains", "Coverage and data quality", "Privacy scrubber", "Pipeline steps"):
        assert s in html
    assert "⚑ yes" in html  # rabbit hole flagged
    assert "04:00" in html
    # scrubber stats are counts, never the secrets
    for secret in ("hunter2", "10.1.2.3", "budi@example.com", "SECRET123", "mybank"):
        assert secret not in html


def test_report_requires_built_day(home):
    import pytest

    with pytest.raises(SystemExit):
        main(["report", "--date", "2026-11-20", "--no-open"])
