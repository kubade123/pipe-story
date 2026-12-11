"""Story reel (reel.py): the timeline from moments (30-60 s, both aspects), the privacy
skip, the cache and queue, the pinned ffmpeg download, and one small real render."""

import io
import json
import os
import re
import shutil
import subprocess
import tarfile
from datetime import date

import pytest
from PIL import Image

from pipestory import heavy, moments, photos, reel
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

D = date(2026, 11, 27)


def _m(i, kind="best", pics=0, card=None):
    return {"moment_id": f"{D}-{kind}-{i:04d}", "kind": kind, "title": f"Title {i}", "caption": f"Caption {i}", "time": "10:00",
            "pics": [{"src": f"/x/{i}-{k}.jpg", "key": f"s{i}{k}"} for k in range(pics)], "card": card, "song": None}


def _inp(ms, extras=0):
    return {"date": str(D), "lang": "en", "date_label": "Friday, 27 November", "title": "A day", "episode_no": 3, "genre": "comedy",
            "tagline": "", "song": {"title": "Song", "artist": "Band"}, "moments": ms,
            "extras": [{"src": f"/x/e{k}.jpg", "key": f"e{k}", "caption": ""} for k in range(extras)]}


# ------------------------------------------------------------------ plan --


@pytest.mark.parametrize("ms,extras", [
    ([_m(1)], 0),  # one moment, no picture: stretched to 30 s
    ([_m(1, pics=1), _m(2, "funny", pics=2)], 1),
    ([_m(i, k, pics=2) for i, k in enumerate(("best", "funny", "comeback", "late_night", "learned"))], 3),  # a lot: capped at 60 s
])
@pytest.mark.parametrize("aspect", ["9x16", "16x9"])
def test_the_plan_lasts_30_to_60_seconds_in_both_formats(ms, extras, aspect):
    p = reel.make_plan(_inp(ms, extras), aspect)
    assert (p["width"], p["height"]) == {"9x16": (1080, 1920), "16x9": (1920, 1080)}[aspect]
    assert reel.MIN_SEC - 0.05 <= p["duration"] <= reel.MAX_SEC + 0.05
    assert abs(p["duration"] - (sum(s["dur"] for s in p["slides"]) - reel.FADE * (len(p["slides"]) - 1))) < 0.05
    assert p["slides"][0]["type"] == "title" and p["slides"][-1]["type"] == "end"
    assert all(reel.FADE * 2 < s["dur"] <= reel.MAX_SLIDE_SEC + 0.01 for s in p["slides"][1:-1])
    # every moment is in, in order, before the extras
    ids = [s["moment_id"] for s in p["slides"] if s["type"] == "moment" and not s.get("second")]
    assert ids == [m["moment_id"] for m in ms]


def test_the_timeline_follows_the_moments():
    p = reel.make_plan(_inp([_m(1, pics=2), _m(2, "funny"), _m(3, "learned", card={"big": "1h 41m", "caption": "x"})], extras=2), "9x16")
    kinds = [(s["type"], s.get("moment_id", "")[-9:], bool(s.get("src")), bool(s.get("second"))) for s in p["slides"]]
    assert kinds == [("title", "", False, False), ("moment", "best-0001", True, False), ("moment", "best-0001", True, True),
                     ("moment", "unny-0002", False, False), ("moment", "rned-0003", False, False),
                     ("photo", "", True, False), ("photo", "", True, False), ("end", "", False, False)]
    assert p["slides"][1]["title"] == "Title 1" and p["slides"][1]["caption"] == "Caption 1" and p["slides"][1]["kind_label"] == "Best moment"
    assert p["slides"][4]["card"]["big"] == "1h 41m"
    assert p["slides"][0]["genre"] == "comedy" and p["slides"][-1]["song"] == {"title": "Song", "artist": "Band"}
    assert [s["move"] for s in p["slides"][:3]] == ["in", "out", "in"]


def test_no_moments_no_reel():
    assert reel.make_plan(_inp([]), "9x16") is None
    with pytest.raises(ValueError):
        reel.make_plan(_inp([_m(1)]), "4x3")


def test_fit_keeps_title_and_end_and_hits_the_bounds():
    d = reel.fit([3.5, 4, 3.5], {0, 2})  # far too short: slides capped, the cards take the rest
    assert d[1] == reel.MAX_SLIDE_SEC and abs(sum(d) - 2 * reel.FADE - reel.MIN_SEC) < 0.05
    d = reel.fit([3.5] + [10] * 8 + [3.5], {0, 9})
    assert d[0] == d[-1] == 3.5 and abs(sum(d) - 9 * reel.FADE - reel.MAX_SEC) < 0.05


