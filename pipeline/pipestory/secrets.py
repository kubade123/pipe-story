"""API keys in Windows Credential Manager (never in pipestory.toml).

Target names: `PipeStory/llm/<provider>`. Windows uses CredWriteW/CredReadW via
ctypes (no extra dependency). Elsewhere there is no store, except a JSON file
named by PIPESTORY_SECRET_FILE, used by the tests."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PREFIX = "PipeStory/llm/"


class SecretStoreError(Exception):
    pass


def target(provider: str) -> str:
    return PREFIX + provider


# ------------------------------------------------------------- test file ---


def _file() -> Path | None:
    p = os.environ.get("PIPESTORY_SECRET_FILE")
    return Path(p) if p else None


def _file_load(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# --------------------------------------------------------------- windows ---


def _win():
    import ctypes
    from ctypes import wintypes

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIAL), wintypes.DWORD]
    adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
    adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    adv.CredFree.argtypes = [ctypes.c_void_p]
    return ctypes, CREDENTIAL, adv


CRED_TYPE_GENERIC, CRED_PERSIST_LOCAL_MACHINE, ERROR_NOT_FOUND = 1, 2, 1168


def set_secret(provider: str, value: str) -> None:
    value = (value or "").strip()
    if not value:
        raise SecretStoreError("the key is empty")
    f = _file()
    if f:
        d = _file_load(f)
        d[target(provider)] = value
        f.write_text(json.dumps(d), encoding="utf-8")
        return
    if sys.platform != "win32":
        raise SecretStoreError("storing keys is only supported on Windows (Credential Manager); use an environment variable instead")
    ctypes, CREDENTIAL, adv = _win()
    blob = value.encode("utf-16-le")
    buf = ctypes.create_string_buffer(blob, len(blob))
    c = CREDENTIAL()
    c.Type = CRED_TYPE_GENERIC
    c.TargetName = target(provider)
    c.UserName = "PipeStory"
    c.Comment = "API key for the PipeStory storyteller"
    c.CredentialBlobSize = len(blob)
    c.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))
    c.Persist = CRED_PERSIST_LOCAL_MACHINE
    if not adv.CredWriteW(ctypes.byref(c), 0):
        raise SecretStoreError(f"Windows Credential Manager refused the key (error {ctypes.get_last_error()})")


def get_secret(provider: str) -> str | None:
    f = _file()
    if f:
        return _file_load(f).get(target(provider))
    if sys.platform != "win32":
        return None
    try:
        ctypes, CREDENTIAL, adv = _win()
        p = ctypes.POINTER(CREDENTIAL)()
        if not adv.CredReadW(target(provider), CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
            return None
        try:
            n = p.contents.CredentialBlobSize
            raw = ctypes.string_at(p.contents.CredentialBlob, n)
            return raw.decode("utf-16-le") or None
        finally:
            adv.CredFree(p)
    except (OSError, AttributeError, ValueError):
        return None


def delete_secret(provider: str) -> bool:
    f = _file()
    if f:
        d = _file_load(f)
        had = d.pop(target(provider), None) is not None
        f.write_text(json.dumps(d), encoding="utf-8")
        return had
    if sys.platform != "win32":
        return False
    ctypes, _, adv = _win()
    return bool(adv.CredDeleteW(target(provider), CRED_TYPE_GENERIC, 0))
