import shutil
from pathlib import Path

import pytest

from chrome_fixture import make_user_data

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    (h / "spool").mkdir(parents=True)
    shutil.copy(FIX / "pipestory.toml", h / "pipestory.toml")
    shutil.copy(FIX / "spool" / "2026-11-27.jsonl", h / "spool" / "2026-11-27.jsonl")
    (h / "device_id").write_text("win-test000000001")
    chrome = make_user_data(tmp_path / "Chrome" / "User Data")
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    monkeypatch.setenv("PIPESTORY_CHROME_USER_DATA", str(chrome))
    return h