def test_text_is_cut_at_a_word_with_an_ellipsis():
    f = reel._font(40)
    lines = reel.wrap_text("one two three four five six seven eight nine ten eleven twelve", f, 300, 2)
    assert len(lines) == 2 and lines[-1].endswith("…")
    assert all(f.getlength(x) <= 300 for x in lines)
    assert all(w in "one two three four five six seven eight nine ten eleven twelve".split() for w in lines[-1][:-1].split())
    assert reel.wrap_text("Supercalifragilisticexpialidocious", f, 200, 3)[0] != "Supercalifragilisticexpialidocious"


# --------------------------------------------------------- gather/privacy --


@pytest.fixture
def built(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    simulate(h, "shipping-day", D, 1)
    assert run(h, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(h), ep_opts={"toast": False}) == 0
    return h


def _jpg(p, color=(200, 80, 40)):
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), color).save(p, "JPEG")
    return p


def test_only_safe_pictures_go_into_the_reel(built, monkeypatch):
    shots = built / "media" / str(D) / "shots"
    for n in ("ok", "mail", "red", "bank"):
        _jpg(shots / f"{n}.jpg")
    monkeypatch.setattr(photos, "scan", lambda home, d: [
        {"shot_id": "s-ok", "ocr_text": "def main(): pass", "ocr_redactions": 0, "path": str(shots / "ok.jpg"), "app_key": "Code.exe"},
        {"shot_id": "s-mail", "ocr_text": "mail me at someone@example.com", "ocr_redactions": 0, "path": str(shots / "mail.jpg")},
        {"shot_id": "s-red", "ocr_text": "fine", "ocr_redactions": 2, "path": str(shots / "red.jpg")},
        {"shot_id": "s-bank", "ocr_text": "fine", "ocr_redactions": 0, "path": str(shots / "bank.jpg"), "app_key": "WhatsApp.exe"},
    ])
    media = [{"type": "photo", "photo": {"kind": "shot", "shot_id": s, "beat_id": "b", "image": f"shots/{s}.jpg"}} for s in ("s-mail", "s-red", "s-bank", "s-gone", "s-ok")]
    ms = [{"moment_id": f"{D}-best-1000", "kind": "best", "title": "T", "caption": "C", "start": "10:00", "media": media, "state": "auto"},
          {"moment_id": f"{D}-funny-1100", "kind": "funny", "title": "F", "caption": "C", "start": "11:00", "state": "auto",
           "media": [{"type": "photo", "photo": {"kind": "shot", "shot_id": "s-mail", "beat_id": "b"}},
                     {"type": "photo", "photo": {"kind": "focus", "source": "card", "big": "1h", "caption": "x", "beat_id": "c"}}]}]
    monkeypatch.setattr(moments, "day", lambda home, d, include_discarded=False: ms)
    inp = reel.gather(built, D)
    srcs = [p["src"] for m in inp["moments"] for p in m["pics"]] + [p["src"] for p in inp["extras"]]
    assert srcs == [str(shots / "ok.jpg")]  # private text, redacted, a private-chat app and a missing record are all skipped
    assert inp["moments"][1]["card"] == {"big": "1h", "caption": "x"}  # no safe picture: its card is drawn instead
    plan = reel.make_plan(inp, "9x16")
    assert [s.get("src") for s in plan["slides"] if s.get("src")] == [str(shots / "ok.jpg")]


def test_a_discarded_moment_is_not_in_the_reel(built):
    ms = moments.day(built, D)
    assert len(ms) >= 2
    moments.set_state(built, ms[0]["moment_id"], "discarded")
    ids = [m["moment_id"] for m in reel.gather(built, D)["moments"]]
    assert ms[0]["moment_id"] not in ids and ms[1]["moment_id"] in ids


# ---------------------------------------------------------- cache, queue --


def test_the_morning_build_queues_the_reel_once_and_it_goes_stale_when_moments_change(built, monkeypatch):
    jobs = [j for j in heavy.load(built)["jobs"] if j["kind"] == "reel"]
    assert len(jobs) == 1 and jobs[0]["params"]["date"] == str(D) and jobs[0]["state"] == "queued"
    assert not reel.queue(built, D)["queued"]  # already waiting
    st = reel.status(built, D)
    assert st["has_moments"] and not st["ready"] and st["job"]["state"] == "queued"

    # pretend it was made: a cached reel with the current hash is up to date
    h = reel.plan_hash(reel.gather(built, D))
    dirp = reel.folder(built, D)
    dirp.mkdir(parents=True)
    for a in reel.ASPECTS:
        (dirp / reel.file_name(D, a)).write_bytes(b"mp4")
    (dirp / "reel.json").write_text(json.dumps({"hash": h, "files": {a: {"file": reel.file_name(D, a)} for a in reel.ASPECTS}}))
    heavy.remove(built, jobs[0]["id"])
    st = reel.status(built, D)
    assert st["ready"] and not st["stale"] and not reel.queue(built, D)["queued"]
    monkeypatch.setattr(reel, "render", lambda *a, **k: pytest.fail("an up-to-date reel is not made again"))
    assert not reel.build(built, D, ffmpeg="ffmpeg")["built"]

    moments.set_state(built, moments.day(built, D)[0]["moment_id"], "discarded")
    st = reel.status(built, D)
    assert st["ready"] and st["stale"]
    assert reel.queue(built, D)["queued"]

    r = reel.save(built, D, "9x16")
    assert r["ok"] and (built / "exports" / "reels" / reel.file_name(D, "9x16")).read_bytes() == b"mp4"
    assert not reel.save(built, D, "4x3")["ok"]


