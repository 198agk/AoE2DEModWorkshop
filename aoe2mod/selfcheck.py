# -*- coding: utf-8 -*-
"""自检：点一下，说清哪里不对，能修的当场修掉。

为什么要有这个
--------------
这个工具的每一层都靠「游戏现在的样子」活着：.data 里的几个全局偏移、玩家
对象里的字段位置、注入用的五个虚表槽、成就判定那串机器码。游戏一更新，这些
东西不会报错，只会安静地指错地方 —— 写进去的数字跳进隔壁字段，屏幕上表现
成「资源乱跳」或者「这个功能没用」。玩家没法自己判断是哪一层坏了。

所以这里不猜版本号，而是逐层验一个**能证伪**的判据：把已知值读回来、把对象
表走一遍、把特征码比一遍。每一条给出「过 / 可疑 / 不过」和一句人话。

能修的和不能修的
----------------
能修的是**本工具自己造出来的垃圾**：被强杀留下的克隆虚表、关掉的窗口留下
的心跳文件、写了一半的临时文件、老解释器留下的解析缓存、指向一个已经不
存在的进程的连接。删掉或还原就行，不碰游戏、不碰存档、不碰模组。

不能修的是**游戏变了**：版本号对不上、结构对不上、特征码没命中。这种只能
说出来，让人先把那几项关掉 —— 假装能修才是最坏的结果。
"""
import glob
import io
import os
import sys
import time

#: 这套偏移是在这个版本上量的；对不上不是错，只是「没验过」。
KNOWN_VERSION = "101.103.57257"
KNOWN_BUILD = "188329"

#: 版本串要扫 72 MB 的 exe，0.53 秒 —— 比一次自检该花的时间还长，所以记住。
_BANNER = {}

OK, WARN, BAD, NA = "ok", "warn", "bad", "na"


def _item(key, name, state, detail, fix=None, group="程序"):
    return {"key": key, "name": name, "state": state, "detail": detail,
            "fix": fix, "group": group}


def _human(n):
    if n >= 1 << 30:
        return "%.1f GB" % (n / float(1 << 30))
    if n >= 1 << 20:
        return "%.1f MB" % (n / float(1 << 20))
    if n >= 1 << 10:
        return "%.0f KB" % (n / float(1 << 10))
    return "%d B" % n


def _banner(game_root):
    key = os.path.normcase(os.path.abspath(game_root or ""))
    if key in _BANNER:
        return _BANNER[key]
    out = None
    try:
        from .game import version as V
        out = V.banner(game_root)
    except Exception:
        out = None
    _BANNER[key] = out
    return out


# ---------------------------------------------------------------------------
# 环境：不需要游戏在跑
# ---------------------------------------------------------------------------
def _state_dir_items(items):
    from .mod import provenance as PV
    d = PV.state_dir()
    if not os.path.isdir(d):
        items.append(_item("state_dir", "记录目录",
                           WARN, "还没有这个目录：%s（第一次生成模组时会建）" % d))
        return d
    probe = os.path.join(d, ".selfcheck.tmp")
    try:
        with io.open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
        items.append(_item("state_dir", "记录目录", OK, d))
    except (IOError, OSError) as exc:
        items.append(_item("state_dir", "记录目录", BAD,
                           "写不进去：%s（可能是只读目录或权限问题）" % exc))
    return d


def _builds_items(items):
    from .mod import provenance as PV
    path = PV.state_path()
    if not os.path.isfile(path):
        items.append(_item("builds", "构建记录", WARN,
                           "还没有 builds.json：装过的模组会显示成「不是本工具建的」"))
        return
    size = os.path.getsize(path)
    doc = PV.load(path)
    n = len(doc.get("builds") or {})
    items.append(_item("builds", "构建记录", OK,
                       "%d 条，%s" % (n, _human(size))))
    loose = glob.glob(path + ".*")
    junk = [p for p in loose if p.endswith(".tmp")]
    if junk:
        items.append(_item("builds_tmp", "写了一半的临时文件", WARN,
                           "%d 个（%s）" % (len(junk), ", ".join(
                               os.path.basename(p) for p in junk)),
                           fix="删掉"))


