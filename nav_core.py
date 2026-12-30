"""Crimson Desert navigation data reader.

Locked to one game build and strictly read-only: the game process is opened
without any right to write to it, and game files are never changed.
"""
import ctypes as C
import ctypes.wintypes as W
import math
import os
import re
import struct
import time

from i18n import Msg
from gamemap import GameMap

EXE_NAME = "CrimsonDesert.exe"
BUILD_TIMESTAMP = 0x6A57BEBD  # exe 1.0.0.2079, game 1.14.00

XYZ_RE = re.compile(rb"\xC5\xFB\x11\x05(.{4})\x8B\x44\x24\x28\x89\x05(.{4})", re.S)


class NavError(Exception):
    def __init__(self, text, **values):
        self.msg = Msg(text, **values)
        super().__init__(str(self.msg))


def parse_header(hdr):
    """Return (timestamp, first executable section RVA, its size)."""
    pe = struct.unpack_from("<I", hdr, 0x3C)[0]
    if hdr[pe:pe + 4] != b"PE\0\0":
        raise NavError("Not a valid game executable")
    count, stamp = struct.unpack_from("<HI", hdr, pe + 6)
    opt = struct.unpack_from("<H", hdr, pe + 20)[0]
    for i in range(count):
        o = pe + 24 + opt + 40 * i
        vsize, va, rsize, raw = struct.unpack_from("<IIII", hdr, o + 8)
        if struct.unpack_from("<I", hdr, o + 36)[0] & 0x20000000:
            return stamp, va, vsize, raw
    raise NavError("Code section not found")


def find_position(code, va):
    """RVA of the player position. Fails closed on any surprise."""
    hits = list(XYZ_RE.finditer(code))
    if len(hits) != 1:
        raise NavError("The player position was not found in this game file")
    m = hits[0]
    xy = va + m.start() + 8 + struct.unpack("<i", m[1])[0]
    z = va + m.end() + struct.unpack("<i", m[2])[0]
    if z != xy + 8:
        raise NavError("Position addresses are not contiguous; refusing to use them")
    return xy


def guide(pos, marker, heading):
    """Return (distance, turn); turn is degrees clockwise from the view direction.

    Either is None when its inputs are missing. Bearing 0 is +Z, 90 is +X.
    """
    if pos is None or marker is None:
        return None, None
    dx, dz = marker[0] - pos[0], marker[2] - pos[2]
    dist = math.hypot(dx, dz)
    if heading is None:
        return dist, None
    return dist, (math.degrees(math.atan2(dx, dz)) - heading + 180) % 360 - 180


k32 = C.WinDLL("kernel32", use_last_error=True)


class PROCESSENTRY32W(C.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("pid", W.DWORD),
                ("heap", C.c_size_t), ("module", W.DWORD), ("threads", W.DWORD),
                ("parent", W.DWORD), ("pri", W.LONG), ("flags", W.DWORD),
                ("name", W.WCHAR * 260)]


class MODULEENTRY32W(C.Structure):
    _fields_ = [("dwSize", W.DWORD), ("mid", W.DWORD), ("pid", W.DWORD),
                ("g", W.DWORD), ("p", W.DWORD), ("base", C.c_void_p),
                ("size", W.DWORD), ("h", W.HMODULE), ("name", W.WCHAR * 256),
                ("path", W.WCHAR * 260)]


class MBI(C.Structure):
    _fields_ = [("base", C.c_size_t), ("abase", C.c_size_t), ("aprot", W.DWORD),
                ("part", W.WORD), ("size", C.c_size_t), ("state", W.DWORD),
                ("prot", W.DWORD), ("type", W.DWORD)]


def _sig(name, res, *args):
    f = getattr(k32, name)
    f.restype, f.argtypes = res, args
    return f


