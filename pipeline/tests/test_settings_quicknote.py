"""0.24 [quicknote]: the system-wide quick-note shortcut is checked, kept in pipestory.toml and read back."""

from pipestory import settings
from pipestory.config import Config


def test_defaults_and_clean_hotkey():
    assert settings.defaults()["quicknote"] == {"enabled": True, "hotkey": "Ctrl+Alt+N"}
    assert settings.clean_hotkey("ctrl+alt+n") == "Ctrl+Alt+N"
    assert settings.clean_hotkey("Shift+Ctrl+f9") == "Ctrl+Shift+F9"
    assert settings.clean_hotkey("alt+space") == "Alt+Space"
    for bad in ("", "N", "Shift+N", "Ctrl+", "Ctrl+Alt+Enter", "Ctrl+Ctrl+N", "Ctrl+F25", "Hyper+N"):
        assert settings.clean_hotkey(bad) is None, bad


def test_validate_rejects_a_shortcut_that_would_fire_while_typing():
    v, err = settings.validate({"quicknote": {"enabled": True, "hotkey": "N"}})
    assert "quicknote.hotkey" in err
    v, err = settings.validate({"quicknote": {"enabled": False, "hotkey": "ctrl+shift+q"}})
    assert not err and v["quicknote"] == {"enabled": False, "hotkey": "Ctrl+Shift+Q"}
    v, err = settings.validate({})
    assert not err and v["quicknote"] == {"enabled": True, "hotkey": "Ctrl+Alt+N"}


def test_hotkey_survives_save_and_load(tmp_path):
    vals = settings.show(tmp_path)["values"]
    vals["quicknote"] = {"enabled": False, "hotkey": "alt+shift+j"}
    assert settings.save(tmp_path, vals)["ok"]
    assert settings.show(tmp_path)["values"]["quicknote"] == {"enabled": False, "hotkey": "Alt+Shift+J"}
    assert Config.load(tmp_path).quicknote == {"enabled": False, "hotkey": "Alt+Shift+J"}