def _instance_items(items):
    from .ui import instances as INS
    from .mod import provenance as PV
    d = os.path.join(PV.state_dir(), INS._DIR)
    try:
        names = [n for n in os.listdir(d) if n.endswith(".json")]
        # 写心跳是先写 `.json.tmp` 再 os.replace；进程在那一瞬间被强杀就留下
        # 一个永远没人认领的 tmp。它不会被读，但会一直躺在那儿。
        half = [n for n in os.listdir(d) if n.endswith(".json.tmp")]
    except OSError:
        items.append(_item("instances", "窗口心跳", OK, "没有在跑的其他窗口"))
        return
    now = time.time()
    dead = []
    for name in names:
        p = os.path.join(d, name)
        try:
            if now - os.path.getmtime(p) > INS.STALE_AFTER:
                dead.append(p)
        except OSError:
            continue
    junk = [os.path.join(d, n) for n in half]
    if dead or junk:
        bits = []
        if dead:
            bits.append("%d 个窗口关掉之后留下的心跳（拖拽会去找一个已经不在的窗口）" % len(dead))
        if junk:
            bits.append("%d 个写了一半的心跳" % len(junk))
        items.append(_item("instances", "窗口心跳", WARN, "；".join(bits),
                           fix="删掉"))
    else:
        items.append(_item("instances", "窗口心跳", OK,
                           "%d 个窗口在跑" % len(names)))


#: 这个产品会用两个解释器：包里的 runtime 是 3.12，开发机上的 python 是 3.14。
#: 两份缓存各自有用，互相删只会让下次开工具又冷读一遍 11 MB 的 .dat —— 只
#: 有第三种（别人留下的、早就不用了的）才值得清。
_CACHE_KEEP = ("py312", "py314")


def _cache_items(items):
    from .mod import provenance as PV
    files = sorted(glob.glob(os.path.join(PV.state_dir(), "parse_cache_*.bin")))
    if not files:
        items.append(_item("cache", "解析缓存", OK, "还没生成（第一次读 .dat 会建）"))
        return
    total = sum(os.path.getsize(p) for p in files)
    stale = [p for p in files
             if not any("_" + t + "_" in os.path.basename(p) for t in _CACHE_KEEP)]
    detail = "%d 份，%s" % (len(files), _human(total))
    if stale:
        detail += "；其中 %d 份是别的 Python 留下的" % len(stale)
        items.append(_item("cache", "解析缓存", WARN, detail, fix="清掉不用的那份"))
    else:
        items.append(_item("cache", "解析缓存", OK, detail))


def _upgrade_items(items):
    from .mod import provenance as PV
    d = os.path.join(PV.state_dir(), "upgrade_slots")
    try:
        files = glob.glob(os.path.join(d, "*"))
    except OSError:
        return
    if not files:
        return
    total = sum(os.path.getsize(p) for p in files)
    state = WARN if total > (400 << 20) else OK
    items.append(_item("upgrade", "升级暂存", state,
                       "%d 份，%s%s" % (len(files), _human(total),
                                       "（升级写完就会自己清掉）" if state == WARN else "")))


def _game_files_items(items):
    from .game import locations as L
    root = L.find_game_root()
    if not root:
        items.append(_item("game_root", "游戏目录", BAD,
                           "没找到 AoE2DE（Steam 里装了吗，或者挪过位置）", group="游戏"))
        return
    dat = L.dat_path(root)
    if not os.path.isfile(dat):
        items.append(_item("dat", "数据文件", BAD,
                           "找不到 %s" % dat, group="游戏"))
    else:
        items.append(_item("dat", "数据文件", OK,
                           "%s，%s" % (os.path.basename(dat),
                                      _human(os.path.getsize(dat))), group="游戏"))
    ban = _banner(root)
    if not ban:
        items.append(_item("version", "游戏版本", WARN,
                           "读不到 exe 里的版本串", group="游戏"))
        return
    ver = ban.get("version") or "?"
    build = ban.get("build") or "?"
    if ver.split(".")[:3] == KNOWN_VERSION.split("."):
        items.append(_item("version", "游戏版本", OK,
                           "%s / build %s" % (ver, build), group="游戏"))
    else:
        items.append(_item("version", "游戏版本", WARN,
                           "%s / build %s（这套偏移是在 %s / %s 上量的，没验过）"
                           % (ver, build, KNOWN_VERSION, KNOWN_BUILD), group="游戏"))


