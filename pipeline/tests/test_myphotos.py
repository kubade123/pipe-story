"""0.13: the owner's own pictures in an episode (pipestory/myphotos.py): placement by
taken time, metadata stripped, GIFs kept animated, the Xbox Game Bar folder scan, and
captions (only caption text, scrubbed) reaching the storyteller. Simulated pictures only."""

import base64
import io
import json
import os
from datetime import date, datetime, timezone

import pytest
from PIL import Image

from pipestory import db, myphotos
from pipestory.cli import main
from pipestory.config import Config, Paths
from pipestory.narrator import facts
from pipestory.narrator.engine import build_input, user_message
from pipestory.narrator.template import template_episode
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

D = date(2026, 11, 27)
BEATS = [
    {"beat_id": "b-setup", "start": "09:05", "end": "10:40"},
    {"beat_id": "b-spiral", "start": "11:10", "end": "11:50"},
    {"beat_id": "b-turn", "start": "14:00", "end": "16:30"},
    {"beat_id": "b-late", "start": "23:10", "end": "01:30"},
]


def jpeg(w=3000, h=2000, taken="2026:11:27 14:42:10", gps=True) -> bytes:
    img = Image.new("RGB", (w, h), (40, 120, 200))
    ex = Image.Exif()
    if taken:
        ex.get_ifd(0x8769)[36867] = taken
    if gps:
        ex.get_ifd(0x8825).update({1: "S", 2: (6.0, 12.0, 30.0), 3: "E", 4: (106.0, 49.0, 0.0)})
    ex[0x010F] = "SimCam"
    b = io.BytesIO()
    img.save(b, format="JPEG", exif=ex.tobytes())
    return b.getvalue()


