# -*- coding: utf-8 -*-
"""Injection-backed features: invincibility and the three instant-* switches.

WHY THESE FOUR CANNOT BE PLAIN WRITES
------------------------------------
Everything else in cheat.py writes a *value* the engine already reads: a
resource, a hit point, a prototype field.  The four features here are
decisions the engine makes inside its own code -- "does this damage land?",
"is this queue item finished?", "is this conversion allowed?" -- and no field
holds the answer.  The answer is computed in a function the object vtable
points at, so the pointer is what changes.

WHAT IS TOUCHED, EXACTLY
------------------------
* one VirtualAllocEx page: the flags root, a dword every stub tests;
* one VirtualAllocEx page per object kind, holding a byte copy of the
  original 0x998-byte (unit) or 0xb08-byte (building) vtable with five or
  three of its entries repointed at our stubs;
* the first qword of each affected object -- its vtable pointer -- which
  every teardown path writes back to the original.

NO MAPPED IMAGE IS EVER WRITTEN.  The game .text is not patched, its page
protection is not changed, nothing lands inside the exe address range.  The
hooks live entirely in pages this process asked the kernel for.

WHY THE STUBS END UP PAGE_EXECUTE_READ AND NOT RWX
--------------------------------------------------
The pages are allocated PAGE_READWRITE, filled, then flipped to
PAGE_EXECUTE_READ page by page.  RWX is the loudest private-page signature a
heuristic scanner looks for and it buys nothing here: the stubs never patch
themselves.  Verified by disassembly -- all five carry zero RIP-relative
operands, every absolute value is a movabs placeholder relocate() rewrites at
copy time -- so execute-only is enough, and no page in the game process is
ever simultaneously writable and executable because of this module.

WHY EVERY STUB DISARMS ITSELF ON A STALE SNAPSHOT
-------------------------------------------------
Each stub opens with a chain of comparisons against pointers frozen at mount
time: game, world, player vector, vector end, local index, the player object
itself (kind 1, marker 601), its resource block, its definitions array, and
the clock.  Any mismatch -- a new match, a reloaded world, an object from a
different generation -- and it writes 0 over the whole flags dword and falls
through to the original function.

That is why a leftover hook is safe: it cannot fire on the wrong object, it
can only stop working.  The clock comparison is the same trick in miniature:
the stub records the last tick it saw and refuses to act if the clock moved
backwards, so a paused or rewound world cannot replay it.

WHAT EACH STUB DOES ONCE IT DECIDES TO ACT
------------------------------------------
* rate     (vtable+0x278) -- returns 100000.0f as the regeneration amount,
  but only for our own units whose type byte is exactly 2.  Not a multiplier.
* queue    (vtable+0x270) -- one stub for three flags: bit 2 answers
  "training finished", bit 8 "research finished", bit 4 "construction
  finished".  Each branch returns the no-time-left constant for its own
  caller; the three original functions are identified at entry by comparing
  the return address against the three known call sites.
* damage   (vtable+0xb8)  -- counts hits on our units.  It does not change the
  damage; the multiplier lives in Cheats.mul_attack, which rewrites the attack
  array, i.e. a real value the engine reads.
* incoming (vtable+0xf0)  -- same shape, same accounting.
* update   (vtable+0x30)  -- the conversion/garrison path; it stomps a word in
  the conversion record and bumps a counter.

Nothing above reads or writes a file, a save, or the profile.
"""

import base64

from .cheat import VT_BUILDING, VT_UNIT, M64, _p32, _p64, _u64
from .cheatblobs import (B64_DAMAGE, B64_INCOMING, B64_REGEN, B64_TRAINING,
                         B64_UNIT_UPDATE)

# The flags dword at root+0.  A stub whose bit is clear falls through.
F_REGEN = 1
F_TRAINING = 2
F_BUILD = 4
F_RESEARCH = 8
F_GOD = 16

FLAG_NAMES = ((F_GOD, "无敌"), (F_TRAINING, "生产"), (F_BUILD, "建造"),
              (F_RESEARCH, "研究"))

# The 40-byte header in front of every cloned vtable.  recover_stale and
# detach_all read it back to find the original table, which is what makes the
# "the trainer got force-killed" case repairable instead of a restart.
MAGIC = b"NE117R2" + bytes(1)

ROOT_SIZE = 0x1000
CLONE_SIZE = 0x5000
BODY_AT = 0x2000            # the cloned vtable itself
VNOTE_AT = 0x2008           # what objects point at: body + 8, see below

