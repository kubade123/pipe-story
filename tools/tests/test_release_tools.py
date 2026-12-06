"""tools/bump_version.py and tools/release_feed.py (CI linux job)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bump_version as bv  # noqa: E402
import release_feed as rf  # noqa: E402


def test_every_version_file_agrees():
    assert bv.check("desktop")
    assert bv.check("android")


def test_tags():
    assert bv.parse_tag("v0.10.0-preview") == ("desktop", "0.10.0", "preview")
    assert bv.parse_tag("v1.0.0") == ("desktop", "1.0.0", "stable")
    assert bv.parse_tag("v0.9.0-android-preview") == ("android", "0.9.0", "preview")
    assert bv.parse_tag("v0.9.0-android") == ("android", "0.9.0", "stable")
    for bad in ("0.10.0", "v0.10", "v0.10.0-m7-preview", "updates-preview"):
        with pytest.raises(bv.VersionError):
            bv.parse_tag(bad)


def test_tag_must_match_the_files():
    desk = bv.check("desktop")
    assert bv.check_tag(f"v{desk}-preview")[1] == desk
    with pytest.raises(bv.VersionError, match="bump_version.py desktop 9.9.9"):
        bv.check_tag("v9.9.9-preview")


def test_version_code():
    assert bv.version_code("0.8.0") == 800
    assert bv.version_code("0.10.2") == 1002
    assert bv.version_code("1.2.3") == 10203
    with pytest.raises(bv.VersionError):
        bv.version_code("0.100.0")


def test_bump_round_trip(tmp_path, monkeypatch):
    # a copy of the version files, bumped and checked there
    root = Path(bv.ROOT)
    for rel in ["app/src-tauri/tauri.conf.json", "app/src-tauri/Cargo.toml", "app/src-tauri/Cargo.lock", "app/package.json", "app/package-lock.json",
                "pipeline/pyproject.toml", "pipeline/pipestory/__init__.py", "mobile/src-tauri/tauri.conf.json", "mobile/src-tauri/Cargo.toml",
                "mobile/src-tauri/Cargo.lock", "mobile/package.json", "mobile/package-lock.json"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes((root / rel).read_bytes())
    monkeypatch.setattr(bv, "ROOT", tmp_path)
    bv.bump("desktop", "1.2.3")
    bv.bump("android", "2.0.1")
    assert set(bv.current("desktop").values()) == {"1.2.3"}
    assert bv.current("android")["mobile/src-tauri/tauri.conf.json (versionCode)"] == "20001"
    assert json.loads((tmp_path / "app/src-tauri/tauri.conf.json").read_text())["plugins"]["updater"]["pubkey"]
    with pytest.raises(bv.VersionError):
        bv.bump("desktop", "1.2.3-preview")


def test_desktop_feed_is_tauris_format():
    f = rf.desktop_feed("0.10.0", "https://github.com/x/PipeStory-setup.exe", "c2ln\n", {"en": "- New", "id": "- Baru"}, "https://github.com/x", "2026-12-01T00:00:00Z")
    assert f["version"] == "0.10.0" and f["notes"] == "- New" and f["notes_id"] == "- Baru"
    assert f["platforms"]["windows-x86_64"] == {"signature": "c2ln", "url": "https://github.com/x/PipeStory-setup.exe"}
    assert f["platforms"]["windows-x86_64-nsis"]["url"].endswith("PipeStory-setup.exe")
    with pytest.raises(ValueError):
        rf.desktop_feed("0.10.0", "u", "two\nlines", {})


def test_android_feed(tmp_path):
    apk = tmp_path / "PipeStory.apk"
    apk.write_bytes(b"apk bytes")
    certs = "Signer #1 certificate DN: CN=PipeStory\nSigner #1 certificate SHA-256 digest: " + "ab" * 32 + "\n"
    f = rf.android_feed("0.9.0", apk, "https://github.com/x/PipeStory.apk", rf.signer_from_apksigner(certs), {"en": "x"})
    assert f["versionCode"] == 900 and f["package"] == "app.pipestory.companion"
    assert f["sha256"] == rf.sha256(apk)
    assert f["signer_sha256"] == "ab" * 32 and f["size"] == 9


def test_signer_from_both_apksigner_formats():
    old = "Signer #1 certificate DN: CN=PipeStory\nSigner #1 certificate SHA-256 digest: " + "ab" * 32
    new = "V2 Signer: certificate DN: CN=PipeStory, O=PipeStory\nV2 Signer: certificate SHA-256 digest: " + "cd" * 32 + "\nV2 Signer: certificate SHA-1 digest: " + "ef" * 20
    assert rf.signer_from_apksigner(old) == "ab" * 32
    assert rf.signer_from_apksigner(new) == "cd" * 32
    v31 = "Verified using v3.1 scheme: true\nV3.1 Signer: certificate SHA-256 digest: " + "12" * 32 + "\nV2 Signer: certificate SHA-256 digest: " + "34" * 32
    assert rf.signer_from_apksigner(v31) == "12" * 32
    with pytest.raises(ValueError):
        rf.signer_from_apksigner("WARNING: nothing here")


def test_newer_and_notes(tmp_path):
    assert rf.newer("0.10.0", None)
    assert rf.newer("0.10.0", {"version": "0.9.9"})
    assert not rf.newer("0.10.0", {"version": "0.10.0"})
    assert not rf.newer("0.10.0", {"version": "0.11.0"})
    (tmp_path / "v1.0.0.en.md").write_text("# PipeStory 1.0\n- One\n", encoding="utf-8")
    (tmp_path / "v1.0.0.id.md").write_text("# PipeStory 1.0\n- Satu\n", encoding="utf-8")
    stem = str(tmp_path / "v1.0.0")
    assert rf.read_notes(stem) == {"en": "- One", "id": "- Satu"}
    assert rf.title(stem) == "PipeStory 1.0"
    assert "**Bahasa Indonesia**" in rf.body(stem)


def test_release_notes_that_exist_are_well_formed():
    # notes are optional (release.yml makes them from the PR titles); a pair that exists must be whole
    for en in (Path(bv.ROOT) / "docs" / "releases").glob("*.en.md"):
        idn = en.with_name(en.name.replace(".en.md", ".id.md"))
        assert idn.is_file(), f"{en.name} has no Indonesian twin"
        n = rf.read_notes(str(en.with_name(en.name[: -len(".en.md")])))
        assert n.get("en") and n.get("id"), f"{en.name} / {idn.name} must not be empty"


def test_release_now_only_releases_what_changed():
    import release_now as rn

    assert rn.affected(["mobile/src/App.svelte"]) == {"android"}
    assert rn.affected(["app/src-tauri/src/main.rs", "pipeline/pipestory/x.py"]) == {"desktop"}
    assert rn.affected(["app/src/lib/ui.svelte"]) == {"desktop", "android"}
    assert rn.affected(["docs/CI.md", "tools/ci/gate.py", ".github/workflows/ci.yml"]) == set()
