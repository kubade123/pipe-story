"""0.17 Stats on the phone: the files `stats export` writes for the sync service."""

import io
import json
import os
from contextlib import redirect_stdout
from datetime import date

import pytest

from pipestory import stats, stats_export
from pipestory.cli import main
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

TODAY = date(2026, 11, 26)


@pytest.fixture
def home(tmp_path):
    old = {k: os.environ.get(k) for k in ("PIPESTORY_HOME", "PIPESTORY_CHROME_USER_DATA")}
    h = tmp_path / "PipeStory"
    for i, d in enumerate([date(2026, 11, 24), date(2026, 11, 25)]):
        simulate(h, "phone-evening-scroll", d, seed=i + 1)
        os.environ["PIPESTORY_HOME"] = str(h)
        os.environ["PIPESTORY_CHROME_USER_DATA"] = str(chrome_dir(h))
        assert run(h, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(h), episode=False) == 0
    simulate(h, "phone-evening-scroll", TODAY, seed=9)
    yield h
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_export_writes_pages_and_index(home):
    r = stats_export.export(home, today=TODAY)
    assert r["ok"] and not r["failed"]
    d = stats_export.out_dir(home)
    idx = json.loads((d / "index.json").read_text(encoding="utf-8"))
    assert idx["today"] == "2026-11-26" and idx["v"] == 1
    assert len(idx["pages"]["day"]) == stats_export.WINDOW["day"]
    assert len(idx["pages"]["week"]) == stats_export.WINDOW["week"]
    assert "2026-11-23" in idx["pages"]["week"] and "2026-11-01" in idx["pages"]["month"]
    # a page is exactly what the desktop shows, phone sessions included
    page = json.loads((d / "day.2026-11-25.json").read_text(encoding="utf-8"))
    assert page == json.loads(json.dumps(stats.show(home, "day", date(2026, 11, 25), today=TODAY)))
    assert page["headline"]["phone_sec"] > 0
    # every listed page exists, nothing else is left over
    names = {f.name for f in d.iterdir()}
    assert names == {"index.json"} | {f"{k}.{a}.json" for k, m in idx["pages"].items() for a in m}


def test_export_drops_old_pages_and_keeps_hashes_stable(home):
    d = stats_export.out_dir(home)
    d.mkdir(parents=True)
    (d / "day.2026-01-01.json").write_text("{}")
    a = stats_export.export(home, today=TODAY)
    idx1 = json.loads((d / "index.json").read_text(encoding="utf-8"))
    assert not (d / "day.2026-01-01.json").exists()
    stats_export.export(home, today=TODAY)
    idx2 = json.loads((d / "index.json").read_text(encoding="utf-8"))
    assert idx1["pages"] == idx2["pages"] and a["ok"]


def test_cli_export(home):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = main(["stats", "export", "--today", "2026-11-26"])
    assert rc == 0
    assert json.loads(buf.getvalue().strip().splitlines()[-1])["ok"] is True
    assert (stats_export.out_dir(home) / "index.json").exists()