def test_a_heavy_tick_runs_the_reel_job(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(reel, "find_ffmpeg", lambda home: "/bin/ffmpeg")
    monkeypatch.setattr(reel, "build", lambda home, d, ff, ctl=None, **k: calls.append((d, ff)))
    heavy.enqueue(tmp_path, "reel", {"date": str(D)}, label="Story reel")
    r = heavy.tick(tmp_path, idle=lambda: 9999, ac=lambda: True)
    assert r["state"] == "done" and calls == [(D, "/bin/ffmpeg")]


def test_ffmpeg_is_downloaded_pinned_checked_and_unpacked(tmp_path, monkeypatch):
    from pipestory import whisper

    monkeypatch.delenv("PIPESTORY_FFMPEG", raising=False)
    monkeypatch.setattr(reel, "_plat", lambda: "linux")
    monkeypatch.setattr(reel.shutil, "which", lambda name: None)
    b = reel.FFMPEG["linux"]
    seen = {}

    def fake_download(url, dest, sha256, size, label, progress):
        seen.update(url=url, sha256=sha256)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:xz") as t:
            data = b"#!/bin/sh\n"
            ti = tarfile.TarInfo(b["member"])
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
        dest.write_bytes(buf.getvalue())
        progress({"pct": 100})

    monkeypatch.setattr(whisper, "download", fake_download)
    assert reel.find_ffmpeg(tmp_path) is None
    exe = reel.setup_ffmpeg(tmp_path)
    assert seen == {"url": b["url"], "sha256": b["sha256"]} and "lgpl" in b["url"] and "lgpl" in reel.FFMPEG["win32"]["url"]
    assert reel.find_ffmpeg(tmp_path) == exe and not list((tmp_path / "ffmpeg").glob("*.tar.xz"))
    assert json.loads((tmp_path / "ffmpeg" / "ffmpeg.json").read_text())["build"] == reel.FFMPEG_BUILD


def test_the_ffmpeg_command_crossfades_every_slide():
    p = reel.make_plan(_inp([_m(1, pics=1), _m(2, "funny")]), "16x9")
    cmd = reel.ffmpeg_cmd("ffmpeg", p, [(f"bg{i}", f"fg{i}") for i in range(len(p["slides"]))], "out.mp4", "libopenh264")
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert fc.count("xfade=") == len(p["slides"]) - 1 and fc.count("zoompan=") == len(p["slides"])
    assert "libopenh264" in cmd and "aac" in cmd and cmd[-1] == "out.mp4" and "+faststart" in cmd


# ------------------------------------------------------- one real render --


def _ffmpeg():
    return os.environ.get("PIPESTORY_FFMPEG") or shutil.which("ffmpeg")


@pytest.mark.skipif(not _ffmpeg(), reason="no ffmpeg (CI installs it)")
def test_a_small_real_render_has_the_right_size_and_length(tmp_path):
    ff = _ffmpeg()
    pic = _jpg(tmp_path / "a.jpg")
    p = reel.make_plan(_inp([_m(1, pics=1), _m(2, "funny", card={"big": "brb", "caption": ""})]), "9x16")
    p["slides"][1]["src"] = str(pic)
    p |= {"width": 180, "height": 320, "fps": 10}  # tiny and short: a few frames per slide
    for s in p["slides"]:
        s["dur"] = 1.2
    p["duration"] = round(1.2 * len(p["slides"]) - p["fade"] * (len(p["slides"]) - 1), 2)
    out = tmp_path / "r.mp4"
    r = reel.render(p, out, ff, tmp_path / "work")
    assert out.is_file() and r["bytes"] > 1000 and not (tmp_path / "work").exists()
    info = subprocess.run([ff, "-hide_banner", "-i", str(out)], capture_output=True, text=True).stderr
    assert re.search(r"Video: h264.*\b180x320\b", info) and re.search(r"Audio: aac", info)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    secs = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    assert abs(secs - p["duration"]) < 0.3
