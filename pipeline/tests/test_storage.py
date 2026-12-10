"""Settings > Storage: data folder pointer, move, retention sweep."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from pipestory import config, photos, storage
from pipestory.config import Config


@pytest.fixture
def lad(tmp_path, monkeypatch):
    """A LOCALAPPDATA without PIPESTORY_HOME: the pointer file is in effect."""
    monkeypatch.delenv("PIPESTORY_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "lad"))
    return tmp_path / "lad" / "PipeStory"


def make_home(root: Path) -> Path:
    (root / "spool").mkdir(parents=True)
    (root / "spool" / "a.ndjson").write_text("x" * 1000)
    (root / "pipestory.toml").write_text("")
    (root / "pipestory.duckdb").write_bytes(b"d" * 500)
    (root / "media" / "2026-11-01").mkdir(parents=True)
    (root / "media" / "2026-11-01" / "note-1.webm").write_bytes(b"a" * 300)
    return root


def test_pointer_file_and_env(lad, tmp_path, monkeypatch):
    assert config.data_home() == lad
    (tmp_path / "elsewhere").mkdir()
    storage.set_location(tmp_path / "elsewhere", previous=None)
    assert config.data_home() == tmp_path / "elsewhere"
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path / "env"))
    assert config.data_home() == tmp_path / "env"  # the env var still wins


def test_move_copies_verifies_and_switches(lad, tmp_path):
    src = make_home(lad)
    dst = tmp_path / "new" / "PipeStory"
    seen = []
    r = storage.move(src, dst, lambda pct, step: seen.append(pct))
    assert r["ok"] and r["files"] == 4 and seen[-1] == 100
    assert (dst / "spool" / "a.ndjson").read_text() == "x" * 1000
    assert config.data_home() == dst
    assert src.exists()  # the old folder stays until delete_old
    info = storage.info(dst)
    assert info["previous"] == str(src)
    assert storage.delete_old(dst)["ok"]
    assert [p.name for p in src.iterdir()] == ["location.json"]  # the default folder keeps the pointer
    assert config.data_home() == dst
    assert storage.info(dst)["previous"] == ""


@pytest.mark.parametrize("where,msg", [("inside", "inside"), ("full", "empty"), ("relative", "full folder")])
def test_move_refuses(lad, tmp_path, where, msg):
    src = make_home(lad)
    dst = {"inside": src / "sub", "full": make_home(tmp_path / "other"), "relative": Path("rel/dir")}[where]
    with pytest.raises(storage.MoveError, match=msg):
        storage.move(src, dst)
    assert config.data_home() == lad  # nothing changed


def test_move_refuses_without_space(lad, tmp_path, monkeypatch):
    src = make_home(lad)
    monkeypatch.setattr(storage, "free_bytes", lambda p: 10)
    with pytest.raises(storage.MoveError, match="free space"):
        storage.move(src, tmp_path / "new")
    assert not (tmp_path / "new").exists()


def test_move_refuses_unwritable(lad, tmp_path, monkeypatch):
    src = make_home(lad)
    monkeypatch.setattr(storage.tempfile, "TemporaryFile", lambda **k: (_ for _ in ()).throw(OSError("ro")))
    with pytest.raises(storage.MoveError, match="cannot write"):
        storage.move(src, tmp_path / "new")


def test_move_refuses_when_env_sets_the_folder(lad, tmp_path, monkeypatch):
    src = make_home(lad)
    monkeypatch.setenv("PIPESTORY_HOME", str(src))
    with pytest.raises(storage.MoveError, match="PIPESTORY_HOME"):
        storage.move(src, tmp_path / "new")


def test_failed_copy_leaves_no_new_folder(lad, tmp_path, monkeypatch):
    src = make_home(lad)
    real = storage.shutil.copystat

    def boom(*a, **k):
        raise OSError("disk gone")

    monkeypatch.setattr(storage.shutil, "copystat", boom)
    with pytest.raises(OSError):
        storage.move(src, tmp_path / "new")
    monkeypatch.setattr(storage.shutil, "copystat", real)
    assert not (tmp_path / "new").exists() and config.data_home() == lad


def shot(home, d, n, chosen):
    folder = photos.shots_dir(home, d)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"shot-{d:%Y%m%d}T10000{n}Z-0000000{n}"
    (folder / f"{stem}.jpg").write_bytes(b"j" * 100)
    (folder / f"{stem}.json").write_text(json.dumps({"v": 1, "shot_id": f"s{n}", "image": f"{stem}.jpg", "captured_utc": f"{d}T10:00:0{n}Z"}))
    return f"s{n}"


def test_sweep_screenshots(home):
    cfg = Config.load(home)
    d = date(2026, 11, 1)
    keep, drop = shot(home, d, 1, True), shot(home, d, 2, False)
    (home / "episodes").mkdir(exist_ok=True)
    (home / "episodes" / f"{d}.json").write_text(json.dumps({"photos": [{"shot_id": keep}]}))
    today = date(2026, 12, 6)
    u = storage.usage(home)
    assert u["shots_chosen"] == u["shots_unchosen"] > 100  # the same two files each
    assert storage.sweep_screenshots(home, cfg, today) == (0, 0)  # defaults: unchosen go with the episode, chosen stay
    cfg.screenshots = {"keep_unchosen_days": 7}
    assert photos.prune_unchosen(home, cfg, d, {keep}) == 0  # kept N days
    assert storage.sweep_screenshots(home, cfg, today) == (1, 0)
    assert [s["shot_id"] for s in photos.scan(home, d)] == [keep]
    cfg.screenshots = {"keep_chosen_days": 60}
    assert storage.sweep_screenshots(home, cfg, today) == (0, 0)
    cfg.screenshots = {"keep_chosen_days": 30}
    assert storage.sweep_screenshots(home, cfg, today) == (0, 1)
    assert photos.scan(home, d) == []


def test_unchosen_of_a_day_without_an_episode_stay(home):
    cfg = Config.load(home)
    cfg.screenshots = {"keep_unchosen_days": 1}
    d = date(2026, 11, 1)
    shot(home, d, 1, False)
    assert storage.sweep_screenshots(home, cfg, date(2026, 12, 6)) == (0, 0)


def test_retention_settings_validate_and_save(home):
    from pipestory import settings

    v = settings.show(home)["values"]
    assert v["retention_bronze_days"] == 30 and v["screenshots"]["keep_unchosen_days"] == 0
    v["retention_bronze_days"], v["screenshots"]["keep_chosen_days"] = 14, 90
    assert settings.save(home, v)["ok"]
    cfg = Config.load(home)
    assert storage.retention_values(cfg) == {"raw_days": 14, "audio_days": 30, "unchosen_days": 0, "chosen_days": 90}
    v["retention_bronze_days"], v["screenshots"]["keep_unchosen_days"] = 0, -1
    errs = settings.save(home, v)["errors"]
    assert set(errs) == {"retention_bronze_days", "screenshots.keep_unchosen_days"}


# ------------------------------------------------------- review fixes (B2-B6) ---


def test_pointer_to_a_missing_folder_never_creates_it(lad, tmp_path, capsys):
    from pipestory import cli

    gone = tmp_path / "usb" / "PipeStory"
    lad.mkdir(parents=True)
    (lad / "location.json").write_text(json.dumps({"home": str(gone)}))
    with pytest.raises(config.DataFolderMissing) as e:
        config.data_home()
    assert e.value.path == gone
    for argv in (["storage", "info"], ["episodes", "--json"], ["run", "--date", "2026-11-27"]):
        assert cli.main(argv) == 4
        assert "not found" in capsys.readouterr().err
    assert not gone.exists() and not (tmp_path / "usb").exists()
    gone.mkdir(parents=True)  # the drive is back
    assert config.data_home() == gone


def test_pointer_to_the_default_folder_is_fine_even_when_it_is_new(lad):
    storage.set_location(lad, previous=None)
    assert config.data_home() == lad


def test_interrupted_move_can_be_retried(lad, tmp_path, monkeypatch):
    src = make_home(lad)
    dst = tmp_path / "new"
    real = storage.shutil.copystat
    monkeypatch.setattr(storage.shutil, "copystat", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        storage.move(src, dst)
    monkeypatch.setattr(storage.shutil, "copystat", real)
    assert not dst.exists()  # a clean stop removes its folder
    # a hard kill leaves the marker and part of the files behind
    dst.mkdir()
    (dst / storage.MARKER).write_text("x")
    (dst / "spool").mkdir()
    (dst / "spool" / "half.part").write_text("half")
    r = storage.move(src, dst)
    assert r["ok"] and r["reused_incomplete"] is True
    assert not (dst / storage.MARKER).exists() and not (dst / "spool" / "half.part").exists()
    assert (dst / "pipestory.duckdb").exists() and config.data_home() == dst


def test_marker_is_written_before_the_copy(lad, tmp_path, monkeypatch):
    src = make_home(lad)
    dst = tmp_path / "new"
    seen = []
    monkeypatch.setattr(storage.shutil, "copystat", lambda *a, **k: seen.append((dst / storage.MARKER).exists()))
    storage.move(src, dst)
    assert seen and all(seen) and not (dst / storage.MARKER).exists()
    assert storage.move(src, tmp_path / "new2")["reused_incomplete"] is False


def test_a_full_folder_without_the_marker_is_still_refused(lad, tmp_path):
    src = make_home(lad)
    with pytest.raises(storage.MoveError, match="not empty"):
        storage.move(src, make_home(tmp_path / "other"))


def test_move_back_to_the_default_folder(lad, tmp_path):
    src = make_home(lad)
    away = tmp_path / "away"
    storage.move(src, away)
    assert (lad / "location.json").exists()  # the default folder now holds the pointer (and the old copy)
    storage.delete_old(away)  # clears the old data, keeps location.json
    r = storage.move(away, lad)
    assert r["ok"] and config.data_home() == lad
    assert (lad / "pipestory.duckdb").exists() and json.loads((lad / "location.json").read_text())["home"] == str(lad)


def test_move_to_the_same_folder(lad):
    src = make_home(lad)
    with pytest.raises(storage.MoveError, match="already your data folder"):
        storage.move(src, src)


# ------------------------------------------------------------ raw retention (B4) ---


def test_raw_retention_deletes_old_spool_and_inbox_files(home, monkeypatch):
    from pipestory import run

    cfg = Config.load(home)
    cfg.retention_bronze_days = 30
    spool = home / "spool"
    inbox = home / "inbox" / "android" / "phone-1"
    inbox.mkdir(parents=True)
    old, edge, new, unbuilt = "2026-10-01", "2026-11-05", "2026-11-20", "2026-09-01"
    for day in (old, edge, new, unbuilt):
        (spool / f"{day}.jsonl").write_text("x" * 1000)
    (inbox / f"usage-{old}.jsonl").write_text("y" * 1000)
    (inbox / f"media-{new}.jsonl").write_text("y" * 1000)
    (spool / "a.ndjson").write_text("keep")  # not a day file
    monkeypatch.setattr(run, "is_built", lambda con, d: str(d) != unbuilt)
    before = storage.usage(home)["raw"]
    r = run.retention_files(None, cfg, home, date(2026, 12, 6))  # cutoff 2026-11-06
    assert r.rows_in == 3
    left = sorted(p.name for p in spool.iterdir())
    assert left == [f"{unbuilt}.jsonl", f"{new}.jsonl", "2026-11-27.jsonl", "a.ndjson"]  # not yet ingested days stay
    assert not (inbox / f"usage-{old}.jsonl").exists() and (inbox / f"media-{new}.jsonl").exists()
    assert storage.usage(home)["raw"] < before  # the MB-used figure goes down


# ------------------------------------------------------------------- logs ---


def test_log_rotation_keeps_three(tmp_path):
    from pipestory import logs

    p = tmp_path / "pipeline.log"
    assert logs.rotate(p, max_bytes=10) is False  # missing
    for i in range(6):
        p.write_text(f"run{i}" + "x" * 20)
        assert logs.rotate(p, max_bytes=10) is True
    assert not p.exists()
    assert sorted(x.name for x in tmp_path.iterdir()) == ["pipeline.log.1", "pipeline.log.2", "pipeline.log.3"]
    assert p.with_name("pipeline.log.1").read_text().startswith("run5")
    p.write_text("small")
    assert logs.rotate(p, max_bytes=10) is False


def test_prompt_logs_older_than_30_days_go(tmp_path):
    from pipestory import logs

    for n in ("2026-10-01", "2026-11-05", "2026-11-20", "lookback", "notes"):
        (tmp_path / n).mkdir()
        (tmp_path / n / "p.json").write_text("{}")
    assert logs.prune_prompt_logs(tmp_path, date(2026, 12, 6)) == 2
    assert sorted(x.name for x in tmp_path.iterdir()) == ["2026-11-20", "lookback", "notes"]


def test_crash_log_has_no_query_text(lad, monkeypatch):
    from pipestory import cli

    from pipestory.logs import safe_argv

    assert safe_argv(["search", "my secret plan", "--limit", "5"]) == "search --limit"
    assert safe_argv(["storage", "move", "--to=D:/x"]) == "storage --to"
    assert safe_argv([]) == ""
    lad.mkdir(parents=True)
    try:
        raise ValueError("boom")
    except ValueError:
        where = cli.log_crash(lad, ["search", "hunter2 salary", "--json"])
    text = Path(where).read_text()
    assert "hunter2" not in text and "salary" not in text and "search --json" in text
    big = lad / "logs" / "pipeline.log"
    big.write_text("z" * (5 * 1024 * 1024))
    try:
        raise ValueError("again")
    except ValueError:
        cli.log_crash(lad, ["x"])
    assert (lad / "logs" / "pipeline.log.1").stat().st_size >= 5 * 1024 * 1024 and big.stat().st_size < 10000
