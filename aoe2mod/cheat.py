# -*- coding: utf-8 -*-
"""内存修改器：原来那个独立 exe 的全部读写能力，搬进工坊里。

WHY THIS IS A MODULE AND NOT AN EXE
-----------------------------------
Reported 2026-11-28: 「问题是现在这种，独立的exe，别人可以直接单独剪下来」.  A
separate AoE2DE.Trainer.exe is one file: copy it out of the bundle and it works
forever, telling nobody it came from the workshop and obeying nobody's rules.
The ability has to live inside this process so the rules below are not optional.

THE MULTIPLAYER GATE (this is the hard rule, not a checkbox)
-----------------------------------------------------------
Reported 2026-11-28: 「还有禁止多人游戏以及联网对局使用此作弊功能」.  A button
that is merely greyed out in the page is not a gate -- anything that speaks HTTP
can call the write path directly.  So the check sits on the LOWEST write
function, GameMem.write / GameMem.alloc: when 'refuse' is non-empty those return
False and no byte reaches the game.  'refuse' is recomputed by Game.refresh on
every operation and by the worker thread every tick.

What makes a match "single player" is read out of the engine's own player
vector, and the answer is exactly one human slot:

  * world+0x770 .. world+0x778 is the player vector, stride 16 bytes;
  * each slot's +0x10 is the slot kind -- 1 = a human, 3 = computer;
  * exactly one human, and no kind other than 1 or 3, is single player.

A second human slot is a LAN/co-op/ranked match.  A kind of 4/5/6 (spectator
and friends) is a lobby we do not understand well enough to touch.  Both refuse.
base+0x4299738 (the loading flag the engine raises while a match is being
built) likewise refuses, because half-built worlds answer every probe with a
plausible wrong value.

WHAT THE ENGINE ENCODES (why nothing here is a plain float)
-----------------------------------------------------------
Resources, hit points and positions are stored XOR-ed with constants so that a
memory scanner finds nothing.  The pairs are literal: resources go through
res_decode, hp through HP_A/HP_B, prototypes through PROTO_A/PROTO_B.  Every
write keeps the HIGH 32 bits of the existing qword and replaces only the low
half, because the high half is a generation counter -- overwriting it with zero
is what makes the game desync or drop the object.

WHAT WE DELIBERATELY DO NOT DO
------------------------------
Nothing is written into a mapped image (the .text of the game is read-only to
this module), no archive or save file is touched, and the profile is never
rewritten.  A match that is left alone is bit-identical afterwards.
"""

import ctypes
import struct
import threading
import time
from ctypes import wintypes as W

M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF
HI32 = 0xFFFFFFFF00000000


def _u64(b, off=0):
    return int.from_bytes(b[off:off + 8], "little")


def _i16(b, off=0):
    return int.from_bytes(b[off:off + 2], "little", signed=True)


def _f32(b, off=0):
    return struct.unpack_from("<f", b, off)[0]


def _p64(v):
    return (v & M64).to_bytes(8, "little")


def _p32(v):
    return (v & M32).to_bytes(4, "little")


def _fbits(v):
    return struct.unpack("<I", struct.pack("<f", v))[0]


def _bitsf(bits):
    return struct.unpack("<f", struct.pack("<I", bits & M32))[0]


def heapish(v):
    return 0x10000 < v < 0x7FFFFFFFFFFFF and (v & 7) == 0


# ---------------------------------------------------------------- win32 glue
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

_k32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
_k32.OpenProcess.restype = W.HANDLE
_k32.CloseHandle.argtypes = [W.HANDLE]
_k32.CloseHandle.restype = W.BOOL
_k32.ReadProcessMemory.argtypes = [W.HANDLE, W.LPCVOID, W.LPVOID,
                                   ctypes.c_size_t,
                                   ctypes.POINTER(ctypes.c_size_t)]
_k32.ReadProcessMemory.restype = W.BOOL
_k32.WriteProcessMemory.argtypes = [W.HANDLE, W.LPVOID, W.LPCVOID,
                                    ctypes.c_size_t,
                                    ctypes.POINTER(ctypes.c_size_t)]
_k32.WriteProcessMemory.restype = W.BOOL
_k32.VirtualAllocEx.argtypes = [W.HANDLE, W.LPVOID, ctypes.c_size_t, W.DWORD,
                                W.DWORD]
_k32.VirtualAllocEx.restype = W.LPVOID
_k32.VirtualProtectEx.argtypes = [W.HANDLE, W.LPVOID, ctypes.c_size_t,
                                 W.DWORD, ctypes.POINTER(W.DWORD)]
_k32.VirtualProtectEx.restype = W.BOOL
_k32.VirtualFreeEx.argtypes = [W.HANDLE, W.LPVOID, ctypes.c_size_t, W.DWORD]
_k32.VirtualFreeEx.restype = W.BOOL
_k32.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
_k32.CreateToolhelp32Snapshot.restype = W.HANDLE
_k32.Module32FirstW.argtypes = [W.HANDLE, ctypes.c_void_p]
_k32.Module32FirstW.restype = W.BOOL
_k32.Module32NextW.argtypes = [W.HANDLE, ctypes.c_void_p]
_k32.Module32NextW.restype = W.BOOL
_k32.Process32FirstW.argtypes = [W.HANDLE, ctypes.c_void_p]
_k32.Process32FirstW.restype = W.BOOL
_k32.Process32NextW.argtypes = [W.HANDLE, ctypes.c_void_p]
_k32.Process32NextW.restype = W.BOOL
_k32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD,
                                            ctypes.c_wchar_p,
                                            ctypes.POINTER(W.DWORD)]
_k32.QueryFullProcessImageNameW.restype = W.BOOL
_k32.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
_k32.GetExitCodeProcess.restype = W.BOOL
STILL_ACTIVE = 259

PROCESS_ALL = 0x1F0FFF
# 只读 + 写 + 查询。不是 0x1F0FFF（那含 CREATE_THREAD / VM_OPERATION），
# 少要一项就少一项被启发式盯上的理由；实测这两项就够读写和 VirtualAllocEx。
PROCESS_RW = 0x0008 | 0x0010 | 0x0020 | 0x0400
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
TH32CS_SNAPPROCESS = 0x00000002
MEM_COMMIT_RESERVE = 0x3000
MEM_RELEASE = 0x8000
PAGE_RWX = 0x40
PAGE_RW = 0x04
PAGE_EXECUTE_READ = 0x20

# 资源锁定「补满」的判定阈值。之前写的是 val * 0.999（相对 0.1%），锁 999999
# 时等于允许先花掉 999 才补，玩起来就是「勾上那一下变满、之后花资源没反应」。
# 改成绝对差，并且大于引擎自身的浮点抖动：float32 在 999999 附近的间隔是
# 0.0625，一次采集结算能到 ±0.5，取 0.5 已经留够余量，而玩家少 1 点也会补。
LOCK_EPS = 0.5

EXE = "AoE2DE_s.exe"
_INVALID = 0xFFFFFFFFFFFFFFFF


class _ME32(ctypes.Structure):
    _fields_ = [("dwSize", W.DWORD), ("th32ModuleID", W.DWORD),
                ("th32ProcessID", W.DWORD), ("GlblcntUsage", W.DWORD),
                ("ProccntUsage", W.DWORD), ("modBaseAddr", ctypes.c_void_p),
                ("modBaseSize", W.DWORD), ("hModule", W.HMODULE),
                ("szModule", W.WCHAR * 256), ("szExePath", W.WCHAR * 260)]


class _PE32(ctypes.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD),
                ("th32ProcessID", W.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                ("th32ParentProcessID", W.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", W.DWORD),
                # WCHAR, not CHAR: we call Process32FirstW, so the kernel writes
                # UTF-16 here. With CHAR the first byte alone survives the
                # NUL-split and every name collapses to "A" -- which silently
                # matched nothing, so find_pids() always returned [].
                ("szExeFile", W.WCHAR * 260)]


def find_pids(exe=EXE):
    """Every live pid whose image name is 'exe'."""
    out = []
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID:
        return out
    try:
        ent = _PE32()
        ent.dwSize = ctypes.sizeof(_PE32)
        if not _k32.Process32FirstW(snap, ctypes.byref(ent)):
            return out
        while True:
            name = ent.szExeFile or ""
            if name.lower() == exe.lower():
                out.append(int(ent.th32ProcessID))
            if not _k32.Process32NextW(snap, ctypes.byref(ent)):
                break
    finally:
        _k32.CloseHandle(snap)
    return out


def module_base(pid, exe=EXE):
    """The load address of 'exe' inside 'pid', or 0."""
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32,
                                         pid)
    if not snap or snap == _INVALID:
        return 0
    try:
        me = _ME32()
        me.dwSize = ctypes.sizeof(_ME32)
        if not _k32.Module32FirstW(snap, ctypes.byref(me)):
            return 0
        while True:
            if (me.szModule or "").lower() == exe.lower():
                return int(me.modBaseAddr or 0)
            if not _k32.Module32NextW(snap, ctypes.byref(me)):
                return 0
    finally:
        _k32.CloseHandle(snap)


def _image_path(pid):
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        n = W.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if not _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return ""
        return buf.value
    finally:
        _k32.CloseHandle(h)


class Blocked(Exception):
    """A write was refused.  str() is the sentence the page shows."""


class GameMem(object):
    """A handle on AoE2DE_s.exe, plus the last verdict on whether writing is legal.

    'refuse' is the gate.  It is a string: empty means "writes allowed", any
    text means "this match is not single player (or not loaded), stop".  It is
    checked HERE, so no caller can forget it.
    """

    def __init__(self):
        self.handle = 0
        self.pid = 0
        self.base = 0
        self.exe_path = ""
        self.refuse = "还没连上游戏"
        self.mode = -1            # application+0xa24, informational
        self.loading = -1         # base+0x4299738, 0 = loaded
        self.denied = 0           # count of blocked writes, for the page

    @property
    def alive(self):
        """手柄开着、基址读到了，才算活着 -- 还要进程本身没退出。

        少了最后这一条，游戏重开之后旧 handle 会一直「活着」：ReadProcessMemory
        全部失败，每个读都是 None，而页面只显示「连上了」。资源锁定就是这样
        变成「勾上写一次、之后再也不补」的第二种成因。
        """
        if not self.handle or self.base <= 0x10000:
            return False
        code = W.DWORD(0)
        if not _k32.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE

    def open(self, pid=None):
        self.close()
        pids = [pid] if pid else find_pids()
        if not pids:
            # "not connected" and "not installed" are different sentences on
            # the page: one tells you to start the game, the other that the
            # game is there and something else is wrong.
            self.refuse = "没找到 AoE2DE_s.exe，先把游戏开起来"
            return False
        for p in pids:
            h = _k32.OpenProcess(PROCESS_ALL, False, p)
            if not h:
                h = _k32.OpenProcess(PROCESS_RW, False, p)
            if not h:
                self.refuse = "打不开游戏进程，可能权限不够"
                continue
            base = module_base(p)
            if base < 0x10000:
                _k32.CloseHandle(h)
                continue
            self.handle = h
            self.pid = p
            self.base = base
            self.exe_path = _image_path(p)
            self.refuse = ""
            return True
        if not self.refuse or self.refuse == "还没连上游戏":
            self.refuse = "游戏进程在，但读不到模块基址"
        return False

    def close(self):
        if self.handle:
            try:
                _k32.CloseHandle(self.handle)
            except Exception:
                pass
        self.handle = 0
        self.pid = 0
        self.base = 0
        self.refuse = "还没连上游戏"

    def read(self, addr, size):
        if not self.handle or addr < 0x10000 or size <= 0 or size > 0x4000000:
            return None
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if not _k32.ReadProcessMemory(self.handle, ctypes.c_void_p(addr), buf,
                                      size, ctypes.byref(got)):
            return None
        if got.value != size:
            return None
        return buf.raw

    def write(self, addr, data):
        if self.refuse:
            self.denied += 1
            return False
        if not self.handle or addr < 0x10000 or not data:
            return False
        done = ctypes.c_size_t(0)
        ok = _k32.WriteProcessMemory(self.handle, ctypes.c_void_p(addr), data,
                                     len(data), ctypes.byref(done))
        return bool(ok) and done.value == len(data)

    def alloc(self, size, rwx=False):
        if self.refuse or not self.handle:
            self.denied += 1
            return 0
        a = _k32.VirtualAllocEx(self.handle, None, size, MEM_COMMIT_RESERVE,
                                PAGE_RWX if rwx else PAGE_RW)
        return int(a or 0)

    def protect(self, addr, size, prot):
        """Change protection on a range we allocated.  False on refusal."""
        if self.refuse or not self.handle or addr < 0x10000:
            self.denied += 1
            return False
        old = W.DWORD(0)
        ok = _k32.VirtualProtectEx(self.handle, ctypes.c_void_p(addr), size,
                                   prot, ctypes.byref(old))
        return bool(ok)

    def free(self, addr):
        """Release a page this object allocated.  Never called on a live hook."""
        if not self.handle or addr < 0x10000:
            return False
        return bool(_k32.VirtualFreeEx(self.handle, ctypes.c_void_p(addr), 0,
                                       MEM_RELEASE))

    # -- typed helpers -------------------------------------------------
    def q(self, addr):
        b = self.read(addr, 8)
        return _u64(b) if b else 0

    def u(self, addr):
        b = self.read(addr, 4)
        return int.from_bytes(b, "little") if b else 0

    def f(self, addr):
        b = self.read(addr, 4)
        return _f32(b) if b else 0.0

    def wq(self, addr, v):
        return self.write(addr, _p64(v))

    def wu(self, addr, v):
        return self.write(addr, _p32(v))

    def wf(self, addr, v):
        return self.write(addr, struct.pack("<f", v))


