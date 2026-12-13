"""UI-entered model keys. Only Windows encrypts them (user-scoped DPAPI).

Other systems use base64 storage in a file with mode 0600.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .store import replace_file

_LOCK = threading.Lock()
_CACHE: dict[tuple[Path, int, int], dict] = {}
_ZERO_WIDTH = str.maketrans("", "", "\u200b\u200c\u200d\u2060\ufeff")
_DECRYPT_ERROR = "已保存的密钥无法解密（可能换了 Windows 用户），请重新填写。"


if os.name == "nt":
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    _blob_ptr = ctypes.POINTER(_Blob)
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _protect = _crypt32.CryptProtectData
    _unprotect = _crypt32.CryptUnprotectData
    _protect.argtypes = [_blob_ptr, wintypes.LPCWSTR, _blob_ptr, ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, _blob_ptr]
    _unprotect.argtypes = [_blob_ptr, ctypes.POINTER(wintypes.LPWSTR), *_protect.argtypes[2:]]
    _protect.restype = _unprotect.restype = wintypes.BOOL
    _free = _kernel32.LocalFree
    _free.argtypes = [wintypes.HLOCAL]
    _free.restype = wintypes.HLOCAL
    _CRYPTPROTECT_UI_FORBIDDEN = 0x1

    def _blob(value: bytes) -> _Blob:
        return _Blob(len(value), (ctypes.c_ubyte * len(value)).from_buffer_copy(value))

    def _dpapi(value: bytes, *, encrypt: bool) -> bytes:
        source, entropy = _blob(value), _blob(b"research-desk/model-keys/v1")
        result = _Blob()
        fn = _protect if encrypt else _unprotect
        if not fn(ctypes.byref(source), None, ctypes.byref(entropy), None, None,
                  _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(result)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(result.data, result.size)
        finally:
            _free(result.data)


def clean(value: str) -> str:
    value = value.translate(_ZERO_WIDTH).strip()
    if value.startswith("rd_"):
        raise ValueError("这是研究台的访问令牌（rd_ 开头），不是模型的 API 密钥。")
    if re.search(r"[^\x21-\x7e]", value):
        raise ValueError("密钥里有空格、换行或中文字符，请重新复制一次。")
    if not 8 <= len(value) <= 512:
        raise ValueError("密钥长度不对，请确认复制完整。")
    return value


def _tail(value: str | None) -> str | None:
    return value[-4:] if value and len(value) >= 16 else None


def _decode(entry: dict) -> str:
    raw = base64.b64decode(entry["data"], validate=True)
    if entry["enc"] == "dpapi" and os.name == "nt":
        raw = _dpapi(raw, encrypt=False)
    elif entry["enc"] != "plain":
        raise ValueError(_DECRYPT_ERROR)
    return clean(raw.decode("ascii"))


def _entries(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and doc.get("version") == 1 and isinstance(doc.get("keys"), dict):
            return doc["keys"]
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    raise ValueError("无法读取已保存的密钥文件。")


def _saved(env: str) -> tuple[str | None, str | None, str | None]:
    path = config.DATA / "model_keys.json"
    try:
        stat = path.stat()
        signature = (path, stat.st_mtime_ns, stat.st_size)
        if signature not in _CACHE:
            _CACHE.clear()
            decoded = {}
            for name, entry in _entries(path).items():
                try:
                    decoded[name] = (_decode(entry), entry.get("saved_at"), None)
                except (KeyError, TypeError, ValueError, OSError):
                    decoded[name] = (None, None, _DECRYPT_ERROR)
            _CACHE[signature] = decoded
        return _CACHE[signature].get(env, (None, None, None))
    except FileNotFoundError:
        _CACHE.clear()
        return None, None, None
    except (ValueError, OSError):
        return None, None, _DECRYPT_ERROR


def _resolve(env: str):
    value, saved_at, error = _saved(env)
    if value:
        return value, "saved", saved_at, error
    value = os.environ.get(env, "").strip() or None
    return value, "env" if value else None, None, error


def saved(env: str) -> str | None:
    """Only a value saved in the UI, never one from the environment."""
    with _LOCK:
        return _saved(env)[0]


def get(env: str) -> str | None:
    with _LOCK:
        return _resolve(env)[0]


def _status(env: str) -> dict:
    value, source, saved_at, error = _resolve(env)
    return dict(env=env, set=bool(value), source=source, tail=_tail(value), saved_at=saved_at, error=error)


def status(env: str) -> dict:
    with _LOCK:
        return _status(env)


def _write(path: Path, entries: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    try:
        with tmp:
            if os.name != "nt":
                os.fchmod(tmp.fileno(), 0o600)
            json.dump({"version": 1, "keys": entries}, tmp)
        replace_file(tmp.name, path)
        _CACHE.clear()
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def save(env: str, value: str) -> dict:
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", env):
        raise ValueError("密钥环境变量名无效。")
    value = clean(value)
    raw = value.encode("ascii")
    encrypted = os.name == "nt"
    if encrypted:
        raw = _dpapi(raw, encrypt=True)
    entry = dict(enc="dpapi" if encrypted else "plain", data=base64.b64encode(raw).decode("ascii"),
                 tail=_tail(value), saved_at=datetime.now(timezone.utc).isoformat())
    with _LOCK:
        path = config.DATA / "model_keys.json"
        try:
            entries = _entries(path)
        except ValueError:
            # A damaged file must not lock the user out of entering a key: keep it aside and start a new one.
            path.replace(path.with_name(f"model_keys.unreadable-{datetime.now():%Y%m%d-%H%M%S}.json"))
            entries = {}
        entries[env] = entry
        _write(path, entries)
        return _status(env)


def delete(env: str) -> dict:
    with _LOCK:
        path = config.DATA / "model_keys.json"
        entries = _entries(path)
        if env in entries:
            del entries[env]
            _write(path, entries)
        return _status(env)
