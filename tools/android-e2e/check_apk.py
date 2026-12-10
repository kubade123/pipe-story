"""Checks on a built PipeStory APK (CI `apk` job; docs/TESTING-ANDROID.md).

    python tools/android-e2e/check_apk.py dist-apk/PipeStory.apk

* native library for arm64-v8a (real phones, e.g. the owner's Poco X6 Pro), armeabi-v7a
  and x86_64 (emulators);
* 64-bit libraries 16 KB page aligned (ELF LOAD p_align >= 0x4000) and stored
  uncompressed at a 16 KB-aligned offset, so they load on 16 KB-page Android 15+ devices;
* exits 1 with every problem listed."""

from __future__ import annotations

import struct
import sys
import zipfile

LIB = "libpipestory_companion_lib.so"
ABIS = {"arm64-v8a": 64, "armeabi-v7a": 32, "x86_64": 64}
PAGE_16K = 0x4000


def load_alignments(elf: bytes) -> list[int]:
    """p_align of every PT_LOAD segment of an ELF file."""
    if elf[:4] != b"\x7fELF":
        raise ValueError("not an ELF file")
    is64 = elf[4] == 2
    end = "<" if elf[5] == 1 else ">"
    if is64:
        phoff, = struct.unpack_from(end + "Q", elf, 0x20)
        phentsize, phnum = struct.unpack_from(end + "HH", elf, 0x36)
    else:
        phoff, = struct.unpack_from(end + "I", elf, 0x1C)
        phentsize, phnum = struct.unpack_from(end + "HH", elf, 0x2A)
    out = []
    for i in range(phnum):
        off = phoff + i * phentsize
        p_type, = struct.unpack_from(end + "I", elf, off)
        if p_type != 1:  # PT_LOAD
            continue
        align = struct.unpack_from(end + "Q", elf, off + 48)[0] if is64 else struct.unpack_from(end + "I", elf, off + 28)[0]
        out.append(align)
    return out


def check(apk: str) -> list[str]:
    problems = []
    with zipfile.ZipFile(apk) as z:
        names = {i.filename: i for i in z.infolist()}
        for abi, bits in ABIS.items():
            name = f"lib/{abi}/{LIB}"
            info = names.get(name)
            if not info:
                problems.append(f"missing {name}")
                continue
            if bits == 64:
                aligns = load_alignments(z.read(name))
                if not aligns or min(aligns) < PAGE_16K:
                    problems.append(f"{name}: LOAD segments aligned to {[hex(a) for a in aligns]}, need >= 0x4000 (16 KB pages)")
                if info.compress_type != zipfile.ZIP_STORED:
                    problems.append(f"{name}: compressed in the APK (must be stored)")
                else:
                    z.fp.seek(info.header_offset)
                    hdr = z.fp.read(30)  # local file header: its extra field may differ from the central one
                    n_len, x_len = struct.unpack("<HH", hdr[26:30])
                    data_off = info.header_offset + 30 + n_len + x_len
                    if data_off % PAGE_16K:
                        problems.append(f"{name}: stored at offset {data_off}, not 16 KB aligned")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    problems = check(argv[0])
    for p in problems:
        print(f"APK CHECK FAILED: {p}")
    if not problems:
        print(f"APK check OK: {', '.join(ABIS)} present; 64-bit libraries 16 KB aligned")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