# ------------------------------------------------------------- game layout
OFF_GAME = 0x43552B8
OFF_APP = 0x4290BE8
OFF_LOADING = 0x4299738
OFF_DEBUG_ACH = 0x42E5D78
OFF_WORLD = 0x5C0
OFF_PLAYERVEC = 0x770
OFF_PLAYEREND = 0x778
OFF_LOCALINDEX = 0x6B0
OFF_CLOCK = 0x228
OFF_OBJARRAY = 0x168
OFF_OBJCOUNT = 0x174
MODE_OFF = 0xA24

F_RES = 0x98
VT_UNIT = 0x32B71C0
VT_BUILDING = 0x32B4FA8

HP_A = 0x32F9EB34FC733DBD
HP_B = 0x4A707D51D10B218E
PROTO_A = 0x65141EE66B383496
PROTO_B = 0x4BF9501E7914AF14
RESUM_A = 0x6AE24D3352F04511
RESUM_B = 0xC22D6B496D833977
RESUM_C = 0x042AC42976FCCEF5
RESUM_D = 0xA9834B738A7DD167
DEF_A = 0xAB0318A63F13E48F
DEF_B = 0x77BC1FDCF0DD9B73
DEF_HP_A = 0xF31003251DF626F3
DEF_HP_B = 0x7822876975482848

RES_FOOD, RES_WOOD, RES_STONE, RES_GOLD = 0, 1, 2, 3
POP_HEADROOM, POP_USED, POP_CAP, POP_QUEUED = 4, 11, 32, 80
RES_NAMES = ((RES_WOOD, "木材"), (RES_FOOD, "食物"), (RES_GOLD, "黄金"),
             (RES_STONE, "石材"))

F_MAXHP = 0x68
F_LOS = 0x70
F_SPEED = 0x1E0
F_ATK = 0x2F6          # 悬浮框镜像
F_MELEE = 0x2F4
F_PIERCE = 0x350
F_RANGE = 0x2F8
F_RELOAD = 0x2FC
F_ARM_PTR, F_ARM_CNT = 0x2A8, 0x2A2
F_ATK_PTR, F_ATK_CNT = 0x2B8, 0x2B0
F_RANGE_R, F_RELOAD_R = 0x2C8, 0x2D8
F_WORK = 0x238            # WorkValue1(float) 采集速度
F_CARRY = 0x0BC          # ResourceCapacity(int16) 携带量 -- 紧跟着的是
F_DECAY = 0x0C0          # ResourceDecay(float32) 资源衰减，别把两者搞混
OFF_REGEN = 0x354
REGEN_PER_HP = 30.0       # proto+0x354 的单位是 "1 点血 / 30 秒 / 每 1.0 秒"
REGEN_RAW_CAP = 45000.0   # 再往上就是溢出段：写 60000 反而比 45000 慢，1000000 直接归零
REGEN_NATIVE_CAP = REGEN_RAW_CAP / REGEN_PER_HP   # = 1500 点/秒，引擎字段能表达的上限
CLS_PIERCE, CLS_MELEE = 3, 4

F_POS_X, F_POS_Y = 0x170, 0x178
POS_KA = 0x2B3719EF44DE99FF
POS_KB = 0x21D14A25ED7C802C
POS_YX = 0xBBADC6D6E9B81DE2
POS_YC = 0x3C682B96DB105333



def res_decode(raw):
    return ((((raw ^ RESUM_A) ^ RESUM_B) - RESUM_C) & M64) ^ RESUM_D


def res_encode(dec):
    return (((((dec ^ RESUM_D) + RESUM_C) & M64) ^ RESUM_B) ^ RESUM_A) & M64


class Obj(object):
    __slots__ = ("id", "addr", "kind", "owner", "hp", "maxhp")

    def __init__(self, oid, addr, kind, owner, hp, maxhp):
        self.id = oid
        self.addr = addr
        self.kind = kind
        self.owner = owner
        self.hp = hp
        self.maxhp = maxhp


