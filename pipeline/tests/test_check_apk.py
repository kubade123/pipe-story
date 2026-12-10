"""tools/android-e2e/check_apk.py: the APK must carry arm64-v8a (real phones) and its
64-bit libraries must be 16 KB page aligned (v0.5.0 shipped 4 KB-aligned ones)."""

import struct
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "android-e2e"))
import check_apk  # noqa: E402


def elf(bits: int, align: int) -> bytes:
    """A minimal little-endian ELF with two PT_LOAD program headers."""
    if bits == 64:
        head = bytearray(64)
        head[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<Q", head, 0x20, 64)
        struct.pack_into("<HH", head, 0x36, 56, 2)
        ph = bytearray(56)
        struct.pack_into("<I", ph, 0, 1)
        struct.pack_into("<Q", ph, 48, align)
    else:
        head = bytearray(52)
        head[:6] = b"\x7fELF\x01\x01"
        struct.pack_into("<I", head, 0x1C, 52)
        struct.pack_into("<HH", head, 0x2A, 32, 2)
        ph = bytearray(32)
        struct.pack_into("<I", ph, 0, 1)
        struct.pack_into("<I", ph, 28, align)
    return bytes(head + ph + ph)


def apk(tmp_path, abis: dict, align64: int) -> str:
    p = tmp_path / "PipeStory.apk"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("AndroidManifest.xml", b"x")
        for abi, bits in abis.items():
            name = f"lib/{abi}/{check_apk.LIB}"
            data = elf(bits, align64 if bits == 64 else 0x1000)
            # stored, padded so the data starts on a 16 KB boundary (what zipalign -P 16 does)
            off = z.fp.tell() + 30 + len(name)
            pad = (-off) % 0x4000
            if 0 < pad < 4:
                pad += 0x4000
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_STORED
            if pad:
                info.extra = b"\xd9\xd9" + struct.pack("<H", pad - 4) + b"\x00" * (pad - 4)
            z.writestr(info, data)
    return str(p)


def test_good_apk_passes(tmp_path):
    assert check_apk.check(apk(tmp_path, check_apk.ABIS, 0x4000)) == []


def test_missing_arm64_fails(tmp_path):
    probs = check_apk.check(apk(tmp_path, {"armeabi-v7a": 32, "x86_64": 64}, 0x4000))
    assert probs == ["missing lib/arm64-v8a/libpipestory_companion_lib.so"]


def test_4k_aligned_libraries_fail(tmp_path):
    probs = check_apk.check(apk(tmp_path, check_apk.ABIS, 0x1000))
    assert len(probs) == 2 and all("need >= 0x4000" in p for p in probs)
    assert check_apk.load_alignments(elf(64, 0x4000)) == [0x4000, 0x4000]