def _provenance_items(items):
    from .mod import provenance as PV
    try:
        rep = PV.check()
    except Exception as exc:
        items.append(_item("mods", "已装模组", WARN, "查不动：%s" % exc, group="数据"))
        return
    rows = rep.get("rows") or []
    stale = [r for r in rows if r.get("status") == "stale"]
    edited = [r for r in rows if r.get("status") == "edited"]
    unknown = [r for r in rows if r.get("status") == "unknown"]
    if stale:
        items.append(_item("mods", "已装模组", WARN,
                           "%d 份带着旧数据，游戏更新后会把新内容盖掉：%s"
                           % (len(stale), "、".join(
                               (r.get("title") or r.get("name"))[:22] for r in stale[:3])),
                           group="数据"))
    elif edited:
        # 这一条不给按钮：能修它的动作是「把那份模组重新生成一遍」，那是模组页
        # 上的重建，代价是几秒钟和一次 .dat 写入 —— 自检不该替人按下它。
        items.append(_item("mods", "已装模组", WARN,
                           "%d 份装着的 .dat 和发出去的不是同一个文件：%s"
                           "（在「模组」页对这几份点重建就回到一致）"
                           % (len(edited), "、".join(
                               (r.get("title") or r.get("name") or "?")[:20]
                               for r in edited[:4])),
                           group="数据"))
    else:
        items.append(_item("mods", "已装模组", OK,
                           "%d 份，没有需要重建的（%d 份没有记录）"
                           % (len(rows), len(unknown)), group="数据"))


# ---------------------------------------------------------------------------
# 游戏：连着才有
# ---------------------------------------------------------------------------
def _pid_items(items, s):
    from . import cheat as CH
    pids = CH.find_pids()
    g = s.game
    if not pids:
        items.append(_item("pid", "游戏进程", NA,
                           "没在跑（进单人局后点「连上游戏」）", group="游戏"))
        return False
    if g.M.pid and g.M.pid in pids and g.M.alive:
        items.append(_item("pid", "游戏进程", OK,
                           "PID %d，基址 0x%X" % (g.M.pid, g.M.base), group="游戏"))
        return True
    if g.M.pid and g.M.pid not in pids:
        items.append(_item("pid", "游戏进程", WARN,
                           "连着的 PID %d 已经不在了，现在是 %s"
                           % (g.M.pid, ", ".join(str(p) for p in pids[:3])),
                           fix="重新连上", group="游戏"))
        return False
    items.append(_item("pid", "游戏进程", NA,
                       "在跑（PID %s），但还没连上" % ", ".join(str(p) for p in pids[:3]),
                       fix="连上", group="游戏"))
    return False


def _layout_items(items, s):
    """把一组已知值读回来。这一层坏了，功能会「不报错但没用」。"""
    g = s.game
    if not g.in_match:
        items.append(_item("layout", "内存结构", NA,
                           "还没进局（%s）" % (g.M.refuse or "未知"), group="游戏"))
        return
    M = g.M
    bad = []
    if M.q(g.world) < g.base:
        bad.append("world 虚表不在模块里")
    if M.u(g.player + 0x10) != g.index:
        bad.append("player+0x10 不是玩家槽号")
    if M.u(g.player + 0x90) != 601:
        bad.append("player+0x90 不是 601")
    if g.resources < 0x10000 or not M.read(g.resources, 8):
        bad.append("资源数组读不到")
    vals = [g.get_res(slot) for slot, _n in CH_RES_NAMES()]
    if any(v != v or abs(v) > 1e8 for v in vals):
        bad.append("资源读数不是正常数字：%s" % vals)
    if g.clock < 0x10000 or not M.read(g.clock + 0x18, 4):
        bad.append("时钟读不到")
    defs = g.my_defs()
    if not (50 <= len(defs) <= 8000):
        bad.append("我方原型 %d 个（正常是几百到几千）" % len(defs))
    if defs:
        did = g.def_id(defs[0])
        hp = g.get_def_maxhp(defs[0])
        if not (0 <= did <= 30000) or not (0 <= hp <= 400000):
            bad.append("原型字段读出来是 %d / %d" % (did, hp))
    objs = g.objects(40000)
    mine = [o for o in objs if o.owner == g.player]
    if not mine:
        bad.append("对象表里没有我方单位")
    else:
        o = mine[0]
        if not (0 <= o.hp <= 1e7) or not (0 <= o.maxhp <= 1e7):
            bad.append("单位血量读出来是 %g / %g" % (o.hp, o.maxhp))
    spd = g.game_speed()
    if not (0.05 <= spd <= 100.0):
        bad.append("游戏速度读出来是 %g" % spd)
    if bad:
        items.append(_item("layout", "内存结构", BAD,
                           "；".join(bad) + "。游戏很可能更新过，先别开注入那几项",
                           group="游戏"))
    else:
        items.append(_item("layout", "内存结构", OK,
                           "玩家对象、原型表、对象表、时钟、速度全部读回正常值"
                           "（原型 %d，对象 %d）" % (len(defs), len(objs)), group="游戏"))


