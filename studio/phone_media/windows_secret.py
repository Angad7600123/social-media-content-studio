"""Protect local credentials with the current Windows user's DPAPI key."""
import ctypes
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]


def _call(data, decrypt=False):
    if not isinstance(data, bytes) or not data:
        raise ValueError('Secret is empty')
    raw = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = _Blob(len(data), raw)
    result = _Blob()
    crypt = ctypes.windll.crypt32
    if decrypt:
        ok = crypt.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result))
    else:
        ok = crypt.CryptProtectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result))
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        local_free = ctypes.windll.kernel32.LocalFree
        local_free.argtypes = [wintypes.HLOCAL]
        local_free.restype = wintypes.HLOCAL
        local_free(ctypes.cast(result.pbData, wintypes.HLOCAL))


def protect(data):
    return _call(data)


def unprotect(data):
    return _call(data, decrypt=True)