_snap = _sig("CreateToolhelp32Snapshot", W.HANDLE, W.DWORD, W.DWORD)
_p1 = _sig("Process32FirstW", W.BOOL, W.HANDLE, C.c_void_p)
_p2 = _sig("Process32NextW", W.BOOL, W.HANDLE, C.c_void_p)
_m1 = _sig("Module32FirstW", W.BOOL, W.HANDLE, C.c_void_p)
_m2 = _sig("Module32NextW", W.BOOL, W.HANDLE, C.c_void_p)
_close = _sig("CloseHandle", W.BOOL, W.HANDLE)
_open = _sig("OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
_wait = _sig("WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
_rpm = _sig("ReadProcessMemory", W.BOOL, W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p)
_query = _sig("VirtualQueryEx", C.c_size_t, W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t)


def _entries(flag, pid, struct_type, first, nxt):
    h = _snap(flag, pid)
    if h in (None, W.HANDLE(-1).value):
        return []
    out, e = [], struct_type()
    e.dwSize = C.sizeof(e)
    try:
        ok = first(h, C.byref(e))
        while ok and len(out) < 200000:
            out.append(struct_type.from_buffer_copy(e))
            ok = nxt(h, C.byref(e))
    finally:
        _close(h)
    return out


def find_pid():
    for e in _entries(2, 0, PROCESSENTRY32W, _p1, _p2):
        if e.name.lower() == EXE_NAME.lower():
            return e.pid
    return None


class Remote:
    def __init__(self, pid):
        self.pid = pid
        self.h = _open(0x0010 | 0x0400 | 0x00100000, False, pid)
        if not self.h:
            raise NavError("Cannot open the game process (error {code}). Try running as administrator",
                           code=C.get_last_error())

    def alive(self):
        return bool(self.h) and _wait(self.h, 0) == 0x102

    def close(self):
        if self.h:
            _close(self.h)
            self.h = None

    def read(self, addr, size):
        buf, got = (C.c_char * size)(), C.c_size_t()
        if not _rpm(self.h, addr, buf, size, C.byref(got)) or got.value != size:
            raise NavError("Memory read failed at {addr} (error {code})", addr=hex(addr), code=C.get_last_error())
        return buf.raw

    def try_read(self, addr, size):
        """Like read, but returns None when the memory is not readable."""
        buf, got = (C.c_char * size)(), C.c_size_t()
        return buf.raw if _rpm(self.h, addr, buf, size, C.byref(got)) and got.value == size else None

    def heap(self, stop, chunk=1 << 22):
        """Yield (address, bytes) of all private read-write memory until stop is set."""
        addr, info = 0, MBI()
        while addr < 0x7FFFFFFF0000 and not stop.is_set() and _query(self.h, addr, C.byref(info), C.sizeof(info)):
            if info.state == 0x1000 and info.prot in (0x04, 0x40) and info.type == 0x20000:
                for off in range(0, info.size, chunk):
                    if stop.is_set():
                        return
                    size, got = min(chunk, info.size - off), C.c_size_t()
                    data = bytearray(size)              # filled in place: a copy would take as long again
                    if _rpm(self.h, info.base + off, (C.c_char * size).from_buffer(data), size, C.byref(got)) \
                            and got.value == size:
                        yield info.base + off, data
            addr = info.base + info.size            # always moves forward


    def main_module(self):
        """Return (base address, path of the exe)."""
        for m in _entries(0x18, self.pid, MODULEENTRY32W, _m1, _m2):
            if m.name.lower() == EXE_NAME.lower():
                return m.base, m.path
        raise NavError("Game main module not found")


class Navigator:
    """One attached game process."""

    def __init__(self, pid, log, known=None):
        self.r = Remote(pid)
        try:
            self.base, path = self.r.main_module()
            self.game_dir = os.path.dirname(os.path.dirname(path))
            stamp, va, size, _ = parse_header(self.r.read(self.base, 0x1000))
            if stamp != BUILD_TIMESTAMP:
                raise NavError("Different game build ({stamp}); this tool only supports 1.14.00", stamp=hex(stamp))
            code = b"".join(self.r.read(self.base + va + o, min(0x400000, size - o))
                            for o in range(0, size, 0x400000))
            self.xyz = self.base + find_position(code, va)
        except Exception:
            self.r.close()
            raise
        self.target = GameMap(self.r, self.base, self.position, log, known)


    def close(self):
        self.target.close()
        self.r.close()

    def position(self):
        d = self.r.try_read(self.xyz, 12)
        pos = struct.unpack("<3f", d) if d else (0, 0, 0)
        return pos if any(pos) else None

    def sample(self):
        """Current values; None means not known, never a stand-in zero."""
        out = {"pos": self.position()}
        out["state"], out["marker"], view = self.target.read(time.monotonic())
        out["icons"] = self.target.icons(time.monotonic())
        out["temperature"] = self.target.temperature(time.monotonic())
        out["heading"], out["facing"], out["radius"] = view or (None, None, None)
        return out