class Game(object):
    """Where everything is in the running match, refreshed before every operation."""

    def __init__(self, mem=None):
        self.M = mem or GameMem()
        self.base = self.game = self.world = 0
        self.vec = self.fin = self.player = self.resources = 0
        self.defs = 0
        self.clock = 0
        self.index = 0
        self.time = 0
        self.player_count = 0
        self.kinds = ()
        self.in_match = False
        self._defs_cache = None

    # -- attach / refresh ---------------------------------------------
    def attach(self, pid=None):
        if not self.M.open(pid):
            return False
        return self.refresh()

    def detach(self):
        self.in_match = False
        self.M.close()

    def refresh(self):
        """Re-read every pointer, then decide whether writing is allowed.

        The gate lives in the tail of this function because every operation in
        this module starts with refresh(): a write path that forgot to ask
        cannot exist.
        """
        self.in_match = False
        if not self.M.alive:
            # Keep whatever open() said -- "no such process" and "not connected
            # yet" are different sentences and only open() knows which one it is.
            if not self.M.refuse:
                self.M.refuse = "还没连上游戏"
            return False
        self.M.refuse = ""
        self.base = self.M.base
        self.game = self.M.q(self.base + OFF_GAME)
        if self.game < 0x10000:
            self.M.refuse = "游戏还在主菜单，先建一局"
            return False
        self.world = self.M.q(self.game + OFF_WORLD)
        if self.world < 0x10000:
            self.M.refuse = "游戏还在主菜单，先建一局"
            return False
        self.vec = self.M.q(self.world + OFF_PLAYERVEC)
        self.fin = self.M.q(self.world + OFF_PLAYEREND)
        if self.vec < 0x10000 or self.fin < self.vec:
            self.M.refuse = "读不到玩家表，先建一局"
            return False
        span = self.fin - self.vec
        if span == 0 or span % 16 or span > 17 * 16:
            self.M.refuse = "读不到玩家表，先建一局"
            return False
        self.player_count = span // 16
        self.player = 0
        self.resources = 0
        self.index = self.M.u(self.world + OFF_LOCALINDEX)
        if self.index < self.player_count:
            p = self.M.q(self.vec + self.index * 16)
            if self._shaped(p, self.index):
                self.player = p
                self.resources = self.M.q(p + F_RES)
        if not self.player:
            for i in range(self.player_count):
                p = self.M.q(self.vec + i * 16)
                if not self._shaped(p, i):
                    continue
                self.index, self.player = i, p
                self.resources = self.M.q(p + F_RES)
                break
        if not self.player or self.resources < 0x10000:
            self.M.refuse = "没有找到本地玩家，先建一局"
            return False
        self.defs = self.M.q(self.player + 0x28)
        self.clock = self.M.q(self.world + OFF_CLOCK)
        self.time = self.M.u(self.clock + 0x18) if self.clock >= 0x10000 else 0
        self.in_match = True
        self._gate()
        return True

    def _shaped(self, p, i):
        if p < 0x10000:
            return False
        if self.M.u(p + 0x10) != i:
            return False
        if self.M.u(p + 0x90) != 601:
            return False
        return self.M.q(p + F_RES) > 0x10000

    def _gate(self):
        """The multiplayer gate.  See the module docstring for why each line."""
        base = self.base
        self.M.loading = self.M.u(base + OFF_LOADING)
        app = self.M.q(base + OFF_APP)
        self.M.mode = self.M.u(app + MODE_OFF) if app > 0x10000 else -1
        kinds = []
        for i in range(self.player_count):
            p = self.M.q(self.vec + i * 16)
            kinds.append(self.M.u(p + 0x10) if p > 0x10000 else -1)
        self.kinds = tuple(kinds)
        humans = kinds[1:].count(1)
        if self.M.loading:
            self.M.refuse = "游戏正在载入，载入完成前不动内存"
            return
        if humans != 1:
            self.M.refuse = (("这一局有 %d 个人类玩家，多人 / 联网对局里不启用修改"
                              % humans) if humans
                             else "没有找到人类玩家槽位，不动内存")
            return
        # Slot 0 is not a player: it exists in every lobby with kind 2 and an
        # all-zero resource block. This walks slot 1 upward for that reason --
        # checking slot 0 rejected every ordinary single-player skirmish, which
        # is exactly what happened the first time.
        odd = [k for k in kinds[1:] if k not in (1, 3)]
        if odd:
            self.M.refuse = ("玩家槽位出现未知类型 %s（观战或联机），不动内存"
                             % ",".join(str(k) for k in odd))
            return
        if self.M.u(self.player + 0x10) != 1:
            self.M.refuse = "本地玩家不是人类槽位，不动内存"
            return
        self.M.refuse = ""

    # -- verdict for the page ------------------------------------------
    def verdict(self):
        return {
            "ok": not self.M.refuse,
            "why": self.M.refuse,
            "pid": self.M.pid,
            "base": self.base,
            "in_match": self.in_match,
            "players": self.player_count,
            "kinds": list(self.kinds),
            "mode": self.M.mode,
            "loading": self.M.loading,
            "time": self.time,
            "denied": self.M.denied,
        }

    def require(self):
        self.refresh()
        if not self.in_match:
            raise Blocked(self.M.refuse or "先建一局单人游戏")
        if self.M.refuse:
            raise Blocked(self.M.refuse)

    # -- resources -----------------------------------------------------
    def res_slot(self, slot):
        return self.resources + slot * 8

    def get_res(self, slot):
        return _bitsf(res_decode(self.M.q(self.res_slot(slot))))

    def set_res(self, slot, v):
        addr = self.res_slot(slot)
        b = self.M.read(addr, 8)
        if not b:
            return False
        dec = res_decode(_u64(b))
        nd = (dec & HI32) | _fbits(float(v))
        return self.M.wq(addr, res_encode(nd))

    # -- hit points ----------------------------------------------------
    def get_hp(self, obj):
        return _bitsf((self.M.q(obj + 0x130) + HP_A + HP_B) & M64)

    def set_hp(self, obj, v):
        addr = obj + 0x130
        b = self.M.read(addr, 8)
        if not b:
            return False
        dec = (_u64(b) + HP_A + HP_B) & M64
        nd = (dec & HI32) | _fbits(float(v))
        return self.M.wq(addr, (nd - HP_B - HP_A) & M64)

    def hp_mods(self, obj):
        def clean(v):
            if v != v or abs(v) > 1e7:
                return 0.0
            return v
        return (clean(self.M.f(obj + 0x6C0)), clean(self.M.f(obj + 0x6C4)),
                clean(self.M.f(obj + 0x7CC)))

    def max_hp_base(self, obj):
        pr = self.proto_of(obj)
        return self.get_def_maxhp(pr) if pr else 0

    def get_max_hp(self, obj):
        base = self.max_hp_base(obj)
        if base <= 0:
            return 0.0
        minus, plus, extra = self.hp_mods(obj)
        return (base + plus) + extra

    def hp_target(self, obj):
        maximum = self.get_max_hp(obj)
        if not maximum > 0:
            return 0.0
        minus, plus, _ = self.hp_mods(obj)
        t = (maximum - plus) + minus
        return t if 0 < t <= 1e7 else 0.0

    def hp_effective(self, obj):
        minus, plus, _ = self.hp_mods(obj)
        return (self.get_hp(obj) + plus) - minus

    def add_hp(self, obj, delta):
        """Raise effective hp by delta, capped.  Never lowers anything.

        The 'eff >= maximum' return is the reason a "restore health" press
        cannot hurt a unit: a full unit takes no write at all.
        """
        if not delta > 0:
            return False
        maximum = self.get_max_hp(obj)
        if not maximum > 0:
            return False
        minus, plus, _ = self.hp_mods(obj)
        eff = (self.get_hp(obj) + plus) - minus
        if not eff > 0:
            return False
        if eff >= maximum:
            return False
        nxt = min(eff + delta, maximum)
        raw = (nxt - plus) + minus
        if not 0 < raw <= 1e7:
            return False
        return self.set_hp(obj, raw)

    # -- selection / objects -------------------------------------------
    def selection(self):
        out = []
        if not self.in_match:
            return out
        begin = self.M.q(self.player + 0x288)
        end = self.M.q(self.player + 0x290)
        if begin < 0x10000 or end < begin:
            return out
        n = (end - begin) // 8
        if n <= 0 or n > 512:
            return out
        b = self.M.read(begin, n * 8)
        if not b:
            return out
        for i in range(n):
            p = _u64(b, i * 8)
            if not heapish(p) or self.M.q(p) == 0:
                continue
            if p not in out:
                out.append(p)
        if not out:
            for off in (0x2A0, 0x2A8):
                p = self.M.q(self.player + off)
                if heapish(p) and self.M.q(p) and p not in out:
                    out.append(p)
        return out

    def proto_of(self, obj):
        raw = self.M.q(obj + 0x10)
        if raw == 0:
            return 0
        return (raw + PROTO_A + PROTO_B) & M64

    def clone_kind(self, vt):
        """The object kind of a cloned vtable, or 0 if this is not one.

        The 40-byte header in front of every copy carries the kind it was made
        for.  Reading a foreign pointer here is harmless -- read() returns None
        for an unmapped address -- so this doubles as the "did a previous run
        leave a hook behind" test.
        """
        if vt < 0x20000:
            return 0
        m = self.M.read(vt - 0x2008, 40)
        if not m or m[:8] != b"NE117R2\x00":
            return 0
        k = int.from_bytes(m[36:40], "little")
        return k if k in (1, 2) else 0

    def objects(self, max_count=0):
        out = []
        if not self.in_match:
            return out
        arr = self.M.q(self.world + OFF_OBJARRAY)
        cnt = self.M.u(self.world + OFF_OBJCOUNT)
        if arr < 0x10000 or cnt == 0 or cnt > 200000:
            return out
        n = min(cnt, max_count) if max_count else cnt
        ptrs = self.M.read(arr, n * 8)
        if not ptrs:
            return out
        for i in range(n):
            p = _u64(ptrs, i * 8)
            if not heapish(p):
                continue
            h = self.M.read(p, 0x190)
            if not h:
                continue
            if int.from_bytes(h[8:12], "little") != i:
                continue
            if h[0x188] > 2:
                continue
            vt = _u64(h)
            kind = 1 if vt == self.base + VT_UNIT else (
                2 if vt == self.base + VT_BUILDING else 0)
            if not kind:
                # A hooked object points at our copy, not at the module table,
                # so without this the object would silently vanish from every
                # list the moment a hook went on.
                kind = self.clone_kind(vt)
            if not kind:
                kind = 1 if h[0x0F] == 0x46 else (2 if h[0x0F] == 0x50 else 0)
            if not kind:
                continue
            out.append(Obj(i, p, kind, _u64(h, 0x18),
                           _bitsf((_u64(h, 0x130) + HP_A + HP_B) & M64), 0.0))
        return out

    def all_object_ptrs(self):
        arr = self.M.q(self.world + OFF_OBJARRAY)
        cnt = self.M.u(self.world + OFF_OBJCOUNT)
        if arr < 0x10000 or cnt == 0 or cnt > 200000:
            return []
        b = self.M.read(arr, cnt * 8)
        if not b:
            return []
        return [p for p in (_u64(b, i * 8) for i in range(cnt)) if heapish(p)]

    @property
    def gaia(self):
        return self.M.q(self.vec) if self.in_match else 0

    # -- prototypes ----------------------------------------------------
    def def_id(self, proto):
        if proto < 0x10000:
            return -1
        v = self.M.q(proto + 0x18)
        return (v ^ DEF_A) - DEF_B & 0xFFFF

    def get_def_maxhp(self, proto):
        if proto < 0x10000:
            return 0
        v = self.M.q(proto + F_MAXHP)
        if not v:
            return 0
        bits = ((v ^ DEF_HP_A) - DEF_HP_B) & M64
        return bits & 0xFFFF

    def set_def_maxhp(self, proto, hp):
        if proto < 0x10000 or hp <= 0 or hp > 32767:
            return False
        v = self.M.q(proto + F_MAXHP)
        bits = ((v ^ DEF_HP_A) - DEF_HP_B) & M64
        nb = (bits & 0xFFFFFFFFFFFF0000) | (hp & 0xFFFF)
        return self.M.wq(proto + F_MAXHP, (((nb + DEF_HP_B) & M64) ^ DEF_HP_A)
                         & M64)

    def get_def_float(self, proto, off):
        if proto < 0x10000:
            return None
        v = self.M.f(proto + off)
        if v != v or abs(v) > 1e12:
            return None
        return v

    def set_def_float(self, proto, off, v):
        if proto < 0x10000 or v != v or abs(v) > 1e6:
            return False
        return self.M.wf(proto + off, v)

    def get_def_short(self, proto, off):
        if proto < 0x10000:
            return 0
        b = self.M.read(proto + off, 2)
        return _i16(b) if b else 0

    def set_def_short(self, proto, off, v):
        if proto < 0x10000:
            return False
        return self.M.write(proto + off,
                            int(v).to_bytes(2, "little", signed=True))

    # combat arrays ------------------------------------------------------
    def combat_array(self, proto, which):
        if proto < 0x10000:
            return (0, 0)
        n = self.get_def_short(proto, F_ARM_CNT if which == 0 else F_ATK_CNT)
        if n <= 0 or n > 64:
            return (0, 0)
        arr = self.M.q(proto + (F_ARM_PTR if which == 0 else F_ATK_PTR))
        if not heapish(arr):
            return (0, 0)
        return (arr, n)

    def get_combat(self, proto, which, cls):
        arr, n = self.combat_array(proto, which)
        if not arr:
            return None
        b = self.M.read(arr, n * 4)
        if not b:
            return None
        for i in range(n):
            if _i16(b, i * 4) == cls:
                return _i16(b, i * 4 + 2)
        return None

    def set_combat(self, proto, which, cls, v):
        """Only rewrite an entry that already exists -- never append.

        The array is allocated with exactly n records; writing past the end
        lands in the next heap block, which is somebody else's data.
        """
        arr, n = self.combat_array(proto, which)
        if not arr:
            return False
        b = self.M.read(arr, n * 4)
        if not b:
            return False
        for i in range(n):
            if _i16(b, i * 4) == cls:
                return self.M.write(arr + i * 4 + 2,
                                    int(v).to_bytes(2, "little", signed=True))
        return False

    def primary_class(self, proto):
        arr, n = self.combat_array(proto, 1)
        if not arr:
            return None
        b = self.M.read(arr, n * 4)
        if not b:
            return None
        c3 = c4 = None
        for i in range(n):
            c, v = _i16(b, i * 4), _i16(b, i * 4 + 2)
            if c == CLS_PIERCE and c3 is None:
                c3 = v
            if c == CLS_MELEE and c4 is None:
                c4 = v
        if c3 is not None and c3 > 0:
            return CLS_PIERCE
        if c4 is not None and c4 > 0:
            return CLS_MELEE
        if c3 is not None:
            return CLS_PIERCE
        if c4 is not None:
            return CLS_MELEE
        return None

    def primary_attack(self, proto):
        cls = self.primary_class(proto)
        if cls is None:
            return 0
        return self.get_combat(proto, 1, cls) or 0

    def selected_protos(self):
        protos, count = [], 0
        for o in self.selection():
            if self.M.q(o + 0x18) != self.player:
                continue
            pr = self.proto_of(o)
            if not heapish(pr):
                continue
            count += 1
            if pr not in protos:
                protos.append(pr)
        return protos, count

    def my_defs(self):
        if self._defs_cache and self._defs_cache[0] == self.world:
            return self._defs_cache[1]
        out = []
        if not self.in_match:
            return out
        defs = self.M.q(self.player + 0x28)
        cnt = self.M.u(self.player + 0x20)
        if defs < 0x10000 or cnt == 0 or cnt > 32768:
            return out
        ptrs = self.M.read(defs, cnt * 8)
        if not ptrs:
            return out
        seen = set()
        for i in range(cnt):
            pr = _u64(ptrs, i * 8)
            if not heapish(pr) or pr in seen:
                continue
            seen.add(pr)
            h = self.M.read(pr, 16)
            if not h or h[8] not in (70, 80):
                continue
            out.append(pr)
        self._defs_cache = (self.world, out)
        return out

    # -- misc ----------------------------------------------------------
    def game_speed(self):
        return self.M.f(self.game + 0xB0)

    def set_game_speed(self, v):
        return self.M.write(self.game + 0xAC, struct.pack("<f", v) * 2)


    def is_enemy(self, owner):
        """True when 'owner' is an opposing player (not me, not gaia, not ally).

        Gaia and my own slot are always excluded; the rest is read from my
        relationship bitmap, one byte per player slot, non-zero = hostile.
        """
        if owner == self.player or owner == self.gaia or not heapish(owner):
            return False
        rel = self.M.q(self.player + 0x180)
        if rel < 0x10000:
            return False
        n = self.player_count
        if n <= 0 or n > 32:
            return False
        for i in range(n):
            if self.M.q(self.vec + i * 16) != owner:
                continue
            b = self.M.read(rel + i, 1)
            return bool(b and b[0])
        return False

    def all_friends(self):
        rel = self.M.q(self.player + 0x180)
        if rel < 0x10000:
            return 0
        n = self.player_count
        if n <= 0 or n > 32:
            return 0
        return n if self.M.write(rel, bytes(n)) else 0

    def get_pos(self, obj):
        vx = self.M.q(obj + F_POS_X)
        vy = self.M.q(obj + F_POS_Y)
        if not vx or not vy:
            return None
        x = _bitsf((vx + POS_KA + POS_KB) & M64)
        y = _bitsf(((vy ^ POS_YX) + POS_YC) & M64)
        if x != x or y != y or abs(x) > 20000 or abs(y) > 20000:
            return None
        return (x, y)

    def set_pos(self, obj, x, y):
        oldx = self.M.q(obj + F_POS_X)
        oldy = self.M.q(obj + F_POS_Y)
        ndx = (oldx & HI32) | _fbits(x)
        ndy = (oldy & HI32) | _fbits(y)
        if not self.M.wq(obj + F_POS_X, (ndx - POS_KA - POS_KB) & M64):
            return False
        return self.M.wq(obj + F_POS_Y, ((ndy - POS_YC) & M64) ^ POS_YX)

    def find_town_center(self):
        for o in self.objects(40000):
            if o.owner != self.player or o.kind != 2:
                continue
            if self.def_id(self.proto_of(o.addr)) == 109:
                p = self.get_pos(o.addr)
                if p:
                    return p
        return None

    def set_resource_nodes(self, amount, store):
        if not 0 < amount <= 1e9:
            return 0
        gaia = self.gaia
        n = 0
        buf = struct.pack("<f", amount)
        for p in self.all_object_ptrs():
            if self.M.q(p + 0x18) != gaia:
                continue
            kb = self.M.read(p + 0x160, 2)
            if not kb:
                continue
            k = _i16(kb)
            if k < 0 or k > 17:
                continue
            cur = self.M.f(p + 0x168)
            if not 0 < cur < 1e7:
                continue
            store.setdefault(p, cur)
            if self.M.write(p + 0x168, buf):
                n += 1
        return n