def CH_RES_NAMES():
    from . import cheat as CH
    return CH.RES_NAMES


def _stale_items(items, s):
    g = s.game
    if not g.in_match:
        return
    n = 0
    try:
        for p in g.all_object_ptrs():
            if p < 0x10000 or (p & 7):
                continue
            vt = g.M.q(p)
            if vt and g.clone_kind(vt):
                n += 1
    except Exception:
        return
    if n:
        items.append(_item("stale", "残留钩子", WARN,
                           "%d 个对象还指向上一次留下的克隆虚表（强杀修改器留下的）" % n,
                           fix="还原", group="游戏"))
    else:
        items.append(_item("stale", "残留钩子", OK, "没有残留", group="游戏"))


def _inject_items(items, s):
    n = s.inject
    if not n.mounted:
        items.append(_item("inject", "注入槽位", NA,
                           "没挂（真无敌已经不靠它了，只有瞬间生产/建造/研究在用）",
                           group="游戏"))
        return
    if n.broken:
        items.append(_item("inject", "注入槽位", BAD,
                           "挂了但对不上：%s。先在面板上取消那三项" % n.describe(),
                           group="游戏"))
    else:
        items.append(_item("inject", "注入槽位", OK, n.describe(), group="游戏"))


def _ach_items(items, s):
    if not s.game.in_match:
        return
    a = s.ach
    if not a.located:
        a.locate()
    if a.located:
        items.append(_item("ach", "成就放行", OK, a.describe(), group="游戏"))
    else:
        items.append(_item("ach", "成就放行", WARN,
                           "特征码没命中：%s（游戏更新过就对不上了）" % (a.note or "?"),
                           group="游戏"))


def _worker_items(items, s):
    rows = (("cheat-tick", s.thread), ("cheat-god", s.god_thread),
            ("cheat-amp", s.amp_thread))
    alive = ["%s %s" % (name, "在跑" if th and th.is_alive() else "停着")
             for name, th in rows]
    wanted = []
    if s.lock_res or s.regen_rate or s.ach_on or s.latch_vals:
        wanted.append("cheat-tick")
    if s.god_on:
        wanted.append("cheat-god")
    if s.amp_mult > 1.0:
        wanted.append("cheat-amp")
    dead = [w for w in wanted
            if not dict((n, t) for n, t in rows)[w]
            or not dict((n, t) for n, t in rows)[w].is_alive()]
    if dead:
        items.append(_item("workers", "后台线程", WARN,
                           "%s 该在跑却停了" % "、".join(dead), fix="重启", group="游戏"))
    else:
        items.append(_item("workers", "后台线程", OK, "，".join(alive), group="游戏"))


def _pending_items(items, s):
    n = s.cheats.pending
    if n:
        items.append(_item("pending", "待还原的写入", OK,
                           "%d 处（点「还原」能全部写回去）" % n, group="游戏"))
    else:
        items.append(_item("pending", "待还原的写入", OK, "没有改过任何值", group="游戏"))


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def _session():
    from . import cheat as CH
    return CH, CH.session()


def run():
    """跑一遍全部判据。不写任何东西。"""
    t0 = time.time()
    items = []
    _state_dir_items(items)
    _builds_items(items)
    _instance_items(items)
    _cache_items(items)
    _upgrade_items(items)
    _game_files_items(items)
    _provenance_items(items)
    CH, s = _session()
    live = _pid_items(items, s)
    if live:
        try:
            s.game.refresh()
        except Exception:
            pass
    _layout_items(items, s)
    _stale_items(items, s)
    _inject_items(items, s)
    _ach_items(items, s)
    _pending_items(items, s)
    _worker_items(items, s)
    for it in items:
        if it["state"] == OK and it["fix"]:
            it["fix"] = None
    counts = {OK: 0, WARN: 0, BAD: 0, NA: 0}
    for it in items:
        counts[it["state"]] = counts.get(it["state"], 0) + 1
    return {"ok": True, "at": time.time(), "ms": int((time.time() - t0) * 1000),
            "items": items, "counts": counts,
            "fixable": sum(1 for it in items if it["fix"])}


