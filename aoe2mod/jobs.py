# -*- coding: utf-8 -*-
"""Progress for long jobs that a *request* starts, not the app's own startup.

Why this exists
---------------
`aoe2mod/progress.py` describes the ten-second startup (inflate -> parse ->
locate -> ready).  It cannot describe what happens when the player clicks a unit
in the field editor: opening the editor the first time builds the field index,
and that is **14.52 s measured 2026-11-02** (136,861 records, 93 MB walked) -- a
sentence saying 「读取「民兵」…」 for fourteen seconds, with no way to tell
"working" from "hung".  The player's words about the same problem at startup
were 「加载得也太慢了，而且没有加载进度条」.

What makes it honest
--------------------
* The number is **bytes already walked**, reported by the scanner itself, not a
  timer and not a guess.  Measured: stage 8 (Civs) is 10.04 of the 10.45 s a
  unit scan costs, and it advances from 4.2 % to 99.8 % of the file, so a bar
  driven by `pos / len(raw)` moves at the speed the work does.
* A job reports `running` explicitly.  A finished job keeps its last percent, so
  the page can tell "index ready, nothing to draw" from "still working" -- and
  it is why a *cached* open (0.003 s) shows no bar at all instead of flashing
  100 %.
* `snapshot()` never blocks and never raises: it is read by an HTTP thread while
  the scanning thread holds the GIL between bytecode instructions.  Same rule as
  `progress.py`, same reason.
* One slot per key.  Two scans of the same kind cannot overlap (they serialise
  on `parser._PARSE_LOCK`), so a key is a single job, not a queue.
"""

import threading
import time

_LOCK = threading.Lock()

# key -> state.  Keys are "unit" and "tech" today; the dict is generic so a new
# long job only needs a name.
_jobs = {}

# Bumped by every `begin()`, never rewound -- not even by `reset()`.  This is
# what lets a page tell "the job I am waiting for" from "the job that was in the
# slot a second ago": the bar is drawn BEFORE the request that starts the job,
# so the first poll can land on the PREVIOUS snapshot, which is finished and
# reads 100 %.  Measured 2026-11-13 on the mod-upgrade check: the bar sat at
# 100 % for the whole eleven minutes, because that stale answer also said
# `running: false` and the poller stopped.  A monotonic id makes the stale
# answer identifiable instead of merely plausible.
_SEQ = 0


def begin(key, label, total):
    """Start (or restart) the job `key`.  `total` is in the unit `update` gets."""
    global _SEQ
    with _LOCK:
        _SEQ += 1
        _jobs[key] = {
            "label": label,
            "total": max(1, int(total)),
            "done": 0,
            "started": time.time(),
            "finished": None,
            "error": None,
            "seq": _SEQ,
        }


def update(key, done):
    """Record absolute progress.  Cheap: one dict write under a short lock."""
    with _LOCK:
        job = _jobs.get(key)
        if job is None or job["finished"] is not None:
            return
        # Clamp: a scanner that overshoots its own estimate must not print 103 %.
        job["done"] = max(0, min(int(done), job["total"]))


def relabel(key, label):
    """Say what the job is doing *now*, in words, beside the percentage.

    A build walks four named phases (解析 -> 编译 -> 写盘 -> 装回).  A bar that
    reads 「生成中 63%」 for seventeen seconds answers "is it stuck" with a
    number and nothing else; the same bar reading 「生成中 · 写数据文件 63%」
    answers it with the name of the thing being done.  Never raises: a job that
    is already finished simply stops renaming itself.
    """
    with _LOCK:
        job = _jobs.get(key)
        if job is None:
            return
        job["label"] = str(label)


def finish(key):
    with _LOCK:
        job = _jobs.get(key)
        if job is None:
            return
        job["done"] = job["total"]
        job["finished"] = time.time()


def fail(key, message):
    """Keep the percent reached: a bar that hits an error still says where."""
    with _LOCK:
        job = _jobs.get(key)
        if job is None:
            return
        job["error"] = str(message)
        job["finished"] = time.time()


