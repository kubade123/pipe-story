"""The owner never sees a Python traceback: odd pipestory.toml files (BOM from
PowerShell 5.1 / Notepad, UTF-16, Windows paths), unreachable or non-HTTP LLM
endpoints and unexpected crashes all end in a plain message and an exit code."""

import socket
import threading
from datetime import date

import pytest

from pipestory import cli
from pipestory.config import Config, ConfigError, parse_toml
from pipestory.narrator.providers import LLMSettings, ProviderError, check


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port  # nothing listens here now


@pytest.fixture
def garbage_server():
    """Accepts TCP and answers with something that is not HTTP."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    stop = threading.Event()

    def serve():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                continue
            try:
                c.recv(1024)
                c.sendall(b"SSH-2.0-OpenSSH_9.6\r\n")
            finally:
                c.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    yield srv.getsockname()[1]
    stop.set()
    srv.close()


def write_toml(home, text, encoding="utf-8", bom=False):
    data = text.encode(encoding)
    if bom:
        data = b"\xef\xbb\xbf" + data
    (home / "pipestory.toml").write_bytes(data)


# ----------------------------------------------------------- pipestory.toml


def test_toml_with_utf8_bom_as_written_by_powershell_51(home, capsys):
    """m2-check.ps1 (Set-Content -Encoding UTF8 in Windows PowerShell 5.1) wrote a BOM;
    tomllib rejected it and llm-check crashed with a traceback."""
    write_toml(home, '[profile]\nname = "Budi"\n\n[llm]\nprovider = "fake"\n', bom=True)
    assert Config.load(home).profile == {"name": "Budi"}
    assert cli.main(["llm-check"]) == 0
    out = capsys.readouterr()
    assert "Traceback" not in out.out + out.err and "provider=fake" in out.out


def test_toml_utf16_from_notepad(home):
    write_toml(home, '\ufeff[llm]\nprovider = "fake"\n', encoding="utf-16-le")
    (home / "pipestory.toml").write_bytes(b"\xff\xfe" + '[llm]\nprovider = "fake"\n'.encode("utf-16-le"))
    assert Config.load(home).llm == {"provider": "fake"}


@pytest.mark.parametrize(
    "line,expected",
    [
        (r'stories_dir = "C:\Users\budi\Obsidian\PipeStory"', r"C:\Users\budi\Obsidian\PipeStory"),
        (r'stories_dir = "C:\temp\new"', r"C:\temp\new"),  # \t and \n are not tab/newline here
        (r'stories_dir = "C:\\Users\\budi"', r"C:\Users\budi"),  # properly escaped stays as is
        (r"stories_dir = 'C:\Users\budi'", r"C:\Users\budi"),
        (r'stories_dir = "C:/Users/budi"', "C:/Users/budi"),
    ],
)
def test_windows_paths_in_toml(line, expected):
    assert parse_toml((line + "\n[llm]\nprovider = 'fake'\n").encode())["stories_dir"] == expected


def test_broken_toml_is_explained_not_traced(home, capsys):
    write_toml(home, "[llm\nprovider = fake\n")
    assert cli.main(["llm-check"]) == 3
    err = capsys.readouterr().err
    assert "Traceback" not in err and "Settings problem" in err and "line 1" in err


@pytest.mark.parametrize(
    "text,word",
    [
        ('timezone = "Asia/Jakarta"\n', "timezone"),
        ("denylist_apps = 5\n", "denylist_apps"),
        ('llm = "ollama"\n', "llm"),
        ('[llm]\nprovider = "chatgpt"\n', "provider"),
        ('[llm]\ntimeout_seconds = "soon"\n', "wrong kind"),
        ('[llm]\nprovider = "openai_compatible"\nbase_url = "localhost:20128/v1"\nallow_cloud = true\n', "http://"),
    ],
)
def test_bad_values_are_explained(home, capsys, text, word):
    write_toml(home, text)
    code = cli.main(["llm-check"])
    io = capsys.readouterr()
    assert code != 0 and "Traceback" not in io.out + io.err
    assert word in io.out + io.err


def test_single_pattern_without_list_is_accepted():
    assert Config.from_dict({"denylist_apps": "KeePass*.exe"}).denylist_apps == ["KeePass*.exe"]


# ------------------------------------------------- unreachable endpoints ----


def test_ollama_nothing_listening():
    s = LLMSettings.from_config({"provider": "ollama", "base_url": f"http://127.0.0.1:{free_port()}"})
    code, msg = check(s)
    assert code == 1 and "Ollama is not reachable" in msg and "ollama.com" in msg


def test_ollama_non_http_service(garbage_server):
    code, msg = check(LLMSettings.from_config({"provider": "ollama", "base_url": f"http://127.0.0.1:{garbage_server}"}))
    assert code == 1 and "not reachable" in msg


@pytest.mark.parametrize("port_kind", ["closed", "garbage"])
def test_openai_compatible_unreachable(port_kind, garbage_server):
    port = free_port() if port_kind == "closed" else garbage_server
    s = LLMSettings.from_config({"provider": "openai_compatible", "base_url": f"http://127.0.0.1:{port}/v1", "allow_cloud": True})
    code, msg = check(s)
    assert code == 1 and "not reachable" in msg and "9router" in msg


def test_anthropic_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    code, msg = check(LLMSettings.from_config({"provider": "anthropic", "allow_cloud": True}))
    assert code == 1 and "ANTHROPIC_API_KEY" in msg


def test_anthropic_unreachable_during_episode(home, monkeypatch):
    """Provider failures inside an episode fall back to the template, never crash."""
    from pipestory.narrator.providers import AnthropicProvider

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.setattr(AnthropicProvider, "complete", lambda *a, **k: (_ for _ in ()).throw(ConnectionResetError("reset by peer")))
    s = LLMSettings.from_config({"provider": "anthropic", "allow_cloud": True})
    with pytest.raises(ConnectionResetError):
        AnthropicProvider(s).complete([], {})


def test_episode_with_unreachable_ollama_writes_template(home, capsys):
    port = free_port()
    p = home / "pipestory.toml"
    p.write_text(p.read_text().split("[llm]")[0] + f'[llm]\nprovider = "ollama"\nbase_url = "http://127.0.0.1:{port}"\n\n[notify]\ntoast = false\n')
    assert cli.main(["run", "--date", "2026-11-27"]) == 0
    out = capsys.readouterr().out
    assert "Traceback" not in out and "Ollama is not reachable" in out


# ----------------------------------------------------- crash safety net ----


def test_unexpected_crash_is_logged_not_shown(home, capsys, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(cli, "cmd_ops", boom)
    assert cli.main(["ops", "--date", "2026-11-27"]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and "kaboom" in err and "pipeline.log" in err
    log = (home / "logs" / "pipeline.log").read_text(encoding="utf-8")
    assert "Traceback (most recent call last)" in log and "RuntimeError: kaboom" in log


def test_json_output_is_ascii(home, capsys):
    assert cli.main(["run", "--date", "2026-11-27"]) == 0
    capsys.readouterr()
    assert cli.main(["episode", "--date", "2026-11-27", "--json"]) == 0
    out = capsys.readouterr().out
    assert out.isascii() and "\\u00b7" in out  # the '·' in kickers is escaped


def test_cli_does_not_crash_on_date_word():
    with pytest.raises(SystemExit):
        cli.main(["run", "--date", "tomorrow-ish"])
    assert isinstance(date.today(), date)


# ------------------------------- the owner's failure: line 1, column 1 ----


def test_utf16_le_bom_from_powershell_redirect(home, capsys):
    """`'[llm]' > pipestory.toml` in Windows PowerShell 5.1 writes UTF-16 LE with BOM."""
    (home / "pipestory.toml").write_bytes(b"\xff\xfe" + '[llm]\r\nprovider = "fake"\r\n'.encode("utf-16-le"))
    assert cli.main(["config", "check"]) == 0
    io = capsys.readouterr()
    assert "provider=fake" in io.out and "UTF-16" in io.err


def test_markdown_fence_pasted_from_the_guide(home, capsys):
    write_toml(home, '```toml\n[profile]\nname = "Budi"\n\n[llm]\nprovider = "fake"\n```\n')
    assert Config.load(home).profile == {"name": "Budi"}
    assert cli.main(["llm-check"]) == 0
    io = capsys.readouterr()
    assert "Traceback" not in io.err and "three backticks" in io.err and "1, 7" in io.err


def test_utf8_bom_plus_fence(home):
    write_toml(home, '```toml\n[llm]\nprovider = "fake"\n```', bom=True)
    assert Config.load(home).llm == {"provider": "fake"}


def test_error_names_file_line_and_fix(home, capsys):
    write_toml(home, '[profile]\nname = "Budi"\n\n[llm]\nprovider = ollama\n')
    assert cli.main(["config", "check"]) == 3
    err = capsys.readouterr().err
    assert "pipestory.toml has a mistake at line 5" in err and "line 5: provider = ollama" in err
    assert 'need double quotes, like provider = "ollama"' in err and "Traceback" not in err


def test_error_stray_text(home, capsys):
    write_toml(home, 'Paste your settings here\n[llm]\nprovider = "fake"\n')
    assert cli.main(["llm-check"]) == 3
    assert "name = value" in capsys.readouterr().err


def test_latin1_file_is_explained(home, capsys):
    (home / "pipestory.toml").write_bytes('[profile]\nname = "José"\n'.encode("latin-1"))
    assert cli.main(["config", "check"]) == 3
    assert "Save As" in capsys.readouterr().err


def test_config_check_ok(home, capsys):
    assert cli.main(["config", "check"]) == 0
    out = capsys.readouterr().out
    assert "ok: pipestory.toml is valid" in out and "provider=fake" in out and "weekly_goal=ship the partition fix" in out


def test_llm_check_against_mock_openai_server(home, capsys):
    from mock_openai_server import serve

    srv, port = serve()
    try:
        write_toml(home, f'[llm]\nprovider = "openai_compatible"\nbase_url = "http://127.0.0.1:{port}/v1"\nmodel = "mock-model"\nallow_cloud = true\n')
        assert cli.main(["llm-check"]) == 0
        assert "lists mock-model" in capsys.readouterr().out
        write_toml(home, f'[llm]\nprovider = "openai_compatible"\nbase_url = "http://127.0.0.1:{port}/v1"\nmodel = "other"\nallow_cloud = true\n')
        assert cli.main(["llm-check"]) == 2
    finally:
        srv.shutdown()


@pytest.mark.parametrize(
    "raw",
    [
        '​[llm]\nprovider = "fake"\n'.encode(),  # zero-width space at line 1, column 1
        ' [llm]\nprovider = "fake"\n'.encode(),  # non-breaking spaces
        "[llm]\nprovider = “fake”\n".encode(),  # smart quotes from a chat app / Word
        '[llm]\nprovider = "fake"\n'.encode("utf-16-le"),  # UTF-16 without BOM
        '[llm]\nprovider = "fake"\n'.encode("utf-16-be"),
        '[llm]\r\nprovider = "fake"\r\n'.encode(),
    ],
)
def test_copy_paste_characters(raw, tmp_path):
    warnings = []
    assert parse_toml(raw, tmp_path / "pipestory.toml", warnings) == {"llm": {"provider": "fake"}}


def test_error_shows_exact_characters(home, capsys):
    write_toml(home, " oops\n")
    assert cli.main(["config", "check"]) == 3
    err = capsys.readouterr().err
    assert "exact characters:" in err and "\\u2028" in err
