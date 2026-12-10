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
