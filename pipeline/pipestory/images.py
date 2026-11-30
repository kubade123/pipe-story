"""Small image helpers without dependencies: PNG encoding, data URIs, and (on
Windows) the icon of an .exe via the Win32 API (ctypes). Used for the generated
snapshot cards (M3); nothing here ever reaches an LLM."""

from __future__ import annotations

import base64
import struct
import sys
import zlib
from pathlib import Path

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    """RGBA bytes (row-major) -> PNG file bytes."""
    if len(rgba) != width * height * 4:
        raise ValueError("pixel buffer has the wrong size")
    raw = b"".join(b"\x00" + rgba[y * width * 4 : (y + 1) * width * 4] for y in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return PNG_MAGIC + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def solid_png(size: int, rgb: tuple[int, int, int], letter_mask: list[str] | None = None) -> bytes:
    """A square icon in one color (tests, simulated favicons); `letter_mask` rows
    of '#'/'.' draw a white glyph scaled to the icon."""
    px = bytearray()
    for y in range(size):
        for x in range(size):
            on = False
            if letter_mask:
                ry, rx = y * len(letter_mask) // size, x * len(letter_mask[0]) // size
                on = letter_mask[ry][rx] == "#"
            px += bytes((255, 255, 255, 255)) if on else bytes((*rgb, 255))
    return png_rgba(size, size, bytes(px))


def data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def is_png(b: bytes | None) -> bool:
    return bool(b) and b[:8] == PNG_MAGIC


# ---------------------------------------------------------- Windows icons --


def exe_icon_png(path: str, size: int = 32) -> bytes | None:
    """The large icon of an executable as PNG (Windows only; None elsewhere or
    when the file has no icon)."""
    if sys.platform != "win32" or not Path(path).exists():
        return None
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    shell32, user32, gdi32 = ctypes.windll.shell32, ctypes.windll.user32, ctypes.windll.gdi32

    class ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]  # fmt: skip

    shell32.ExtractIconExW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON), wintypes.UINT]
    shell32.ExtractIconExW.restype = wintypes.UINT
    user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]

    large = wintypes.HICON()
    if shell32.ExtractIconExW(path, 0, ctypes.byref(large), None, 1) == 0 or not large:
        return None
    info = ICONINFO()
    hdc = None
    try:
        if not user32.GetIconInfo(large, ctypes.byref(info)) or not info.hbmColor:
            return None
        hdc = user32.GetDC(None)

        def bits(bmp) -> bytes | None:
            bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), size, -size, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(size * size * 4)
            # the BITMAPINFO buffer needs room for colour masks after the header
            bmi = ctypes.create_string_buffer(ctypes.sizeof(BITMAPINFOHEADER) + 16)
            ctypes.memmove(bmi, ctypes.byref(bih), ctypes.sizeof(BITMAPINFOHEADER))
            if gdi32.GetDIBits(hdc, bmp, 0, size, buf, bmi, 0) == 0:
                return None
            return buf.raw

        color = bits(info.hbmColor)
        if not color:
            return None
        mask = bits(info.hbmMask) if info.hbmMask else None
        has_alpha = any(color[i + 3] for i in range(0, len(color), 4))
        out = bytearray()
        for i in range(0, len(color), 4):
            b, g, r, a = color[i : i + 4]
            if not has_alpha:
                a = 0 if (mask and mask[i] > 127) else 255
            out += bytes((r, g, b, a))
        return png_rgba(size, size, bytes(out))
    finally:
        for h in (info.hbmColor, info.hbmMask):
            if h:
                gdi32.DeleteObject(h)
        if hdc:
            user32.ReleaseDC(None, hdc)
        user32.DestroyIcon(large)