# Slots we overwrite in the copied vtable.  The offsets are into the body,
# which starts 8 bytes before the vtable, hence slot+0x278 equals body+0x280.
S_RATE = 0x278
S_RATE2 = 0x270
S_DAMAGE = 0xB8
S_INCOMING = 0xF0
S_UPDATE = 0x30

# Guard values: what must sit in each slot of a pristine table.  This is a
# version check done against the live image rather than against a version
# string, so an updated exe refuses to mount instead of mounting garbage.
GU_UNIT = ((S_RATE, 0x12B6710), (S_RATE2, 0x11393D0), (S_DAMAGE, 0x12B9AD0),
           (S_INCOMING, 0x12C5300), (S_UPDATE, 0x12BCD40))
GU_BLD = ((S_RATE, 0x12B6710), (S_RATE2, 0x11393D0), (S_DAMAGE, 0x12B9AD0))

# Placeholder immediates inside the stubs.  relocate() rewrites each one.  The
# bare image base goes last: it is the shortest pattern and therefore the one
# most likely to occur by accident.
PAT = (0x1122334455667788, 0x2233445566778899, 0x33445566778899AA,
       0x445566778899AABB, 0x5566778899AABBCC, 0x66778899AABBCCDD,
       0x1777334455667788)

PAGE_EXECUTE_READ = 0x20


def _rep(buf, pat, val):
    """Replace every little-endian occurrence of pat with val in place.

    A replacement is not rescanned: the patterns are chosen so no value we
    write can contain a later pattern.
    """
    p = pat.to_bytes(8, "little")
    v = (val & M64).to_bytes(8, "little")
    i = 0
    while True:
        i = buf.find(p, i)
        if i < 0:
            return
        buf[i:i + 8] = v
        i += 8


def relocate(src, root, original, base):
    """Copy a stub and bake in the absolute addresses it needs."""
    buf = bytearray(src)
    _rep(buf, PAT[0], root)
    _rep(buf, PAT[1], original)
    _rep(buf, PAT[2], base + 0x43552B8)     # the game pointer slot
    _rep(buf, PAT[3], base + 0xBBC984)      # caller site, training
    _rep(buf, PAT[4], base + 0xBBB2D0)      # caller site, build
    _rep(buf, PAT[5], base + 0x3227700)     # caller site, research
    _rep(buf, PAT[6], base)
    return bytes(buf)


def _replace_q(buf, off, v):
    buf[off:off + 8] = _p64(v)