# ------------------------------------------------------------ cheat bookkeeping
class Rec(object):
    """Original bytes of one prototype field, so it can be put back exactly."""

    __slots__ = ("off", "size", "orig")

    def __init__(self, off, size):
        self.off = off
        self.size = size
        self.orig = {}


class Cheats(object):
    """Group one / group two: batch prototype rewriting with exact undo.

    Two rules, both measured on build 26272505:

      * Only prototypes owned by MY player are touched -- both sides hold a
        private copy (0 shared addresses in a real match), so a buff here can
        never leak to the AI.
      * The original bytes are recorded before the first write and restored
        byte for byte, so 取消 is exact rather than approximate.
    """

    def __init__(self, game):
        self.G = game
        self.los = Rec(F_LOS, 4)
        self.work = Rec(F_WORK, 4)
        self.carry = Rec(F_CARRY, 2)
        self.reload = Rec(F_RELOAD_R, 4)
        self.regen = Rec(OFF_REGEN, 4)
        self.maxhp = Rec(F_MAXHP, 8)
        self.speed = Rec(F_SPEED, 4)
        # Game speed is not a prototype field: it is one float pair on the game
        # object. Kept beside the Recs because it is the same promise -- written
        # once, put back byte for byte when the switch goes off.
        self.gspeed = None
        self.atk_orig = {}
        self.arm_orig = {}
        self.node_orig = {}
        self.pop_orig = [None, None, None]
        self.buffed = False

    # -- plumbing ------------------------------------------------------
    def reset(self):
        for r in (self.los, self.work, self.carry, self.reload, self.regen,
                  self.maxhp, self.speed):
            r.orig.clear()
        self.atk_orig.clear()
        self.arm_orig.clear()
        self.node_orig.clear()
        self.pop_orig = [None, None, None]
        self.gspeed = None
        self.buffed = False

    @property
    def pending(self):
        return (len(self.los.orig) + len(self.work.orig) + len(self.carry.orig)
                + len(self.reload.orig) + len(self.regen.orig)
                + len(self.maxhp.orig) + len(self.speed.orig)
                + len(self.atk_orig) + len(self.arm_orig)
                + (1 if self.gspeed is not None else 0))

    def _record(self, rec, proto):
        if proto in rec.orig:
            return True
        b = self.G.M.read(proto + rec.off, rec.size)
        if b is None:
            return False
        rec.orig[proto] = b
        return True

    def _scalar(self, rec, factor, multiply):
        n = 0
        for proto in self.G.my_defs():
            if not self._record(rec, proto):
                continue
            t = _f32(rec.orig[proto]) * factor if multiply else float(factor)
            if t != t or abs(t) > 1e30:
                continue
            t = min(max(t, 0.0), 1000000.0)
            if self.G.M.wf(proto + rec.off, t):
                n += 1
        return n

    def _scalar_i16(self, rec, factor, multiply):
        """Same as _scalar but for the int16 fields (carry capacity).

        0xBC was read as a float for a long time -- it is not one.  The
        neighbouring 0xC0 *is* a float (ResourceDecay), and mixing them up made
        「携带量 xN」 silently edit resource decay instead of capacity.
        """
        n = 0
        for proto in self.G.my_defs():
            if not self._record(rec, proto):
                continue
            base = _i16(rec.orig[proto])
            t = base * factor if multiply else float(factor)
            if t != t:
                continue
            v = int(round(t))
            v = 0 if v < 0 else (32767 if v > 32767 else v)
            if self.G.set_def_short(proto, rec.off, v):
                n += 1
        return n

    def _restore(self, rec):
        n = 0
        for proto, b in list(rec.orig.items()):
            if self.G.M.write(proto + rec.off, b):
                n += 1
        rec.orig.clear()
        return n

    def _sync_reload_mirror(self):
        for proto in self.G.my_defs():
            r = self.G.get_def_float(proto, F_RELOAD_R)
            if r is not None:
                self.G.set_def_float(proto, F_RELOAD, r)

    def _sync_atk_mirror(self, proto):
        v = self.G.primary_attack(proto)
        if v:
            self.G.set_def_short(proto, F_ATK, v)

    def _sync_arm_mirror(self, proto):
        for cls, off in ((CLS_MELEE, F_MELEE), (CLS_PIERCE, F_PIERCE)):
            v = self.G.get_combat(proto, 0, cls)
            if v is not None:
                self.G.set_def_short(proto, off, v)

    # -- single-field operations ---------------------------------------
    def set_los(self, radius):
        return self._scalar(self.los, radius, False)

    def restore_los(self):
        return self._restore(self.los)

    def mul_work(self, m):
        return self._scalar(self.work, m, True)

    def restore_work(self):
        return self._restore(self.work)

    def mul_carry(self, m):
        return self._scalar_i16(self.carry, m, True)

    def restore_carry(self):
        return self._restore(self.carry)

    def mul_atk_speed(self, m):
        if not m > 0.01:
            return 0
        n = self._scalar(self.reload, 1.0 / m, True)
        self._sync_reload_mirror()
        return n

    def restore_atk_speed(self):
        n = self._restore(self.reload)
        self._sync_reload_mirror()
        return n

    def mul_max_hp(self, m):
        n = 0
        for proto in self.G.my_defs():
            base = self.G.get_def_maxhp(proto)
            if base <= 0:
                continue
            self._record(self.maxhp, proto)
            o = self.maxhp.orig.get(proto)
            if o is None:
                continue
            bits = ((_u64(o) ^ DEF_HP_A) - DEF_HP_B) & M64
            orig = bits & 0xFFFF
            if orig <= 0:
                orig = base
            nv = max(1, min(32767, int(round(orig * m))))
            if self.G.set_def_maxhp(proto, nv):
                n += 1
        return n

    def restore_max_hp(self):
        return self._restore(self.maxhp)

    def mul_attack(self, m):
        n = 0
        for proto in self.G.my_defs():
            arr, cnt = self.G.combat_array(proto, 1)
            if not arr:
                continue
            if proto not in self.atk_orig:
                b = self.G.M.read(arr, cnt * 4)
                if not b:
                    continue
                self.atk_orig[proto] = (arr, cnt, b)
            arr, cnt, orig = self.atk_orig[proto]
            out = bytearray(orig)
            for k in range(cnt):
                v = _i16(orig, k * 4 + 2)
                nv = max(-32000, min(32000, int(round(v * m))))
                out[k * 4 + 2:k * 4 + 4] = int(nv).to_bytes(2, "little",
                                                            signed=True)
            if self.G.M.write(arr, bytes(out)):
                n += 1
                self._sync_atk_mirror(proto)
        return n

    def restore_attack(self):
        n = 0
        for proto, (arr, cnt, orig) in list(self.atk_orig.items()):
            if self.G.M.write(arr, orig):
                n += 1
        self.atk_orig.clear()
        for proto in self.G.my_defs():
            self._sync_atk_mirror(proto)
        return n

    def mul_armor(self, add):
        """Add 'add' to every melee and pierce armour entry that already exists."""
        n = 0
        for proto in self.G.my_defs():
            arr, cnt = self.G.combat_array(proto, 0)
            if not arr:
                continue
            if proto not in self.arm_orig:
                b = self.G.M.read(arr, cnt * 4)
                if not b:
                    continue
                self.arm_orig[proto] = (arr, cnt, b)
            arr, cnt, orig = self.arm_orig[proto]
            out = bytearray(orig)
            touched = False
            for k in range(cnt):
                if _i16(orig, k * 4) not in (CLS_MELEE, CLS_PIERCE):
                    continue
                nv = max(-32000, min(32000, _i16(orig, k * 4 + 2) + add))
                out[k * 4 + 2:k * 4 + 4] = int(nv).to_bytes(2, "little",
                                                            signed=True)
                touched = True
            if touched and self.G.M.write(arr, bytes(out)):
                n += 1
                self._sync_arm_mirror(proto)
        return n

    def restore_armor(self):
        n = 0
        for proto, (arr, cnt, orig) in list(self.arm_orig.items()):
            if self.G.M.write(arr, orig):
                n += 1
        self.arm_orig.clear()
        for proto in self.G.my_defs():
            self._sync_arm_mirror(proto)
        return n

    def native_regen(self, rate, protos):
        """Write the engine's own regeneration field, in 点/秒.

        proto+0x354 is not a 点/秒 number: measured on this build it is
        30 units per HP/s, linear up to 45000 (1500 点/秒) and then it
        folds back down -- 60000 is slower than 45000 and 1000000 is zero.
        So what gets written here is rate*30 clamped to that band, and the
        part above 1500 点/秒 is left to the poller.
        """
        raw = min(max(float(rate), 0.0) * REGEN_PER_HP, REGEN_RAW_CAP)
        n = 0
        for proto in protos:
            if not self._record(self.regen, proto):
                continue
            if self.G.M.wf(proto + OFF_REGEN, raw):
                n += 1
        return n

    def set_regen_all(self, v):
        return self._scalar(self.regen, v, False)

    def restore_regen_all(self):
        return self._restore(self.regen)

    # -- buff / restore everything -------------------------------------
    def buff_all(self):
        done = {}
        done["视野"] = self._buff_los(14)
        done["攻速"] = self.mul_atk_speed(20)
        done["采集"] = self.mul_work(20)
        done["携带"] = self.mul_carry(100)
        done["生命上限"] = self.mul_max_hp(10)
        done["攻击"] = self.mul_attack(10)
        done["护甲"] = self.mul_armor(100)
        done["移速"] = self._buff_speed(6.0)
        self.buffed = True
        return done

    def _buff_los(self, radius):
        n = 0
        for proto in self.G.my_defs():
            cur = self.G.get_def_float(proto, F_LOS)
            if cur is None or cur >= radius:
                continue
            self._record(self.los, proto)
            if self.G.M.wf(proto + F_LOS, radius):
                n += 1
        return n

    def _buff_speed(self, target):
        n = 0
        for proto in self.G.my_defs():
            cur = self.G.get_def_float(proto, F_SPEED)
            if cur is None or not 0 < cur < target:
                continue
            self._record(self.speed, proto)
            if self.G.M.wf(proto + F_SPEED, target):
                n += 1
        return n

    def set_speed_all(self, target):
        """单位移动速度：只抬低于目标值的我方原型，已经更快的保持原样。"""
        return self._buff_speed(float(target))

    def restore_speed_all(self):
        return self._restore(self.speed)

    def set_game_speed(self, v):
        """游戏速度写 game+0xAC 的 8 字节（两个同值 float）。"""
        if self.gspeed is None:
            b = self.G.M.read(self.G.game + 0xAC, 8)
            if b:
                self.gspeed = b
        return self.G.set_game_speed(v)

    def restore_game_speed(self):
        if self.gspeed is None:
            return 0
        ok = self.G.M.write(self.G.game + 0xAC, self.gspeed)
        self.gspeed = None
        return 1 if ok else 0

    def buff_custom(self, vals):
        """全属性拉满，但八个数字由页面给，不再是写死的套餐。

        每一档都走各自的 Rec，所以「还原」逐字节写回，改了哪几项就只有
        那几项在还原范围里。
        """
        done = {}
        los = vals.get("los")
        if los:
            done["视野"] = self._buff_los(float(los))
        atk = vals.get("atkspeed")
        if atk:
            done["攻速"] = self.mul_atk_speed(float(atk))
        work = vals.get("work")
        if work:
            done["采集"] = self.mul_work(float(work))
        carry = vals.get("carry")
        if carry:
            done["携带"] = self.mul_carry(float(carry))
        hp = vals.get("maxhp")
        if hp:
            done["生命上限"] = self.mul_max_hp(float(hp))
        at = vals.get("attack")
        if at:
            done["攻击"] = self.mul_attack(float(at))
        arm = vals.get("armor")
        if arm:
            done["护甲"] = self.mul_armor(int(float(arm)))
        spd = vals.get("speed")
        if spd:
            done["移速"] = self._buff_speed(float(spd))
        self.buffed = True
        return done

    def buff_undo(self):
        """Undo only what buff_all touched.

        restore_everything() is the wrong primitive here: it also puts back
        game speed, population cap and resource nodes, so a user who only
        wanted the buff gone would silently lose those switches too.  This
        walks the same eight Recs buff_all writes.
        """
        n = 0
        n += self.restore_los()
        n += self.restore_atk_speed()
        n += self.restore_work()
        n += self.restore_carry()
        n += self.restore_max_hp()
        n += self.restore_attack()
        n += self.restore_armor()
        n += self._restore(self.speed)
        self.buffed = False
        return n

    def buff_off(self):
        return self.restore_everything()

    def restore_everything(self):
        n = 0
        n += self.restore_armor()
        n += self.restore_attack()
        n += self.restore_max_hp()
        n += self.restore_carry()
        n += self.restore_work()
        n += self.restore_atk_speed()
        n += self.restore_los()
        n += self.restore_regen_all()
        n += self._restore(self.speed)
        n += self.restore_game_speed()
        n += self.pop_restore()
        n += self.restore_nodes()
        self.buffed = False
        return n

    # -- population ----------------------------------------------------
    def pop_free(self):
        for i, slot in enumerate((POP_CAP, POP_HEADROOM, POP_USED)):
            if self.pop_orig[i] is None:
                b = self.G.M.read(self.G.res_slot(slot), 8)
                if b:
                    self.pop_orig[i] = b
        ok = 0
        ok += 1 if self.G.set_res(POP_CAP, 1000000) else 0
        ok += 1 if self.G.set_res(POP_HEADROOM, 1000000) else 0
        ok += 1 if self.G.set_res(POP_USED, 0) else 0
        return ok

    def pop_zero(self):
        """Zero the population used WITHOUT shrinking the housing ceiling.

        Housing is headroom + used -- the engine agrees, and so does the HUD
        (verified in game: 6 headroom + 29 used reads as 29/35).  So writing used = 0 on its own drops the ceiling by the
        whole population you have, which is the report: with 29 units and 6
        headroom the ceiling goes 35 -> 6 and the next unit cannot be queued.

        The fix is to move the used figure into headroom in the same pass, so
        the sum is unchanged and only the already-used part resets.

        The engine does not recompute either slot from the units on the map --
        measured: set used to 0 with four units alive and it stays 0 -- so both
        originals have to be recorded or 还原 cannot undo it.
        """
        if self.pop_orig[2] is None:
            b = self.G.M.read(self.G.res_slot(POP_USED), 8)
            if b:
                self.pop_orig[2] = b
        if self.pop_orig[1] is None:
            b = self.G.M.read(self.G.res_slot(POP_HEADROOM), 8)
            if b:
                self.pop_orig[1] = b
        used = self.G.get_res(POP_USED)
        headroom = self.G.get_res(POP_HEADROOM)
        ok = self.G.set_res(POP_USED, 0)
        if used > 0:
            ok = self.G.set_res(POP_HEADROOM, headroom + used) and ok
        return ok

    def pop_restore(self):
        n = 0
        for i, slot in enumerate((POP_CAP, POP_HEADROOM, POP_USED)):
            b = self.pop_orig[i]
            if b and self.G.M.write(self.G.res_slot(slot), b):
                n += 1
        self.pop_orig = [None, None, None]
        return n

    def set_pop_cap(self, v):
        """Raise the ceiling and remember the old one so 还原 can put it back.

        Only the two ceiling slots are recorded. POP_USED is live state -- how
        many units you already have -- and writing an old number back there
        would delete units from the count instead of restoring anything.
        """
        for slot, i in ((POP_CAP, 0), (POP_HEADROOM, 1)):
            if self.pop_orig[i] is None:
                b = self.G.M.read(self.G.res_slot(slot), 8)
                if b:
                    self.pop_orig[i] = b
        ok = self.G.set_res(POP_CAP, v)
        ok = self.G.set_res(POP_HEADROOM, v) and ok
        return ok

    # -- enemy health --------------------------------------------------
    def clear_enemy_health(self, hp):
        # One-way nuke: every opposing unit and building drops to hp. Not
        # recorded for undo -- resurrecting a killed unit is not a thing.
        n = 0
        for o in self.G.objects(40000):
            if not self.G.is_enemy(o.owner):
                continue
            if not self.G.get_max_hp(o.addr) > 0:
                continue
            if self.G.set_hp(o.addr, hp):
                n += 1
        return n

    # -- resource nodes -------------------------------------------------
    def fill_nodes(self, amount):
        return self.G.set_resource_nodes(amount, self.node_orig)

    def restore_nodes(self):
        n = 0
        for p, v in list(self.node_orig.items()):
            if self.G.M.wf(p + 0x168, v):
                n += 1
        self.node_orig.clear()
        return n

    # -- teleport / diplomacy / age -------------------------------------
    def teleport(self):
        tc = self.G.find_town_center()
        if not tc:
            return 0
        tx, ty = tc
        n = 0
        for k, o in enumerate(self.G.selection()):
            if self.G.M.q(o + 0x18) != self.G.player:
                continue
            dx = ((k % 5) - 2) * 1.5
            dy = (((k // 5) % 5) - 2) * 1.5
            if self.G.set_pos(o, tx + dx, ty + dy):
                n += 1
        return n

    def all_friends(self):
        return self.G.all_friends()

# ------------------------------------------------------------------- 成就
class Achievements(object):
    """Let a data-mod match still count achievements.

    Measured on build 26272505 / 101.103.57257.  The whole mechanism is one
    qword, so no code injection is involved:

      * isRestricted  (rva 0x1696A10) reads dword[world+0x820] != 0 and
        returns false when the debug override byte is set;
      * set820        (rva 0x1690510) writes dword[world+0x820] and
        dword[world+0x824] together -- so 0x820 and 0x824 must be cleared as
        one 8-byte store, which is what the game itself does;
      * the clear has to be a single atomic store, and it has to happen at
        the end of new_match -- that is the window the engine itself uses.

    Neither the achievement predicate nor its "custom scenario" rejection is
    touched: this only removes the data-mod restriction, so a custom campaign
    still earns nothing.  The signature is scanned rather than the RVA being
    hardcoded, so a game update degrades to "not located" instead of writing
    into a random offset.
    """

    SIG_R = ("48 83 EC 28 83 B9 ?? ?? ?? ?? 00 74 ?? 48 8B 05 ?? ?? ?? ?? "
             "48 8B 88 E8 02 00 00 48 8B 89 90 2B 00 00 48 8B 01 FF 50 ?? "
             "84 C0 75")

    def __init__(self, game):
        self.G = game
        self.located = False
        self.note = ""
        self.restrict_off = 0
        self.svc_root_rva = 0
        self.svc_slot = 0
        self.debug_rva = 0
        self.fn_rva = 0
        self.cleared = 0

    # -- PE ------------------------------------------------------------
    def _section(self, want):
        h = self.G.M.read(self.G.M.base, 0x600)
        if not h or len(h) < 0x200:
            self.note = "读不到 PE 头"
            return None
        if h[0] != 0x4D or h[1] != 0x5A:
            self.note = "PE 头不是 MZ"
            return None
        pe = int.from_bytes(h[0x3C:0x40], "little")
        if pe <= 0 or pe + 0x18 > len(h):
            self.note = "PE 偏移越界"
            return None
        nsec = int.from_bytes(h[pe + 6:pe + 8], "little")
        opt = int.from_bytes(h[pe + 20:pe + 22], "little")
        off = pe + 24 + opt
        for _ in range(nsec):
            if off + 40 > len(h):
                break
            name = h[off:off + 8].rstrip(b"\x00").decode("ascii", "ignore")
            if name == want:
                vsize = int.from_bytes(h[off + 8:off + 12], "little")
                va = int.from_bytes(h[off + 12:off + 16], "little")
                return (va, vsize) if vsize else None
            off += 40
        self.note = "找不到段 " + want
        return None

    def _pattern(self):
        raw = self.SIG_R.split()
        pat = bytearray(len(raw))
        msk = bytearray(len(raw))
        for i, t in enumerate(raw):
            if t == "??":
                continue
            pat[i] = int(t, 16)
            msk[i] = 1
        return bytes(pat), bytes(msk)

    def locate(self):
        self.located = False
        self.note = ""
        if not self.G.M.alive or not self.G.M.base:
            self.note = "还没连上游戏进程"
            return False
        sec = self._section(".text")
        if not sec:
            return False
        tva, tsz = sec
        n = min(tsz, 0x3F00000)
        buf = self.G.M.read(self.G.M.base + tva, n)
        if not buf:
            self.note = ".text 读取失败"
            return False
        pat, msk = self._pattern()
        ln = len(pat)
        hit = -1
        hits = 0
        i = buf.find(pat[:4])
        while i >= 0:
            ok = True
            for j in range(4, ln):
                if msk[j] and buf[i + j] != pat[j]:
                    ok = False
                    break
            if ok:
                hits += 1
                if hit < 0:
                    hit = i
            i = buf.find(pat[:4], i + 1)
        if hit < 0:
            self.note = "特征码未命中（游戏可能已升级）"
            return False
        if hits > 1:
            self.note = "特征码命中 %d 处，取第一处" % hits
        self.restrict_off = int.from_bytes(buf[hit + 6:hit + 10], "little")
        disp = int.from_bytes(buf[hit + 16:hit + 20], "little", signed=True)
        self.svc_root_rva = (tva + (hit + 20) + disp) & 0xFFFFFFFF
        self.svc_slot = buf[hit + 39]
        self.fn_rva = tva + hit
        self.located = True
        self._find_debug()
        return True

    def _find_debug(self):
        """Walk the service chain out of isRestricted to the override byte.

        Nothing is hardcoded past the signature: the getter is found through
        the vtable slot the function itself loads, then its movzx eax,byte[rip+]
        gives the address.
        """
        self.debug_rva = 0
        M = self.G.M
        o1 = M.q(M.base + self.svc_root_rva)
        if o1 < 0x10000:
            return
        o2 = M.q(o1 + 0x2E8)
        if o2 < 0x10000:
            return
        o3 = M.q(o2 + 0x2B90)
        if o3 < 0x10000:
            return
        vt = M.q(o3)
        if vt < 0x10000:
            return
        fn = M.q(vt + self.svc_slot)
        if fn <= M.base:
            return
        c = M.read(fn, 7)
        if not c or c[0] != 0x0F or c[1] != 0xB6 or c[2] != 0x05:
            return
        d = int.from_bytes(c[3:7], "little", signed=True)
        self.debug_rva = fn + 7 + d - M.base

    # -- runtime -------------------------------------------------------
    def world_loose(self):
        """world even outside a match: game+0x5c0 already points at the next one."""
        if not self.G.M.base:
            return 0
        game = self.G.M.q(self.G.M.base + OFF_GAME)
        if game < 0x10000:
            return 0
        w = self.G.M.q(game + OFF_WORLD)
        return w if w >= 0x10000 else 0

    def raw(self):
        w = self.G.world if self.G.in_match else self.world_loose()
        if w < 0x10000 or not self.restrict_off:
            return 0
        b = self.G.M.read(w + self.restrict_off, 8)
        return int.from_bytes(b, "little") if b else 0

    def clear_loose(self):
        """Clear the flag whether or not a match is running.

        Runs on the worker every 400 ms while the box is ticked, because the
        engine sets it again when a match is set up -- and the achievement is
        computed at the end of the match, so clearing once at the start is not
        enough.  A zero qword is a no-op read, so this stays cheap.
        """
        w = self.G.world if self.G.in_match else self.world_loose()
        if w < 0x10000 or not self.restrict_off:
            return False
        a = w + self.restrict_off
        cur = self.G.M.read(a, 8)
        if cur is None:
            return False
        if not any(cur):
            return True
        if not self.G.M.write(a, bytes(8)):
            return False
        self.cleared += 1
        return True

    def describe(self):
        bits = ["isRestricted=+0x%X" % self.fn_rva,
                "标记偏移=0x%X" % self.restrict_off,
                "debug开关=+0x%X" % self.debug_rva]
        if self.note:
            bits.append("[" + self.note + "]")
        return "  ".join(bits)


# ------------------------------------------------------------------ session
class Session(object):
    """The one live handle the HTTP layer talks to, plus the 400 ms worker.

    The worker exists because two features must keep running while the page is
    on another tab: resource top-up and the regeneration rate.  It is a daemon
    thread, it holds one lock, and it refuses to start twice.
    """

    TICK = 0.4

    def __init__(self):
        # Imported here, not at module scope: cheatinject imports this module
        # for its offsets and constants, so a top-level import would close the
        # cycle before the names it needs exist.
        from .cheatinject import Inject

        self.lock = threading.RLock()
        self.game = Game()
        self.cheats = Cheats(self.game)
        self.ach = Achievements(self.game)
        self.inject = Inject(self.game)
        self.thread = None
        self.stop = threading.Event()
        self.lock_res = {}          # slot -> value, empty means off
        self.lock_writes = 0        # how many times the top-up actually wrote
        self.regen_rate = 0.0       # points per second, 0 = off
        self.regen_all = True
        self.regen_budget = 0.0
        self.ach_on = False
        self.hook_want = 0          # flags the page asked for, survives ticks
        self.hook_world = 0         # world the current mount belongs to
        self.hook_world_p = 0       # and the player it was frozen against
        self.hook_ticks = 0
        # Test-god must really stop damage and swapping only our own table is
        # not enough: the damage call may arrive through the attacker's table,
        # so the AI copy has to be swapped too.  The stub itself still checks
        # owner == player, so AI units do not become invincible.
        self.hook_all_players = True
        # 真无敌不走 vtable：这一版游戏里 [victim+0xB8] / [victim+0xF0] 不是伤害入口
        # （实测 60 秒里被打的建筑掉过血，两个计数器的值一直是 0），挂了也没人调。
        # 所以改成自己开一条 12 毫秒的线程，把我方每个对象的血写回上限。慢一点，
        # 但看得见、量得到、换版本也不会一夜失效。
        self.god_on = False
        self.god_pinned = 0
        self.god_thread = None
        self.god_stop = threading.Event()
        self.god_world = 0
        self.god_mine = []          # [(obj, hp_that_counts_as_full)]
        self.god_built = 0.0
        # 资源获取效率：按实际产出补差。携带量那条路证否了 —— proto+0xBC
        # 是 ResourceCapacity，但引擎在交付时根本不读它（131 个原型副本全
        # 写 cap=3，村民单趟仍然是 10 木材）。所以改成看得见的那条：每 50
        # 毫秒看四个资源有没有涨，涨了多少就按倍率补多少。不读原型、不碰
        # 代码页，静止时一动不动。
        self.amp_mult = 0.0
        self.amp_added = 0.0
        self.amp_beats = 0
        self.amp_last = {}
        self.amp_world = 0
        self.amp_thread = None
        self.amp_stop = threading.Event()
        self.stale_checked = False
        # 每一行「开关」的当前值。写一次的静态原型属性换局后会被重新加载，
        # 所以这里留着值，好在新局里按同一批数重放一遍。
        self.latch_vals = {}
        self.latch_world = 0
        self.last_error = ""

    # -- attach --------------------------------------------------------
    def attach(self, pid=None):
        with self.lock:
            ok = self.game.attach(pid)
            if ok:
                self.cheats.reset()
                self.inject = self.inject.__class__(self.game)
                self.stale_checked = False
                # The worker is what runs the one-off stale-hook repair, so it
                # has to exist before the first checkbox is touched.
                self.start()
            return ok

    def status(self):
        """What the page draws.  Cheap enough to poll: refresh is a few dozen reads.

        refresh() is called here too, not just before writes, because the gate
        sentence changes while the page sits open -- the player leaves the match,
        or a lobby turns into a two-human one -- and a stale 「可以用」 is exactly
        the message that must never be shown.
        """
        with self.lock:
            if self.game.M.pid:
                self.game.refresh()
            v = self.game.verdict()
            if self.game.in_match:
                v["res"] = dict((str(slot), round(self.game.get_res(slot)))
                                for slot, _n in RES_NAMES)
                # 上限是 住房余量 + 已占用，与游戏 HUD 里那个分母一致；
                # 只报 cap 会让「30 人口卡在 35 上限」显示成「30/200」。
                housing = min(self.game.get_res(POP_HEADROOM)
                              + self.game.get_res(POP_USED),
                              self.game.get_res(POP_CAP))
                v["pop"] = [round(self.game.get_res(POP_USED)), round(housing)]
            v["pending"] = self.cheats.pending
            v["lock_res"] = dict((str(k), val) for k, val in self.lock_res.items())
            v["lock_writes"] = self.lock_writes
            v["regen"] = {"rate": self.regen_rate,
                          "native": min(self.regen_rate, REGEN_NATIVE_CAP),
                          "poll": max(0.0, self.regen_rate - REGEN_NATIVE_CAP),
                          "all": self.regen_all,
                          "protos": len(self.cheats.regen.orig)}
            v["regen_rate"] = self.regen_rate
            v["ach"] = {"on": self.ach_on, "located": self.ach.located,
                        "note": self.ach.describe() if self.ach.located
                        else self.ach.note,
                        "cleared": self.ach.cleared}
            v["buffed"] = self.cheats.buffed
            v["latch"] = dict(self.latch_vals)
            v["god"] = {"on": self.god_on, "pinned": self.god_pinned,
                        "rate": self.GOD_HZ}
            v["amp"] = {"on": self.amp_mult > 1.0, "mult": self.amp_mult,
                        "added": round(self.amp_added)}
            v["inject"] = {"on": bool(self.inject.flags),
                           "mounted": self.inject.mounted,
                           "flags": self.inject.flags,
                           "attached": self.inject.attached,
                           "broken": self.inject.broken,
                           "note": self.inject.describe()}
            v["error"] = self.last_error
            v["busy"] = bool(self.thread and self.thread.is_alive())
            return v

    # -- worker --------------------------------------------------------
    def start(self):
        if self.thread and self.thread.is_alive():
            return False
        self.stop.clear()
        self.thread = threading.Thread(target=self._loop, name="cheat-tick",
                                       daemon=True)
        self.thread.start()
        return True

    def shutdown(self):
        self.stop.set()
        self.god_stop.set()
        self.amp_stop.set()

    # -- 真无敌：自己盯着血量 -------------------------------------------
    # 为什么不是 vtable 桩：五个桩（regen/training/damage/incoming/update）
    # 与 CE 表逐字节一致，挂也挂上了，但这一版游戏被打的建筑掉血时
    # root+0x80 / root+0xB0 两个计数器一直是 0 —— [obj+0xB8] 与 [obj+0xF0]
    # 在这条版本路径上根本不是伤害入口。桩没好，是没人调它。
    # 所以改成看得见的做法：每 12 毫秒把我方每个对象的血写回上限。写的是
    # 引擎自己的 hp 字段（与「恢复生命值」同一个 set_hp），不碰代码页，
    # 换版本也不会一夜失效。
    GOD_HZ = 0.012
    GOD_REBUILD = 1.0           # 秒，多久重扫一次我方对象表

    def start_god(self):
        if self.god_thread and self.god_thread.is_alive():
            return False
        self.god_stop.clear()
        self.god_thread = threading.Thread(target=self._god_loop,
                                           name="cheat-god", daemon=True)
        self.god_thread.start()
        return True

    def _god_loop(self):
        while not self.god_stop.wait(self.GOD_HZ):
            try:
                with self.lock:
                    self._god_tick()
            except Blocked:
                pass
            except Exception as exc:
                self.last_error = str(exc)

    def _god_tick(self):
        if not self.god_on:
            return
        g = self.game
        if not g.M.alive or g.M.refuse:
            return
        if g.world != self.god_world:
            # 换局：上一次的地址全部作废，等主 tick 重扫。
            self.god_world = g.world
            self.god_mine = []
            self.god_built = 0.0
        now = time.time()
        if now - self.god_built >= self.GOD_REBUILD:
            self.god_built = now
            self._god_rebuild()
        n = 0
        for addr, tgt in self.god_mine:
            hp = g.get_hp(addr)
            if hp > 0 and hp < tgt and g.set_hp(addr, tgt):
                n += 1
        if n:
            self.god_pinned += n

    def _god_rebuild(self):
        """Re-scan our objects and remember the hp value that means "full".

        The scan is the expensive half (one read per object in the table), so
        it rides the 400 ms beat rather than the 12 ms one; between scans the
        pin loop only touches addresses already known to be ours.
        """
        g = self.game
        out = []
        for o in g.objects(40000):
            if o.owner != g.player:
                continue
            t = g.hp_target(o.addr)
            if t and g.get_hp(o.addr) > 0:
                out.append((o.addr, t))
        self.god_mine = out

    def _set_god(self, on):
        if on:
            self.god_on = True
            self.start_god()
            # 立刻扫一次，勾上的同一秒就开始生效，不必等主 tick。
            with self.lock:
                if self.game.refresh() and self.game.in_match:
                    self.god_world = self.game.world
                    self._god_rebuild()
                    self.god_built = time.time()
            return {"on": True, "pinned": self.god_pinned,
                    "watched": len(self.god_mine), "rate": self.GOD_HZ}
        self.god_on = False
        self.god_mine = []
        return {"on": False, "pinned": self.god_pinned}

    # -- 资源获取效率：产出后按倍率补差 --------------------------------
    # 为什么不是「携带量」：proto+0xBC 确实是 dat 里的 ResourceCapacity，
    # 但它在引擎里只在建属性块时被读一次，交付时用的是别的东西 —— 把
    # 131 个村民原型副本的 cap 全改成 3，村民单趟照样背 10 木材。既然
    # 那一格改不动既有单位，就改看得见的那条：盯住四个资源的实际增长，
    # 涨多少补多少。代价是要轮询，好处是任何采集方式都吃得到，而且静
    # 止的时候完全不动。
    AMP_HZ = 0.05               # 秒，20 Hz 足够盖住一次交付
    AMP_SLOTS = (RES_FOOD, RES_WOOD, RES_STONE, RES_GOLD)
    AMP_JUMP = 3000.0           # 单拍涨这么多不是采集，是别处写进来的

    def start_amp(self):
        if self.amp_thread and self.amp_thread.is_alive():
            return False
        self.amp_stop.clear()
        self.amp_thread = threading.Thread(target=self._amp_loop,
                                          name="cheat-amp", daemon=True)
        self.amp_thread.start()
        return True

    def _amp_loop(self):
        while not self.amp_stop.wait(self.AMP_HZ):
            try:
                with self.lock:
                    self._amp_tick()
            except Blocked:
                pass
            except Exception as exc:
                self.last_error = str(exc)

    def _amp_tick(self):
        mult = self.amp_mult
        if mult <= 1.0:
            return
        g = self.game
        if not g.M.alive or g.M.refuse:
            return
        self.amp_beats += 1
        if g.world != self.amp_world or self.amp_beats % 10 == 0:
            if not g.refresh():
                return
            if g.world != self.amp_world:
                # 换局：上局的读数作废，等这一局第一次读到的值当基线。
                self.amp_world = g.world
                self.amp_last = {}
                return
        if not g.in_match:
            self.amp_last = {}
            return
        for slot in self.AMP_SLOTS:
            if slot in self.lock_res:
                # 锁定补满自己会把值拉回目标，两条腿一起走会互相打架。
                continue
            now = g.get_res(slot)
            was = self.amp_last.get(slot)
            self.amp_last[slot] = now
            if was is None:
                continue
            d = now - was
            if d <= 0.0005 or d > self.AMP_JUMP:
                # 掉资源是花掉了，不管；跳一大截是别处写进来的，也不管。
                continue
            extra = d * (mult - 1.0)
            if extra > 0 and g.set_res(slot, now + extra):
                self.amp_last[slot] = g.get_res(slot)
                self.amp_added += extra

    def _amp_on(self, mult):
        try:
            mult = float(mult)
        except (TypeError, ValueError):
            mult = 2.0
        self.amp_mult = max(1.0, min(1000.0, mult))
        self.amp_last = {}
        self.amp_added = 0.0
        self.start_amp()
        g = self.game
        if g.M.alive and g.refresh() and g.in_match:
            self.amp_world = g.world
            for slot in self.AMP_SLOTS:
                self.amp_last[slot] = g.get_res(slot)
        return {"on": True, "mult": self.amp_mult, "added": 0.0}

    def _amp_off(self):
        self.amp_mult = 0.0
        self.amp_last = {}
        return {"on": False, "mult": 1.0, "added": round(self.amp_added)}

    def _loop(self):
        while not self.stop.wait(self.TICK):
            try:
                with self.lock:
                    self._tick()
            except Blocked:
                pass
            except Exception as exc:        # never let the worker die
                self.last_error = str(exc)

    def _tick(self):
        if self.stale_checked and not self.lock_res and not self.regen_rate \
                and not self.ach_on and not self.inject.mounted \
                and not self.hook_want and not self.latch_vals \
                and not self.god_on:
            return
        if not self.stale_checked and self.game.M.alive:
            # Repair whatever a killed previous run left behind, once per
            # attach.  Doing it here rather than in _hook_tick means a plain
            # "open the trainer, attach, tick nothing" still cleans up.
            self.stale_checked = True
            self.inject.recover_stale()
        # The achievement flag is cleared before the gate check on purpose: it
        # is not a memory edit of live game state but of a "was this a modded
        # match" marker, and it must be cleared in the lobby too, where
        # refresh() refuses because no match has started yet.
        if self.ach_on and self.game.M.alive:
            if not self.ach.located and self.game.M.base:
                self.ach.locate()
            if self.ach.located:
                self.ach.clear_loose()
        if self.hook_want or self.inject.mounted:
            self._hook_tick()
        if self.latch_vals:
            self._latch_tick()
        if not self.lock_res and not self.regen_rate:
            return
        if not self.game.M.alive:
            # 游戏重启过：旧 handle 指向一个不存在的进程，每一次读都是 None，
            # 而页面还在说「连上了」。资源锁定于是变成「勾上写一次、之后再
            # 也不补」。这里自己重开一次，用户不必去点「连接」。
            if not self.game.attach():
                return
            self.stale_checked = False
        if not self.game.refresh() or self.game.M.refuse:
            return
        for slot, val in list(self.lock_res.items()):
            # Absolute gap, not a percentage.  The old `< val * 0.999` meant a
            # lock of 999999 tolerated 999 lost resources before it refilled, so
            # the page looked like it wrote the number once and then stopped.
            here = self.game.get_res(slot)
            if here < val - LOCK_EPS:
                self.game.set_res(slot, val)
                self.lock_writes += 1
        if self.regen_rate > 0:
            self._regen_tick()

    def _hook_tick(self):
        """Keep the vtable hooks in step with the checkboxes.

        Three jobs, all cheap enough for the 400 ms beat:
          * drop the mount when the world changed -- the pointers frozen in the
            flags root belong to the old match, and every stub would refuse to
            fire anyway, so a fresh mount is the only way the switches keep
            working across "back to menu, new game";
          * keep the flags dword equal to the checkboxes, which is the whole
            on/off mechanism;
          * re-run attach every fifth beat, because units and buildings are
            created continuously and a new object starts out pointing at the
            pristine table.
        """
        n, g = self.inject, self.game
        if not g.refresh() or not g.in_match:
            return
        if n.mounted and (g.world != self.hook_world or g.player != self.hook_world_p):
            # New match: the old mount is dead weight.  release() is not called
            # while objects may still point at the copies, so the pages are
            # simply forgotten; detach_all in the old world already ran below.
            n.reset()
        if self.hook_want:
            if not n.mounted:
                if not n.setup():
                    self.last_error = n.note
                    self.hook_want = 0
                    return
                self.hook_world = g.world
                self.hook_world_p = g.player
                self.hook_ticks = 0
                n.attach_mine(self.hook_all_players)
            if n.flags != self.hook_want:
                n.set_flags(self.hook_want)
            self.hook_ticks += 1
            if self.hook_ticks % 5 == 0:
                n.attach_mine(self.hook_all_players)
        elif n.mounted and n.flags:
            n.set_flags(0)

    # -- latches ---------------------------------------------------------
    # 页面上每一行「开关」都走这一对：勾上 = 现在写进去并记住值，取消 = 逐
    # 字节还原。两组动作写在同一张表里，是为了让「加了一行却没有退路」这件
    # 事在代码里根本写不出来。
    def _latch_pair(self, k, v):
        c = self.cheats
        pairs = {
            "los":      (lambda: c.set_los(v),          c.restore_los),
            "work":     (lambda: c.mul_work(v),         c.restore_work),
            "carry":    (lambda: c.mul_carry(v),        c.restore_carry),
            "amp":      (lambda: self._amp_on(v),       self._amp_off),
            "atkspeed": (lambda: c.mul_atk_speed(v),    c.restore_atk_speed),
            "attack":   (lambda: c.mul_attack(v),       c.restore_attack),
            "maxhp":    (lambda: c.mul_max_hp(v),       c.restore_max_hp),
            "armor":    (lambda: c.mul_armor(int(v)),   c.restore_armor),
            "mspeed":   (lambda: c.set_speed_all(v),    c.restore_speed_all),
            "gspeed":   (lambda: c.set_game_speed(v),   c.restore_game_speed),
            "popcap":   (lambda: c.set_pop_cap(int(v)), c.pop_restore),
            "nodes":    (lambda: c.fill_nodes(v),       c.restore_nodes),
        }
        return pairs.get(k)

    def _latch(self, args):
        """勾上就是现在写进去，取消就是原路退回。"""
        k = str(args.get("k", ""))
        on = bool(args.get("on", True))
        try:
            v = float(args.get("v", 0))
        except (TypeError, ValueError):
            v = 0.0
        pair = self._latch_pair(k, v)
        if pair is None:
            raise Blocked("没有这个开关：%s" % k)
        if on:
            n = pair[0]()
            self.latch_vals[k] = v
            return {"k": k, "on": True, "n": n}
        n = pair[1]()
        self.latch_vals.pop(k, None)
        return {"k": k, "on": False, "n": n}

    def _latch_tick(self):
        """New match: the prototypes are reloaded, so every latch is replayed."""
        g = self.game
        if not g.refresh() or not g.in_match:
            return
        if g.world == self.latch_world:
            return
        self.latch_world = g.world
        for k, v in list(self.latch_vals.items()):
            pair = self._latch_pair(k, v)
            if pair is not None:
                pair[0]()
        if self.regen_rate > 0:
            # The prototypes were reloaded, so the regeneration field is back
            # to whatever the data says. Put the user's rate back on them.
            self._apply_regen()


    def _regen_tick(self):
        # Only the part the engine field cannot express. Everything up to
        # REGEN_NATIVE_CAP is already being healed by the game itself, so
        # healing it here as well would double the advertised rate.
        over = self.regen_rate - REGEN_NATIVE_CAP
        if over <= 0:
            self.regen_budget = 0.0
            return
        self.regen_budget = min(self.regen_budget + over * self.TICK, over * 2)
        step = self.regen_budget
        if step < 1:
            return
        if self.regen_all:
            objs = [o.addr for o in self.game.objects(40000)
                    if o.owner == self.game.player]
        else:
            objs = [o for o in self.game.selection()
                    if self.game.M.q(o + 0x18) == self.game.player]
        healed = 0
        for addr in objs:
            if self.game.add_hp(addr, step):
                healed += 1
        if healed:
            self.regen_budget = max(0.0, self.regen_budget - step)

    # -- one-shot operations -------------------------------------------
    def call(self, fn, *a, **kw):
        with self.lock:
            try:
                self.game.require()
                out = fn(*a, **kw)
                self.last_error = ""
                return {"ok": True, "result": out, "status": self.status()}
            except Blocked as exc:
                self.last_error = str(exc)
                return {"ok": False, "error": str(exc), "status": self.status()}

    # -- calls the page makes -------------------------------------------
    def act(self, what, args):
        what = (what or "").strip()
        g, c = self.game, self.cheats

        def num(key, default=0.0):
            try:
                return float(args.get(key, default))
            except (TypeError, ValueError):
                return default

        # attach and detach are exempt from the gate: require() would refuse
        # them precisely because there is no match yet, which is the state you
        # are trying to leave.  Every other verb goes through call(), and every
        # call() starts with require().
        if what == "attach":
            with self.lock:
                ok = self.attach()
                return {"ok": ok, "error": "" if ok else (self.game.M.refuse
                        or "没找到游戏进程"),
                        "result": {"attached": ok},
                        "status": self.status()}
        if what == "detach":
            with self.lock:
                self._detach()
                return {"ok": True, "result": True, "status": self.status()}

        table = {
            "resources": lambda: self._set_resources(args),
            "lockres": lambda: self._lock_res(args),
            "restore_health": lambda: self._restore_health(),
            "regen": lambda: self._set_regen(args),
            "speed": lambda: self._set_speed(num("v", 2.0)),
            "popcap": lambda: self._set_popcap(num("v", 500)),
            "popzero": lambda: self._pop_zero(),
            "popfree": lambda: c.pop_free(),
            "los": lambda: c.set_los(num("v", 40)),
            "work": lambda: c.mul_work(num("v", 5)),
            "carry": lambda: c.mul_carry(num("v", 10)),
            "atkspeed": lambda: c.mul_atk_speed(num("v", 3)),
            "attack": lambda: c.mul_attack(num("v", 3)),
            "attackoff": lambda: c.restore_attack(),
            "maxhp": lambda: c.mul_max_hp(num("v", 5)),
            "buffall": lambda: self._set_buffall(bool(args.get("on", True))),
            "buffoff": lambda: c.buff_off(),
            "restore_all": lambda: self._restore_all(),
            "teleport": lambda: c.teleport(),
            "all_friends": lambda: c.all_friends(),
            "nodes": lambda: c.fill_nodes(num("v", 999999)),
            "clear_enemy": lambda: c.clear_enemy_health(num("v", 1)),
            "ach": lambda: self._set_ach(bool(args.get("on", True))),
            "god": lambda: self._set_god(bool(args.get("on", True))),
            "godhook": lambda: self._set_hook("god",
                                              bool(args.get("on", True))),
            "instant_units": lambda: self._set_hook("units",
                                                    bool(args.get("on", True))),
            "instant_build": lambda: self._set_hook("build",
                                                    bool(args.get("on", True))),
            "instant_research": lambda: self._set_hook(
                "research", bool(args.get("on", True))),
            "latch": lambda: self._latch(args),
            "buff_custom": lambda: c.buff_custom(args),
            "hook_off": lambda: self.hook_off(),
            "read_selected": lambda: self._read_selected(),
            "apply_selected": lambda: self._apply_selected(args),
        }
        fn = table.get(what)
        if fn is None:
            return {"ok": False, "error": "没有这个操作：%s" % what}
        return self.call(fn)

    def _restore_all(self):
        """One button, everything back: the vtables first, then the numbers.

        Turning the hooks off is part of "还原" -- leaving four injected
        switches live while the page says everything was restored is the one
        way this button could lie.
        """
        self.latch_vals.clear()
        self.lock_res = {}
        self._amp_off()
        return self.cheats.restore_everything()

    def _detach(self):
        with self.lock:
            self.god_on = False
            self.god_mine = []
            self.amp_mult = 0.0
            self.amp_last = {}
            self.hook_off()
            self.inject.release()
            self.cheats.reset()
            self.game.detach()
            self.stale_checked = False
        return True

    # -- injected features ---------------------------------------------
    # One bit per checkbox.  The page flips a bit; _hook_tick mounts, updates
    # the flags dword, and keeps re-attaching new objects.  A mount is done on
    # the spot rather than on the next beat, because the page answered the
    # click and the answer should be true when it is drawn.
    # buff_all writes the same eight Recs the individual switches use, so it
    # cannot be a bare verb: after 取消 those eight switch rows would still
    # say "on" and _latch_tick would replay them into the next match.
    BUFF_VALS = (("los", 14), ("atkspeed", 20), ("work", 20), ("carry", 100),
                 ("maxhp", 10), ("attack", 10), ("armor", 100), ("mspeed", 6.0))

    def _set_buffall(self, on):
        if on:
            done = self.cheats.buff_all()
            # Registered as latches so a new match replays them and so the
            # eight switch rows have a value to compare against, but the page
            # sends the buff row's own checkbox, not theirs.
            for k, v in self.BUFF_VALS:
                self.latch_vals[k] = float(v)
            return done
        n = self.cheats.buff_undo()
        for k, _v in self.BUFF_VALS:
            self.latch_vals.pop(k, None)
        return {"ok": n}

    def _set_hook(self, which, on):
        from .cheatinject import (F_BUILD, F_GOD, F_RESEARCH, F_TRAINING,
                                  FLAG_NAMES)

        bit = {"god": F_GOD, "units": F_TRAINING, "build": F_BUILD,
               "research": F_RESEARCH}.get(which, 0)
        if not bit:
            return {"error": "没有这个开关：%s" % which, "on": False}
        if on:
            self.hook_want |= bit
            self.start()
            # Mount synchronously so the answer is honest: the page asked for
            # this now, and "开着了，等一秒" is a worse answer than doing it.
            self._hook_tick()
        else:
            self.hook_want &= ~bit
            if self.inject.mounted:
                self.inject.set_flags(self.inject.flags & ~bit)
            if not self.hook_want:
                self.hook_off()
        names = [n for b, n in FLAG_NAMES if self.hook_want & b]
        return {"on": bool(self.hook_want & bit),
                "want": self.hook_want,
                "flags": "/".join(names) if names else "全关",
                "mounted": self.inject.mounted,
                "broken": self.inject.broken,
                "attached": self.inject.attached,
                "note": self.inject.describe()}

    def hook_off(self):
        """Put every vtable back and stop touching the flags dword."""
        n = self.inject
        self.hook_want = 0
        if not n.mounted:
            return 0
        back = n.detach_all()
        n.reset()
        return back

    def _set_ach(self, on):
        """Tick / untick 「允许成就结算」.

        Turning it off does not write the restriction flag back: putting it
        back would be re-locking achievements for a match that already ran
        without the restriction, and the next new_match sets it anyway.
        """
        self.ach_on = on
        if not on:
            return {"on": False}
        if not self.ach.located:
            self.ach.locate()
        if not self.ach.located:
            return {"on": False, "located": False, "note": self.ach.note}
        self.start()
        return {"on": True, "located": True, "note": self.ach.describe(),
                "cleared": self.ach.clear_loose()}

    def _set_resources(self, args):
        n = 0
        for slot, _name in RES_NAMES:
            key = str(slot)
            if key not in args:
                continue
            try:
                v = float(args[key])
            except (TypeError, ValueError):
                continue
            if 0 <= v <= 1e7 and self.game.set_res(slot, v):
                n += 1
        return n

    def _lock_res(self, args):
        want = {}
        for slot, _name in RES_NAMES:
            key = str(slot)
            if key not in args:
                continue
            try:
                v = float(args[key])
            except (TypeError, ValueError):
                continue
            if v > 0:
                want[slot] = v
        self.lock_res = want
        if want:
            # 勾上的这一刻就写一次。原先靠随后的 _tick（最多 400 毫秒），
            # 看上去像「勾选只是设了个目标值」，而真正的补满是后台的事；
            # 先写一次，勾上和数字变化才和眼睛看到的一致。
            for slot, v in want.items():
                if self.game.set_res(slot, v):
                    self.lock_writes += 1
            self.start()
        return len(want)

    def _restore_health(self):
        n = skip = 0
        for o in self.game.objects(40000):
            if o.owner != self.game.player:
                continue
            t = self.game.hp_target(o.addr)
            if not t or not self.game.get_hp(o.addr) > 0:
                continue
            if self.game.hp_effective(o.addr) >= self.game.get_max_hp(o.addr):
                skip += 1
                continue
            if self.game.set_hp(o.addr, t):
                n += 1
        return {"healed": n, "already_full": skip}

    def _regen_targets(self):
        """Which prototypes the regeneration applies to, as addresses."""
        out = []
        seen = set()
        if self.regen_all:
            for proto in self.game.my_defs():
                if proto not in seen:
                    seen.add(proto)
                    out.append(proto)
        else:
            for addr in self.game.selection():
                proto = self.game.proto_of(addr)
                if proto and proto not in seen:
                    seen.add(proto)
                    out.append(proto)
        return out

    def _apply_regen(self):
        """Push the current rate onto the engine field of every target."""
        targets = self._regen_targets()
        n = self.cheats.native_regen(self.regen_rate, targets)
        return n, len(targets)

    def _set_regen(self, args):
        try:
            v = float(args.get("v", 0))
        except (TypeError, ValueError):
            v = 0.0
        v = max(0.0, min(v, 100000.0))
        self.regen_rate = v
        self.regen_all = bool(args.get("all", True))
        self.regen_budget = 0.0
        if v > 0:
            self.start()
        written, targets = self._apply_regen()
        if v <= 0:
            # 0 means off: put the field back instead of leaving a written
            # prototype behind.
            self.cheats.restore_regen_all()
        return {"rate": v, "protos": written, "targets": targets,
                "native_rate": min(v, REGEN_NATIVE_CAP),
                "poll_rate": max(0.0, v - REGEN_NATIVE_CAP),
                "all": self.regen_all}

    def _set_speed(self, v):
        return self.game.set_game_speed(max(0.5, min(v, 8.0)))

    def _set_popcap(self, v):
        return self.cheats.set_pop_cap(max(1, min(int(v), 1000000)))

    def _pop_zero(self):
        """Zero the used population and report the housing that survived.

        Returning the numbers instead of a bare True lets the page say what
        actually happened -- the whole point of the fix is that the housing
        ceiling does NOT move, and only a printed figure proves it.
        """
        g = self.game
        used = g.get_res(POP_USED)
        headroom = g.get_res(POP_HEADROOM)
        cap = g.get_res(POP_CAP)
        if not self.cheats.pop_zero():
            return None
        headroom = g.get_res(POP_HEADROOM)
        return {"used": int(round(used)),
                "headroom": int(round(headroom)),
                "housing": int(round(headroom)),
                "cap": int(round(cap))}

    # -- attribute panel -------------------------------------------------
    ATTRS = ("maxhp", "los", "speed", "attack", "melee", "pierce", "range",
             "reload")

    def _read_selected(self):
        protos, count = self.game.selected_protos()
        if not protos:
            return {"protos": 0, "objects": count, "values": None}
        pr = protos[0]
        return {"protos": len(protos), "objects": count,
                "defid": self.game.def_id(pr),
                "values": {
                    "maxhp": self.game.get_def_maxhp(pr),
                    "los": self.game.get_def_float(pr, F_LOS),
                    "speed": self.game.get_def_float(pr, F_SPEED),
                    "attack": self.game.primary_attack(pr),
                    "melee": self.game.get_combat(pr, 0, CLS_MELEE),
                    "pierce": self.game.get_combat(pr, 0, CLS_PIERCE),
                    "range": self.game.get_def_float(pr, F_RANGE_R),
                    "reload": self.game.get_def_float(pr, F_RELOAD_R),
                }}

    def _apply_selected(self, args):
        if args.get("scope") == "all":
            protos = self.game.my_defs()
        else:
            protos, _n = self.game.selected_protos()
        if not protos:
            raise Blocked("先在游戏里选中你自己的单位")
        ok = fail = 0
        for pr in protos:
            for name in self.ATTRS:
                if name not in args:
                    continue
                try:
                    v = float(args[name])
                except (TypeError, ValueError):
                    continue
                done = False
                if name == "maxhp":
                    done = self.game.set_def_maxhp(pr, int(v))
                elif name == "los":
                    done = self.game.set_def_float(pr, F_LOS, v)
                elif name == "speed":
                    done = self.game.set_def_float(pr, F_SPEED, v)
                elif name == "range":
                    done = (self.game.set_def_float(pr, F_RANGE_R, v)
                            and self.game.set_def_float(pr, F_RANGE, v))
                elif name == "reload":
                    done = (self.game.set_def_float(pr, F_RELOAD_R, v)
                            and self.game.set_def_float(pr, F_RELOAD, v))
                elif name == "attack":
                    cls = self.game.primary_class(pr)
                    if cls is not None:
                        done = (self.game.set_combat(pr, 1, cls, int(v))
                                and self.game.set_def_short(pr, F_ATK, int(v)))
                elif name == "melee":
                    done = (self.game.set_combat(pr, 0, CLS_MELEE, int(v))
                            and self.game.set_def_short(pr, F_MELEE, int(v)))
                elif name == "pierce":
                    done = (self.game.set_combat(pr, 0, CLS_PIERCE, int(v))
                            and self.game.set_def_short(pr, F_PIERCE, int(v)))
                ok += 1 if done else 0
                fail += 0 if done else 1
        return {"protos": len(protos), "ok": ok, "fail": fail}


_session = None
_session_lock = threading.Lock()


def session():
    """The process-wide session, created on first use."""
    global _session
    if _session is None:
        with _session_lock:
            if _session is None:
                _session = Session()
    return _session