def snapshot(key):
    """`{key,label,percent,done,total,elapsed,running,error,seq}`.  Never raises.

    `seq` is the id `begin()` handed this run.  A caller that knows which run it
    is waiting for (it can pass the id it saw, or compare against the id it saw
    before it made its request) can drop an answer that belongs to the run
    before -- which is the case that used to freeze a bar at 100 %.
    """
    with _LOCK:
        job = _jobs.get(key)
        if job is None:
            return {"key": key, "label": "", "percent": 0, "done": 0,
                    "total": 0, "elapsed": 0.0, "running": False,
                    "error": None, "known": False, "seq": 0}
        label = job["label"]
        total = job["total"]
        done = job["done"]
        started = job["started"]
        finished = job["finished"]
        error = job["error"]
        seq = job.get("seq", 0)
    end = finished or time.time()
    return {
        "key": key,
        "label": label,
        "percent": int(round(100.0 * done / total)) if total else 0,
        "done": done,
        "total": total,
        "elapsed": round(end - started, 2) if started else 0.0,
        "running": started is not None and finished is None and not error,
        "error": error,
        "known": True,
        "seq": seq,
    }


def reset(key=None):
    """Forget one job, or all.  For tests and for a game-data re-read."""
    with _LOCK:
        if key is None:
            _jobs.clear()
        else:
            _jobs.pop(key, None)


# ---------------------------------------------------------------------------
# Weighted stages: one bar over work that has names but no byte counts
# ---------------------------------------------------------------------------
#
# A build is not a scan.  Its 17 s is three parses of a 93 MB stream, a compile,
# a 12 MB write and a folder copy; there is no "bytes walked" that covers all of
# them, so the number has to come from the caller declaring how heavy each phase
# is and marking where it is.  That is `steps` below.
#
# The declared weights are honest about the measurement in api.py: parse is
# ~85 % of a warm build (2 parses x 5.5 s of the 17.6 s measured 2026-11-28),
# the write ~4 %, the folder copy under a second.  A stage that is skipped (a
# cache hit, an intent that needs no reparse) simply never gets marked, and the
# bar shows the percent of the work that DID happen -- it does not jump to 100 %
# and sit there, and it does not pretend the skipped phase took time.
class Steps(object):
    """A job measured in named, weighted stages.

    ```
    bar = J.begin_steps("build", "生成中", [("解析", 40), ("编译", 25),
                                           ("写盘", 25), ("装回", 10)])
    bar.at("解析")           # stage started
    bar.at("编译", 0.5)      # stage half done
    bar.done()
    ```

    `at()` takes a *fraction of that stage*, never an absolute percentage: the
    caller knows "half of the compile is done", it does not know what the whole
    job costs.  An unknown name is ignored rather than raising -- progress is a
    courtesy, the answer is the product (the rule `upgrade._analyze_core` states
    for its own callback).
    """

    def __init__(self, key, label, steps):
        self.key = key
        # The label the job was begun with ("生成中").  Stage names are appended
        # to it, never substituted for it: 「编译 63%」 alone does not say whose
        # 63 %, and the same slot is reused by the rebuild path.
        self._head = str(label)
        self._stage = ""
        self._names = []
        self._weights = []
        self._starts = []
        walked = 0
        for name, weight in steps:
            self._names.append(str(name))
            self._weights.append(max(1, int(weight)))
            self._starts.append(walked)
            walked += max(1, int(weight))
        self.total = walked or 1
        begin(key, label, self.total)

    def _index(self, name):
        try:
            return self._names.index(name)
        except ValueError:
            return -1

    def at(self, name, frac=0.0):
        """Mark `name` as `frac` done (0 = just started)."""
        i = self._index(name)
        if i < 0:
            return self
        try:
            f = max(0.0, min(1.0, float(frac)))
        except (TypeError, ValueError):
            f = 0.0
        update(self.key, self._starts[i] + self._weights[i] * f)
        # Name the phase beside the number.  Measured 2026-11-28: a build spends
        # 12 s of its 14.8 s before the bar leaves the 70s -- sixty polls of
        # 「生成中 72%」 with nothing said about which phase is the slow one.  The
        # phase name is what turns that into 「生成中 · 编译 72%」.
        name = self._names[i]
        if name != self._stage:
            self._stage = name
            # A one-stage job (install) would read 「装回游戏 · 装回游戏」; the
            # stage name only earns its place when it says something new.
            relabel(self.key, self._head if name == self._head
                    else self._head + " · " + name)
        return self

    def label(self, text):
        """Rename the whole job line while staying at the same percent."""
        relabel(self.key, text)
        return self

    def done(self):
        finish(self.key)
        return self

    def failed(self, message):
        fail(self.key, message)
        return self


def begin_steps(key, label, steps):
    """`begin()` plus a reporter over weighted stages.  See `Steps`."""
    return Steps(key, label, steps)