class Inject(object):
    """Mounts, maintains and removes the vtable hooks.

    Holds no lock of its own: Session owns it and every entry point here is
    called under that lock.
    """

    def __init__(self, game):
        self.game = game
        self.root = 0
        self.flags = 0
        self.clones = {}        # original vtable -> our copy
        self.clone_kind = {}    # our copy -> 1 unit / 2 building
        self.pages = []         # every page we allocated, for release()
        self.attached = 0       # objects currently pointing at a copy
        self.broken = False
        self.note = ""

    # -- helpers -------------------------------------------------------
    @property
    def mounted(self):
        return self.root != 0

    def _guards_ok(self, vt, kind):
        g = self.game
        for off, rva in (GU_UNIT if kind == 1 else GU_BLD):
            want = g.base + rva
            got = g.M.q(vt + off)
            if got != want:
                self.note = ("钩子位置对不上 vtable+0x%X 应为 +0x%X 实际 0x%X"
                             " 游戏更新过就先别开这四项" % (off, rva, got))
                return False
        return True

    def _is_our_clone(self, vt):
        # Delegates to Game so there is exactly one definition of the marker;
        # attach_mine and Game.objects must agree, or a hooked object would
        # vanish from the readings the page shows.
        return self.game.clone_kind(vt) != 0

    # -- root ----------------------------------------------------------
    def setup(self):
        """Allocate the flags root and freeze this match pointers into it."""
        self.reset()
        g = self.game
        if not g.refresh() or g.M.refuse:
            return False
        root = g.M.alloc(ROOT_SIZE)
        if not root:
            self.note = "分配不到 flags 区 注入没有开始"
            return False
        if not g.M.write(root, bytes(0x200)):
            self.note = "flags 区写不进去 注入没有开始"
            return False
        meta = bytearray(0x60)
        for i, v in enumerate((g.game, g.world, g.vec, g.fin, g.player,
                               g.resources, g.defs, g.clock)):
            meta[i * 8:i * 8 + 8] = _p64(v)
        meta[0x40:0x44] = _p32(g.index)
        meta[0x44:0x48] = _p32(g.time)
        meta[0x48:0x50] = _p64(g.base + VT_UNIT)
        meta[0x50:0x58] = _p64(g.base + VT_BUILDING)
        # Written at root+8, not root: the first qword is the flags dword and
        # the stubs read index/time from +0x48/+0x4c of the root, which is
        # meta+0x40/+0x44 here.
        if not g.M.write(root + 8, bytes(meta)):
            g.M.free(root)
            self.note = "flags 区写不进去 注入没有开始"
            return False
        self.root = root
        self.pages.append(root)
        self.flags = 0
        self.note = "已挂载 root=0x%X" % root
        return True

    def set_flags(self, f):
        if not self.root:
            return False
        if not self.game.M.wu(self.root, f):
            return False
        self.flags = f
        return True

    # -- clone / attach ------------------------------------------------
    def clone(self, vt, kind):
        hit = self.clones.get(vt)
        if hit:
            return hit
        g = self.game
        size = 0x998 if kind == 1 else 0xB08
        if not self._guards_ok(vt, kind):
            self.broken = True
            return 0
        body = g.M.read(vt - 8, size)
        if not body:
            self.note = "读原始 vtable 失败"
            self.broken = True
            return 0
        body = bytearray(body)
        a = g.M.alloc(CLONE_SIZE)
        if not a:
            self.note = "分配不到克隆页"
            self.broken = True
            return 0

        base, root = g.base, self.root
        code_pages = set()
        placed = [
            (0x1000, B64_REGEN, g.M.q(vt + S_RATE), S_RATE + 8, 1),
            (0x1400, B64_TRAINING, g.M.q(vt + S_RATE2), S_RATE2 + 8, 1),
            (0x3000, B64_DAMAGE, g.M.q(vt + S_DAMAGE), S_DAMAGE + 8, 3),
        ]
        if kind == 1:
            placed.append((0x3800, B64_INCOMING, g.M.q(vt + S_INCOMING),
                           S_INCOMING + 8, 3))
            placed.append((0x4400, B64_UNIT_UPDATE, g.M.q(vt + S_UPDATE),
                           S_UPDATE + 8, 4))

        for at, b64, original, slot, page in placed:
            code = relocate(base64.b64decode(b64), root, original, base)
            if not g.M.write(a + at, code):
                self.note = "写 stub 失败 0x%X" % at
                self.broken = True
                return 0
            _replace_q(body, slot, a + at)
            code_pages.add(page)

        if not g.M.write(a + BODY_AT, bytes(body)):
            self.note = "写克隆 vtable 失败"
            self.broken = True
            return 0

        meta = bytearray(40)
        meta[0:8] = MAGIC
        meta[8:16] = _p64(root)
        meta[16:24] = _p64(vt)      # canonical table, for the repair pass
        meta[24:32] = _p64(vt)
        meta[32:36] = _p32(size)
        meta[36:40] = _p32(kind)
        if not g.M.write(a, bytes(meta)):
            self.broken = True
            return 0

        # Code pages lose their write permission once the bytes are in.  The
        # body page keeps PAGE_READWRITE: it holds function pointers the game
        # reads, never executes as data.
        for page in sorted(code_pages):
            g.M.protect(a + page * 0x1000, 0x1000, PAGE_EXECUTE_READ)

        nv = a + VNOTE_AT
        self.pages.append(a)
        self.clones[vt] = nv
        self.clone_kind[nv] = kind
        return nv

    def attach_mine(self, all_players=False):
        """Point every own object at the cloned table.  Returns how many moved.

        Always clones from the pristine table, never from a clone: a second
        pass over an object we already hooked would read a body whose guards we
        rewrote, fail the check, and mark the whole feature broken.
        """
        g = self.game
        if not self.root or not g.refresh() or g.M.refuse:
            return 0
        ptrs, cnt = self._object_ptrs()
        if not ptrs:
            return 0
        moved = 0
        for i in range(cnt):
            p = _u64(ptrs, i * 8)
            if p < 0x10000 or (p & 7):
                continue
            h = g.M.read(p, 0x190)
            if not h:
                continue
            if int.from_bytes(h[8:12], "little") != i:
                continue
            if h[0x188] > 2:
                continue
            owner = _u64(h, 0x18)
            if not all_players and owner != g.player:
                continue
            vt = _u64(h)
            if vt == g.base + VT_UNIT:
                kind = 1
            elif vt == g.base + VT_BUILDING:
                kind = 2
            elif self._is_our_clone(vt):
                continue        # already ours from an earlier pass
            elif h[0x0F] == 0x46:
                kind = 1
            elif h[0x0F] == 0x50:
                kind = 2
            else:
                continue
            nv = self.clone(g.base + VT_UNIT if kind == 1
                            else g.base + VT_BUILDING, kind)
            if not nv or vt == nv:
                continue
            if g.M.wq(p, nv):
                moved += 1
        if moved:
            # Recounted rather than accumulated: the engine recreates objects
            # (a construction site becoming a building, a unit leaving a
            # garrison), so "+=" drifts and the number on the page stops
            # matching what is actually hooked.
            self.attached = self.count_attached()
        return moved

    def count_attached(self):
        """How many objects currently point at one of our copies."""
        ptrs, cnt = self._object_ptrs()
        if not ptrs:
            return 0
        g = self.game
        n = 0
        for i in range(cnt):
            p = _u64(ptrs, i * 8)
            if p < 0x10000 or (p & 7):
                continue
            if self._is_our_clone(g.M.q(p)):
                n += 1
        return n

    # -- repair / removal ----------------------------------------------
    def recover_stale(self):
        """Undo hooks left behind by a force-killed earlier run.

        The clone pages outlive the process that made them: nobody holds the
        handle, but the objects still point into them.  Every object whose
        vtable carries our header is written back to the canonical table named
        in that header.  Without this, "I killed the trainer while
        invincibility was on" reads as "invincibility is stuck on until the
        game restarts".
        """
        g = self.game
        if not g.refresh() or g.M.refuse:
            return 0
        ptrs, cnt = self._object_ptrs()
        if not ptrs:
            return 0
        fixed = 0
        for i in range(cnt):
            p = _u64(ptrs, i * 8)
            if p < 0x10000 or (p & 7):
                continue
            vt = g.M.q(p)
            if not self._is_our_clone(vt):
                continue
            canon = _u64(g.M.read(vt - VNOTE_AT, 40) or bytes(40), 16)
            if canon in (g.base + VT_UNIT, g.base + VT_BUILDING):
                if g.M.wq(p, canon):
                    fixed += 1
        if fixed:
            self.note = "清理了上一次残留的钩子 %d 个对象已还原" % fixed
        return fixed

    def detach_all(self):
        """Stop every hook: flags first, then the pointers."""
        g = self.game
        if not g.refresh():
            return 0
        if self.root:
            self.set_flags(0)
        ptrs, cnt = self._object_ptrs()
        if not ptrs:
            return 0
        rev = dict((v, k) for k, v in self.clones.items())
        back = 0
        for i in range(cnt):
            p = _u64(ptrs, i * 8)
            if p < 0x10000:
                continue
            vt = g.M.q(p)
            orig = rev.get(vt)
            if orig:
                if g.M.wq(p, orig):
                    back += 1
                continue
            if self._is_our_clone(vt):
                canon = _u64(g.M.read(vt - VNOTE_AT, 40) or bytes(40), 16)
                if canon in (g.base + VT_UNIT, g.base + VT_BUILDING):
                    if g.M.wq(p, canon):
                        back += 1
        return back

    def _object_ptrs(self):
        g = self.game
        arr = g.M.q(g.world + 0x168)
        cnt = g.M.u(g.world + 0x174)
        if arr < 0x10000 or not cnt or cnt > 200000:
            return None, 0
        return g.M.read(arr, cnt * 8), cnt

    def reset(self):
        """Forget everything.  Does NOT write to the game.

        Used on detach and on a world change: the pages are abandoned rather
        than freed, because freeing one while an object still pointed at it
        would turn the next engine call into a jump into unmapped memory.
        detach_all() is the path that actually puts the pointers back.
        """
        self.root = 0
        self.flags = 0
        self.clones = {}
        self.clone_kind = {}
        self.attached = 0
        self.broken = False
        # Whatever the last mount had to say is about a page that no longer
        # exists; keeping it made a closed switch report "已挂载 root=0x...".
        self.note = ""

    def release(self):
        """Free every page we ever allocated, after detach_all() put the

        pointers back.  The list spans matches, because a world change abandons
        the pages of the old one; freeing those later is safe -- nothing in the
        new world can point at a table from the previous one -- and it keeps a
        long session from slowly accumulating 24 KB per rematch.
        """
        g = self.game
        pages = list(self.pages)
        self.reset()
        self.pages = []
        if not g.M.handle:
            return
        for a in pages:
            g.M.free(a)

    # -- reporting -----------------------------------------------------
    def describe(self):
        if not self.mounted:
            return self.note or "没有挂载"
        names = [n for bit, n in FLAG_NAMES if self.flags & bit]
        return "已挂载 0x%X 开关=%s 对象=%d%s" % (
            self.root, "/".join(names) if names else "全关",
            self.attached, " 已失效" if self.broken else "")