def gif(frames=4, edge=1200) -> bytes:
    fs = [Image.new("RGB", (edge, edge // 2), (i * 50, 80, 200 - i * 40)) for i in range(frames)]
    b = io.BytesIO()
    fs[0].save(b, format="GIF", save_all=True, append_images=fs[1:], duration=120, loop=0, comment=b"secret note")
    return b.getvalue()


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    h.mkdir()
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    (h / "pipestory.toml").write_text('timezone = "+07:00"\n', encoding="utf-8")
    return h


def write_episode(home, beats=BEATS):
    ep = Paths(home).episodes
    ep.mkdir(parents=True, exist_ok=True)
    (ep / f"{D}.json").write_text(json.dumps({"beats": beats, "acts": [{"beat_id": b["beat_id"]} for b in beats]}), encoding="utf-8")


# ----------------------------------------------------------------- placement --


def test_placement_by_time_inside_nearest_and_after_midnight():
    assert myphotos.place("09:30", BEATS) == "b-setup"
    assert myphotos.place("10:55", BEATS) == "b-setup"  # 15 min after setup ends, 15 before spiral: the earlier one on a tie
    assert myphotos.place("11:00", BEATS) == "b-spiral"
    assert myphotos.place("12:00", BEATS) == "b-spiral"
    assert myphotos.place("17:45", BEATS) == "b-turn"
    assert myphotos.place("00:20", BEATS) == "b-late"  # after midnight belongs to the same story day
    assert myphotos.place("03:50", BEATS) == "b-late"
    assert myphotos.place("04:10", BEATS) == "b-setup"  # just after the day start: the first act
    assert myphotos.place(None, BEATS) == "b-setup"
    assert myphotos.place("12:00", []) is None
    assert myphotos.day_minute("03:59") == 1439 and myphotos.day_minute("04:00") == 0


def test_owner_choice_persists_and_falls_back_when_the_act_is_gone(home):
    write_episode(home)
    cfg = Config.load(home)
    p = myphotos.add(home, cfg, D, jpeg(taken="2026:11:27 14:42:10"), "file")
    assert myphotos.placed(home, cfg, D)[0]["beat_id"] == "b-turn"
    myphotos.move(home, D, p["photo_id"], "b-setup")
    got = myphotos.placed(home, cfg, D)[0]
    assert got["beat_id"] == "b-setup" and got["placed_by"] == "owner"
    write_episode(home, [b for b in BEATS if b["beat_id"] != "b-setup"])  # rewritten without that act
    assert myphotos.placed(home, cfg, D)[0]["beat_id"] == "b-turn"
    myphotos.move(home, D, p["photo_id"], None)
    assert myphotos.load(home, D)["photos"][0]["beat_id"] is None


# -------------------------------------------------------------------- images --


def test_metadata_stripped_downscaled_and_exif_time_used(home):
    cfg = Config.load(home)
    p = myphotos.add(home, cfg, D, jpeg(), "drop", file_time=0)
    assert p["taken_local"] == "2026-11-27T14:42" and p["taken_from"] == "exif"
    out = (myphotos.folder(home, D) / p["file"]).read_bytes()
    img = Image.open(io.BytesIO(out))
    assert max(img.size) == myphotos.MAX_EDGE and p["width"] == 2048
    assert not img.getexif() and b"SimCam" not in out and b"Exif" not in out  # GPS and every other tag are gone


def test_no_exif_uses_the_file_time(home):
    cfg = Config.load(home)
    b = io.BytesIO()
    Image.new("RGB", (64, 48), (1, 2, 3)).save(b, format="PNG")
    t = datetime(2026, 11, 27, 13, 5, tzinfo=timezone.utc).timestamp()  # 13:05Z = 20:05 at +07:00
    p = myphotos.add(home, cfg, D, b.getvalue(), "paste", file_time=t)
    assert p["taken_local"] == "2026-11-27T20:05" and p["taken_from"] == "file" and p["file"].endswith(".png")


def test_gifs_stay_animated_and_lose_comments(home):
    cfg = Config.load(home)
    p = myphotos.add(home, cfg, D, gif(), "file")
    out = (myphotos.folder(home, D) / p["file"]).read_bytes()
    img = Image.open(io.BytesIO(out))
    assert p["animated"] and p["file"].endswith(".gif") and img.n_frames == 4 and max(img.size) == myphotos.MAX_GIF_EDGE
    assert b"secret note" not in out


def test_not_a_picture_and_the_limit(home):
    cfg = Config.load(home)
    with pytest.raises(myphotos.PhotoError, match="err_not_picture"):
        myphotos.add(home, cfg, D, b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64, "file")  # a video
    small = jpeg(40, 30)
    for _ in range(myphotos.MAX_PER_EPISODE):
        myphotos.add(home, cfg, D, small, "file")
    with pytest.raises(myphotos.PhotoError, match="err_full"):
        myphotos.add(home, cfg, D, small, "file")
    first = myphotos.load(home, D)["photos"][0]
    assert myphotos.remove(home, D, first["photo_id"])
    assert not (myphotos.folder(home, D) / first["file"]).exists()
    assert len(myphotos.load(home, D)["photos"]) == myphotos.MAX_PER_EPISODE - 1


# ------------------------------------------------------------- Xbox Game Bar --


def test_gamebar_scan_takes_the_days_pictures_and_ignores_videos(home, tmp_path, monkeypatch):
    caps = tmp_path / "Videos" / "Captures"
    caps.mkdir(parents=True)
    monkeypatch.setenv("PIPESTORY_GAMEBAR_DIR", str(caps))
    cfg = Config.load(home)

    def put(name, when: datetime, data=None):
        f = caps / name
        if data is None:
            b = io.BytesIO()
            Image.new("RGB", (320, 180), (200, 30, 30)).save(b, format="PNG")
            data = b.getvalue()
        f.write_bytes(data)
        ts = when.replace(tzinfo=timezone.utc).timestamp()
        os.utime(f, (ts, ts))

    # times are UTC; the day is 04:00 -> 04:00 at +07:00 = 2026-11-26 21:00Z -> 2026-11-27 21:00Z
    put("Skyrunner 2026-11-27 20-14-03.png", datetime(2026, 11, 27, 13, 14))
    put("Skyrunner 2026-11-28 02-10-00.png", datetime(2026, 11, 27, 19, 10))  # after midnight: same story day
    put("Skyrunner 2026-11-27 20-15-00.mp4", datetime(2026, 11, 27, 13, 15), b"\x00\x00\x00\x18ftypmp42")
    put("Skyrunner 2026-11-26 20-00-00.png", datetime(2026, 11, 26, 13, 0))  # the day before
    put("notes.txt", datetime(2026, 11, 27, 13, 0), b"hello")
    (caps / "sub").mkdir()

    found = myphotos.scan_gamebar(caps, cfg, D)
    assert [s["name"] for s in found] == ["Skyrunner 2026-11-27 20-14-03.png", "Skyrunner 2026-11-28 02-10-00.png"]
    assert found[0]["taken_local"] == "2026-11-27T20:14"

    sug = myphotos.suggestions(home, cfg, D)
    assert len(sug) == 2 and sug[0]["thumb"].startswith("data:image/jpeg;base64,")
    p = myphotos.add_gamebar(home, cfg, D, sug[0]["name"])
    assert p["source"] == "gamebar" and p["taken_local"] == "2026-11-27T20:14"
    myphotos.dismiss(home, D, sug[1]["name"])
    assert myphotos.suggestions(home, cfg, D) == []  # added and dismissed ones are not suggested again
    with pytest.raises(myphotos.PhotoError):
        myphotos.add_gamebar(home, cfg, D, "Skyrunner 2026-11-27 20-15-00.mp4")  # videos are never offered
    with pytest.raises(myphotos.PhotoError):
        myphotos.add_gamebar(home, cfg, D, "..\\..\\pipestory.toml")  # only names the scan offered


def test_no_gamebar_folder_off_windows(monkeypatch):
    monkeypatch.delenv("PIPESTORY_GAMEBAR_DIR", raising=False)
    if os.name != "nt":
        assert myphotos.gamebar_dir() is None


# --------------------------------------------------------- the storyteller --


@pytest.fixture
def sim_home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    return h


def test_caption_reaches_the_storyteller_scrubbed_without_image_data(sim_home):
    simulate(sim_home, "screenshot-day", D, 1)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), episode=False)
    cfg = Config.load(sim_home)
    con = db.connect(Paths(sim_home).db)
    try:
        beats = build_input(con, cfg, D, "roast", 1, sim_home)["beats"]
        at = beats[1]["start"]
        y, mo, dd = D.isoformat().split("-")
        p = myphotos.add(sim_home, cfg, D, jpeg(400, 300, taken=f"{y}:{mo}:{dd} {at}:00"), "file")
        myphotos.add(sim_home, cfg, D, jpeg(400, 300), "file")  # no caption: never sent
        myphotos.set_caption(sim_home, D, p["photo_id"], "Won 3 rounds, told budi@example.com")
        inp = build_input(con, cfg, D, "roast", 1, sim_home)
    finally:
        con.close()
    mine = [(b["beat_id"], x) for b in inp["beats"] for x in b.get("owner_photos", [])]
    assert len(mine) == 1 and mine[0][0] == beats[1]["beat_id"]
    assert mine[0][1] == {"time": at, "caption": "Won 3 rounds, told [email]"}
    msg = user_message(inp)
    assert "Won 3 rounds" in msg and "budi@example.com" not in msg
    for leak in ("mine-", ".jpg", "base64", "data:image", "/9j/", str(sim_home)):
        assert leak not in msg
    ep = template_episode(inp)  # the template weaves it in too, and the fact checker accepts it
    act = next(a for a in ep["acts"] if a["beat_id"] == beats[1]["beat_id"])
    assert any("Won 3 rounds" in x for x in act["paragraphs"])
    assert facts.check_episode(ep, inp) == []


def test_cli_add_caption_move_delete(home, capsys):
    write_episode(home)
    data = base64.b64encode(jpeg(200, 100)).decode()
    import sys

    def cli(args, stdin=""):
        sys.stdin = io.StringIO(stdin)
        try:
            code = main(["photos", *args, "--date", D.isoformat()])
        finally:
            sys.stdin = sys.__stdin__
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    code, r = cli(["add", "--source", "paste"], data)
    assert code == 0 and r["ok"] and r["photo"]["source"] == "paste"
    pid = r["photo"]["photo_id"]
    assert cli(["caption", "--id", pid], "  the  boss fight  ")[1]["photo"]["caption"] == "the boss fight"
    assert cli(["move", "--id", pid, "--beat", "b-late"])[1]["ok"]
    code, r = cli(["mine", "--no-suggestions"])
    assert r["photos"][0]["beat_id"] == "b-late" and r["photos"][0]["placed_by"] == "owner" and r["max"] == 12
    assert cli(["add"], "bm90IGEgcGljdHVyZQ==") == (2, {"ok": False, "error": "ui.photos.err_not_picture"})
    assert cli(["delete", "--id", pid])[1]["ok"]
    assert cli(["mine", "--no-suggestions"])[1]["photos"] == []


# ------------------------------------------------ pictures shared from the phone --


def drop_phone_picture(home, stem="phone-20261127T120000Z-0be1c2d3", caption="lunch", raw=None, day=D):
    d = home / "media" / str(day) / "phone-photos"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{stem}.jpg").write_bytes(raw if raw is not None else jpeg(taken=None, gps=False))
    (d / f"{stem}.json").write_text(json.dumps({"v": 1, "note_id": "android-1-" + stem, "kind": "photo", "recorded_utc": "2026-11-27T12:00:00Z",
                                                "story_date": str(day), "image": f"{stem}.jpg", "caption": caption}), encoding="utf-8")
    return d


def test_phone_pictures_join_the_day_and_are_cleaned_up(home):
    cfg = Config.load(home)
    d = drop_phone_picture(home)
    assert myphotos.ingest_phone(home, cfg, D) == {"added": 1, "dropped": 0}
    p = myphotos.load(home, D)["photos"]
    assert len(p) == 1 and p[0]["caption"] == "lunch" and p[0]["taken_local"] == "2026-11-27T19:00"
    assert not list(d.glob("*.jpg")) and not list(d.glob("*.json")) and (d / "phone-20261127T120000Z-0be1c2d3.done").exists()
    assert myphotos.ingest_phone(home, cfg, D) == {"added": 0, "dropped": 0}  # nothing is added twice


def test_a_phone_file_that_is_not_a_picture_is_dropped_not_retried(home):
    cfg = Config.load(home)
    d = drop_phone_picture(home, raw=b"not a picture")
    assert myphotos.ingest_phone(home, cfg, D) == {"added": 0, "dropped": 1}
    assert myphotos.load(home, D)["photos"] == [] and not list(d.glob("*.json"))
