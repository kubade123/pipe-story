"""Local speech-to-text with whisper.cpp (M4, PRD §5.4, FR-09).

Nothing is bundled: on first use `pipestory voice setup` downloads the
whisper.cpp command-line build and one model into `<data>/whisper/`, with
progress and the size stated up front, and checks every file against a pinned
SHA-256. Transcription runs `whisper-cli` on a 16 kHz WAV at low priority
(below-normal on Windows, nice 10 elsewhere), language detected (English and
Indonesian are what PipeStory is tested with). Audio never leaves the PC.

Engine `fake` (tests, CI without network): reads `<audio stem>.fake-transcript.txt`."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .transcript import fake_words, words_from_tokens

WHISPER_RELEASE = "b5454"  # ggml-org/whisper.cpp, 2026-10-06
BINARIES = {
    "win32": {
        "url": f"https://github.com/ggml-org/whisper.cpp/releases/download/{WHISPER_RELEASE}/whisper-bin-x64.zip",
        "sha256": "6ba69e3482d7826214f90a6a9c84ca07782aec1e1d0c6a7c30c994fd5d816ccb",
        "size": 8_928_640,
        "exe": "whisper-cli.exe",
    },
    "linux": {
        "url": f"https://github.com/ggml-org/whisper.cpp/releases/download/{WHISPER_RELEASE}/whisper-bin-ubuntu-x64.tar.gz",
        "sha256": "a72becf15d7917f990f6313867a52638b82b7f9ef237fb0c980dac56a135781c",
        "size": 10_364_195,
        "exe": "whisper-cli",
    },
}
MODELS = {
    "tiny": {"sha256": "be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21", "size": 77_691_713, "label": "tiny (78 MB, fastest, rough)"},
    "base": {"sha256": "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe", "size": 147_951_465, "label": "base (148 MB)"},
    "small": {"sha256": "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b", "size": 487_601_967, "label": "small (488 MB, recommended)"},
}
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{name}.bin"
DEFAULT_MODEL = "small"


class WhisperError(Exception):
    """Worded for the owner."""


@dataclass
class Transcript:
    text: str
    language: str | None
    model: str
    engine: str
    words: list | None = None  # [{w, start, end}] in seconds (word timing, local only)

    def to_json(self) -> dict:
        d = {"text": self.text, "language": self.language, "model": self.model, "engine": self.engine}
        if self.words:
            d["words"] = self.words
        return d


def platform_key() -> str:
    return "win32" if sys.platform == "win32" else "linux"


def whisper_dir(home: Path) -> Path:
    return home / "whisper"


def model_path(home: Path, model: str) -> Path:
    return whisper_dir(home) / f"ggml-{model}.bin"


def exe_path(home: Path) -> Path:
    return whisper_dir(home) / "bin" / BINARIES[platform_key()]["exe"]


def status(home: Path, model: str) -> dict:
    m = MODELS.get(model) or MODELS[DEFAULT_MODEL]
    have_bin, have_model = exe_path(home).exists(), model_path(home, model).exists()
    need = (0 if have_bin else BINARIES[platform_key()]["size"]) + (0 if have_model else m["size"])
    return {
        "ready": have_bin and have_model,
        "engine": "whisper.cpp",
        "model": model,
        "model_label": m["label"],
        "binary": have_bin,
        "model_file": have_model,
        "download_mb": round(need / 1e6),
        "models": {k: v["label"] for k, v in MODELS.items()},
        "installed_models": [k for k in MODELS if model_path(home, k).exists()],
    }


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path, sha256: str, size: int, label: str, progress) -> None:
    """Download to dest (via .part), reporting progress; verify SHA-256."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "PipeStory"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, part.open("wb") as f:
            total = int(r.headers.get("Content-Length") or size)
            done, last = 0, -1
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                pct = int(done * 100 / max(total, 1))
                if pct != last:
                    progress({"what": label, "done_mb": round(done / 1e6, 1), "total_mb": round(total / 1e6, 1), "pct": pct})
                    last = pct
    except OSError as e:
        part.unlink(missing_ok=True)
        raise WhisperError(f"Could not download {label} ({e}). Check the internet connection and try again.") from e
    got = _sha256(part)
    if got != sha256:
        part.unlink(missing_ok=True)
        raise WhisperError(f"The downloaded {label} is damaged (checksum {got[:12]}… instead of {sha256[:12]}…); nothing was installed. Try again.")
    os.replace(part, dest)