# ---------------------------------------------------------------------------
# 修复
# ---------------------------------------------------------------------------
def _fix_builds_tmp():
    from .mod import provenance as PV
    n = 0
    for p in glob.glob(PV.state_path() + ".*.tmp") + glob.glob(PV.state_path() + ".tmp"):
        try:
            os.remove(p)
            n += 1
        except OSError:
            pass
    return "删掉 %d 个临时文件" % n


def _fix_instances():
    from .ui import instances as INS
    from .mod import provenance as PV
    d = os.path.join(PV.state_dir(), INS._DIR)
    now = time.time()
    n = 0
    try:
        names = os.listdir(d)
    except OSError:
        return "没有目录"
    for name in names:
        p = os.path.join(d, name)
        try:
            if name.endswith(".json.tmp"):
                os.remove(p)
                n += 1
            elif name.endswith(".json") and now - os.path.getmtime(p) > INS.STALE_AFTER:
                os.remove(p)
                n += 1
        except OSError:
            pass
    return "删掉 %d 个没人认领的心跳文件" % n


def _fix_cache():
    from .mod import provenance as PV
    n = kept = 0
    for p in sorted(glob.glob(os.path.join(PV.state_dir(), "parse_cache_*.bin"))):
        name = os.path.basename(p)
        if any("_" + t + "_" in name for t in _CACHE_KEEP):
            kept += 1
            continue
        try:
            os.remove(p)
            n += 1
        except OSError:
            pass
    return "删掉 %d 份用不上的缓存（留着 %d 份）" % (n, kept)


def _fix_stale(s):
    n = s.inject.recover_stale()
    if n:
        return "把 %d 个对象指回原来的虚表" % n
    return "又扫了一遍，没有残留"


def _fix_pid(s):
    s.attach()
    g = s.game
    if g.M.pid and g.M.alive:
        return "连上了 PID %d" % g.M.pid
    return "还是没连上：%s" % (g.M.refuse or "未知")


def _fix_workers(s):
    s.start()
    from . import cheat as CH
    if s.god_on:
        s.start_god()
    if s.amp_mult > 1.0:
        s.start_amp()
    del CH
    return "后台线程已重启"


def _fix_layout(s):
    # 结构对不上唯一能做的是断开重连一次：换局之后玩家对象会换地址，
    # 而僵着的旧地址读出来的东西正好就是「看起来不对」。
    s.attach()
    s.game.refresh()
    if s.game.in_match:
        return "重连了（PID %d），结构仍然对不上就说明游戏真的变了" % s.game.M.pid
    return "重连之后还是不在局内：%s" % (s.game.M.refuse or "未知")


_FIXERS = {
    "builds_tmp": lambda s: _fix_builds_tmp(),
    "instances": lambda s: _fix_instances(),
    "cache": lambda s: _fix_cache(),
    "stale": lambda s: _fix_stale(s),
    "pid": lambda s: _fix_pid(s),
    "workers": lambda s: _fix_workers(s),
    "layout": lambda s: _fix_layout(s),
}


def repair(keys=None):
    """把能修的都修一遍；keys 为空就修全部。

    修完再跑一次 run()，返回的 items 是**修之后**的样子 —— 界面不该让人
    自己猜「刚才那条红色的还在不在」。
    """
    t0 = time.time()
    # 不传 keys 就是「修这一屏上带按钮的那几项」。把 _FIXERS 全跑一遍会顺手
    # 去 attach 一个没在跑的游戏、重启三个本来就没在用的线程，然后在 toast
    # 里回一句「还是没连上」——那不是修复，那是噪音。
    want = list(keys) if keys else [it["key"] for it in run()["items"] if it["fix"]]
    CH, s = _session()
    done, skipped = [], []
    with s.lock:
        for key in want:
            fn = _FIXERS.get(key)
            if not fn:
                skipped.append({"key": key, "why": "这一项不是能自己修的"})
                continue
            try:
                msg = fn(s)
                done.append({"key": key, "what": msg})
            except Exception as exc:
                skipped.append({"key": key, "why": str(exc)})
    out = run()
    out["fixed"] = done
    out["skipped"] = skipped
    out["repair_ms"] = int((time.time() - t0) * 1000)
    return out