def setup(home: Path, model: str, progress=lambda e: None) -> dict:
    """Download what is missing: the whisper.cpp build and the model."""
    if model not in MODELS:
        raise WhisperError(f"Unknown speech model {model!r}; choose {', '.join(MODELS)}.")
    b = BINARIES[platform_key()]
    if not exe_path(home).exists():
        tmp = Path(tempfile.mkdtemp(prefix="pipestory-whisper-"))
        try:
            arc = tmp / Path(b["url"]).name
            download(b["url"], arc, b["sha256"], b["size"], f"speech engine (whisper.cpp {WHISPER_RELEASE}, {round(b['size'] / 1e6)} MB)", progress)
            out = whisper_dir(home) / "bin"
            out.mkdir(parents=True, exist_ok=True)
            if arc.suffix == ".zip":
                with zipfile.ZipFile(arc) as z:
                    for i in z.infolist():
                        name = Path(i.filename).name
                        if name == b["exe"] or name.lower().endswith(".dll"):
                            (out / name).write_bytes(z.read(i))
            else:
                with tarfile.open(arc) as t:
                    for m in t.getmembers():
                        name = Path(m.name).name
                        if (m.isfile() or m.issym() or m.islnk()) and (name == b["exe"] or ".so" in name):  # links: libwhisper.so.1 -> ...
                            f = t.extractfile(m)
                            if f is None:
                                continue
                            (out / name).write_bytes(f.read())
                (out / b["exe"]).chmod(0o755)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    m = MODELS[model]
    if not model_path(home, model).exists():
        download(MODEL_URL.format(name=model), model_path(home, model), m["sha256"], m["size"], f"speech model {m['label']}", progress)
    return status(home, model)


def _low_priority() -> dict:
    if sys.platform == "win32":
        return {"creationflags": 0x00004000 | getattr(subprocess, "CREATE_NO_WINDOW", 0)}  # BELOW_NORMAL_PRIORITY_CLASS
    return {"preexec_fn": lambda: os.nice(10)}


_PCT = re.compile(rb"progress =\s*(\d+)%")


def _run_whisper(cmd, cwd, env, progress):
    """Run whisper.cpp, forwarding its `-pp` progress lines; returns an object with returncode and stderr."""
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=str(cwd), env=env, **_low_priority())
    timer = threading.Timer(1800, p.kill)
    timer.start()
    tail: list[bytes] = []
    try:
        for line in p.stderr:  # type: ignore[union-attr]
            m = _PCT.search(line)
            if m:
                if progress:
                    progress(int(m.group(1)))
            elif line.strip():
                tail = (tail + [line])[-5:]
        p.wait()
    finally:
        timer.cancel()
    return subprocess.CompletedProcess(cmd, p.returncode, b"", b"".join(tail))


def transcribe(home: Path, wav: Path, model: str, language: str | None = None, engine: str = "whisper.cpp", progress=None) -> Transcript:
    """`progress(pct)` is called with 0-100 as whisper.cpp reports it (-pp)."""
    if engine == "fake":
        fake = wav.parent / (wav.name.split(".")[0] + ".fake-transcript.txt")
        text = fake.read_text(encoding="utf-8").strip() if fake.exists() else ""
        return Transcript(text, language or "en", "fake", "fake", fake_words(text))
    exe, mp = exe_path(home), model_path(home, model)
    if not exe.exists() or not mp.exists():
        raise WhisperError(f"The speech model is not installed yet: download it first ({MODELS[model]['label']}).")
    out = Path(tempfile.mkdtemp(prefix="pipestory-stt-"))
    try:
        threads = str(max(1, (os.cpu_count() or 2) // 2))
        cmd = [str(exe), "-m", str(mp), "-f", str(wav), "-l", language or "auto", "-ojf", "-of", str(out / "t"), "-np", "-pp", "-t", threads]
        env = dict(os.environ)
        if sys.platform != "win32":
            env["LD_LIBRARY_PATH"] = str(exe.parent) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        r = _run_whisper(cmd, exe.parent, env, progress)
        js = out / "t.json"
        if r.returncode != 0 or not js.exists():
            err = (r.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or ["no output"]
            raise WhisperError(f"Transcription failed: {err[0][:200]}")
        data = json.loads(js.read_bytes().decode("utf-8", "replace"))
        text = " ".join(s.get("text", "").strip() for s in data.get("transcription", [])).strip()
        text = " ".join(text.split())
        tokens = [tk for seg in data.get("transcription", []) for tk in seg.get("tokens", [])]
        return Transcript(text, (data.get("result") or {}).get("language"), model, "whisper.cpp", words_from_tokens(tokens) or None)
    finally:
        shutil.rmtree(out, ignore_errors=True)
