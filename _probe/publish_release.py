# -*- coding: utf-8 -*-
"""Publish one release, and prune the ones nobody needs any more.

Why this replaced the throwaway `_tmp/rel_*.py` scripts
--------------------------------------------------------
Those did one job: create the tag, upload three files, print the result.  They had
no opinion about whether the moment was a good one, so between 2026-11-17 and
2026-11-21 they were run fourteen times, and Releases grew to about nine gigabytes
of near-identical installers.  The player read that as noise (2026-11-21):

> 还有Releases的发布别再发布这么多了，这个有上限的吧，只发布稳定版更新会比较好吧

So this script is the one that decides, and the decision is a refusal, not a
warning.  `appversion.is_release_boundary` says whether the number in the tree is
one the player is meant to be handed (a multiple of 0.10); a number that is not is
still a perfectly good build to run, bundle and test -- it just does not get a tag.

It also prunes.  Each release is ~650 MB, and the 关于 page lists at most
`updates.RELEASE_COUNT` of them, so keeping more than `KEEP` old ones costs disk
and buys nothing: a player two versions behind gets the update zip, not a museum.
Before anything is deleted, the notes of every release about to go are appended to
`docs/CHANGELOG.md` -- the history is worth keeping, the megabytes are not.

Publishing is a person's decision, not the script's
----------------------------------------------------
The player said so twice on 2026-11-21: 「小打小闹的更新就先不发布，积累多点再说」 and
「或者让我来决定是否发布下一个小版本」.  So this program does not publish when it is
run -- it reports what a publish would do and stops.  `--yes` is the person saying
go.  Small work accumulates in `appversion.CHANGES` without touching `VERSION`; the
number and the three bundled files move only when that sentence is typed.

Usage
-----
    python -X utf8 _probe\\publish_release.py               # what would go out, then stop
    python -X utf8 _probe\\publish_release.py --status      # the same, plus what changed
    python -X utf8 _probe\\publish_release.py --yes         # publish for real, delete nothing
    python -X utf8 _probe\\publish_release.py --yes --prune     # publish, then delete old ones
    python -X utf8 _probe\\publish_release.py --prune-only  # free the disk only
    python -X utf8 _probe\\publish_release.py --archive-only  # notes to docs/CHANGELOG.md

`--version 1.20` asks about a number without editing `VERSION`.  Actually publishing
one requires `VERSION` to already say it: the installer, the two zips and the tag are
all named from that constant, so a mismatch would upload files nobody can match to a
release.

The token comes from the Windows credential store (`git:https://github.com`), never
from a file in the tree: this repository is public and a token in it would be a
token for everyone.
"""

import ctypes
import ctypes.wintypes as W
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from aoe2mod import appversion as A  # noqa: E402

TARGET = "198agk/AoE2DEModWorkshop"

#: How many OLD releases survive a prune.  Two, because the 关于 page is a
#: "what changed lately" list and the update zip only ever installs the newest;
#: three would be 2 GB of history nobody opens.
KEEP = 2

OUT = os.path.join(ROOT, "_out")
CHANGELOG = os.path.join(ROOT, "docs", "CHANGELOG.md")

#: Files a downloadable package must carry.  Kept as a name list here so the
#: upload gate and the packer agree without importing each other.
LEGAL_FILES = ("LICENSE", "NOTICE")


def token():
    class CREDENTIALW(ctypes.Structure):
        _fields_ = [("Flags", W.DWORD), ("Type", W.DWORD), ("TargetName", W.LPWSTR),
                    ("Comment", W.LPWSTR), ("LastWritten", W.FILETIME),
                    ("CredentialBlobSize", W.DWORD),
                    ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                    ("Persist", W.DWORD), ("AttributeCount", W.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", W.LPWSTR),
                    ("UserName", W.LPWSTR)]

    p = ctypes.POINTER(CREDENTIALW)()
    if not ctypes.windll.advapi32.CredReadW("git:https://github.com", 1, 0,
                                            ctypes.byref(p)):
        raise SystemExit("凭证库里没有 git:https://github.com 的 token，先跑一次 git push")
    c = p.contents
    raw = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
    return raw.decode("utf-16-le", "replace").rstrip("\x00")


def api(meth, path, body=None, ctype="application/json"):
    url = path if path.startswith("http") else "https://api.github.com" + path
    req = urllib.request.Request(url, data=body, method=meth)
    req.add_header("Authorization", "token " + token())
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "aoe2mod-release")
    if body is not None:
        req.add_header("Content-Type", ctype)
        req.add_header("Content-Length", str(len(body)))
    # Retried, because the one run that mattered to nobody was the one that died
    # here: 2026-11-21 uploaded all 652 MB of 1.10 successfully and then hit
    # WinError 10060 on the list call, which reported the whole publish as failed
    # and skipped the prune.  A dropped connection is not an answer.
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                raw = r.read()
                if path.startswith("https://uploads.") or not raw:
                    return r.status, raw
                return r.status, json.loads(raw)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")[:400]
        except (urllib.error.URLError, OSError) as e:
            last = e
            if attempt < 3:
                time.sleep(3 * (attempt + 1))
    raise SystemExit("连不上 GitHub，试了四次：%s" % (last,))


def update_name(ver):
    """The small archive, named with the version it carries.

    The player asked for numbers on the archives too (2026-12-05:
    「压缩包你也要写版本号」), so `AoE2ModWorkshop-update-1.0.1.zip`.
    autoupdate matches this shape and the old unnumbered one, which is what
    1.0.0 shipped and what its copy of that module still looks for.
    """
    return "AoE2ModWorkshop-update-%s.zip" % ver


def full_name(ver):
    """The 350 MB portable archive, numbered for the same reason: two downloads
    never collide in a player's Downloads folder, and the number on the file
    matches the number on the release."""
    return "AoE2DEModWorkshop-%s.zip" % ver


def artifacts(ver):
    """The three files a release ships, in upload order, smallest first.

    Smallest first because the update zip is the one autoupdate looks for: if a
    run dies halfway, a release carrying only the update zip is still usable by
    everyone already on this tool, where one carrying only the 286 MB installer
    helps nobody but a first-time player.
    """
    return (
        (os.path.join(OUT, update_name(ver)), "application/zip"),
        (os.path.join(OUT, "AoE2DEModWorkshop-%s-setup.exe" % ver),
         "application/octet-stream"),
        (os.path.join(OUT, full_name(ver)), "application/zip"),
    )


def legal_absent(zip_path):
    # Names from LEGAL_FILES that are not inside this zip, top folder ignored.
    #
    # Checked here as well as in the packer because a release is the copy nobody
    # can edit afterwards: pack_release_zip.py could be old, skipped, or handed a
    # folder that never went through make_bundle.py, and the upload would then
    # publish a package missing its notices with no way to patch it in place.
    import zipfile
    try:
        with zipfile.ZipFile(zip_path) as z:
            names = set(z.namelist())
    except (OSError, zipfile.BadZipFile) as e:
        return list(LEGAL_FILES), 'cannot open %s: %s' % (os.path.basename(zip_path), e)
    absent = [n for n in LEGAL_FILES
              if not any(x == n or x.endswith('/' + n) for x in names)]
    return absent, None


def archive_notes(rows):
    """Append the notes of releases about to be deleted, then say where they went.

    Not a nicety: the deletion is what makes room, and the notes are the only part
    of a release that is small.  Losing them would mean a player who asks "what
    changed in 1.00" gets silence.
    """
    if not rows:
        return None
    os.makedirs(os.path.dirname(CHANGELOG), exist_ok=True)
    had = os.path.isfile(CHANGELOG)
    with io.open(CHANGELOG, "a", encoding="utf-8", newline="") as f:
        if not had:
            f.write("# 发行记录\n\n旧版本从 Releases 上剪掉了，记录留在这里。"
                    "新装请下 Releases 里最新的那个。\n")
        for row in rows:
            f.write("\n## %s：%s\n\n" % (row.get("tag_name"), row.get("name")))
            body = (row.get("body") or "").strip()
            f.write((body or "（这条发行没写说明）") + "\n")
    return CHANGELOG


def write_gist(ver):
    """Point the 检查更新 gist at `ver` and copy the same notes onto it.

    A second home for the same number, and the one the player actually reads:
    `updates.SOURCES` asks the gist first, because the repository was emptied
    once (2026-11-17) and every `raw.githubusercontent.com` spelling went 404.
    A release that skipped this step would be downloadable and invisible -- the
    tag would exist while every installed copy kept answering 「已经是最新的」.
    """
    from aoe2mod import appversion as A
    from aoe2mod import updates as U
    body = {"files": {U.GIST_FILE: {"content": json.dumps({
        "version": ver,
        "url": U.PROJECT_URL,
        "changes": list(A.CHANGES),
    }, ensure_ascii=False, indent=2)}}}
    st, got = api("PATCH", "/gists/" + U.GIST, json.dumps(body).encode("utf-8"))
    print("gist 写版本", st)
    if st != 200:
        print(str(got)[:300])
        return False
    st, got = api("GET", "/gists/" + U.GIST)
    txt = ""
    if isinstance(got, dict):
        txt = (got.get("files") or {}).get(U.GIST_FILE, {}).get("content") or ""
    # Read back and parse it the way the tool will: a gist nobody can parse is
    # the same as one that was never written.
    said = U.parse_version(txt)
    ok = said == ver and len(U.parse_changes(txt)) == len(A.CHANGES)
    print("gist 读回", said, "说明 %d 条" % len(U.parse_changes(txt)), "ok" if ok else "不符")
    return ok


def prune(keep=KEEP, dry=False, protect=None):
    """Delete every release older than the newest `keep`, after archiving notes."""
    st, rows = api("GET", "/repos/%s/releases?per_page=100" % TARGET)
    if st != 200 or not isinstance(rows, list):
        print("列出发行失败", st, rows)
        return False
    # Newest first, and the release this run just published is never a candidate:
    # a prune that could delete what it just uploaded would be a very quiet way to
    # waste ten minutes of uploading.
    live = [r for r in rows if not r.get("draft")]
    live.sort(key=lambda r: r.get("published_at") or "", reverse=True)
    if protect:
        live = [r for r in live if r.get("tag_name") != protect]
    doomed = live[keep:]
    if not doomed:
        print("没有要剪的发行（共 %d 条，保留 %d 条旧的 + 最新）" % (len(live), keep))
        return True
    total = sum(a.get("size", 0) for r in doomed for a in r.get("assets", []))
    print("要剪掉 %d 条，共 %.1f MB：" % (len(doomed), total / 1048576.0))
    for r in doomed:
        print("   ", r.get("tag_name"), r.get("name"))
    if dry:
        return True
    got = archive_notes(list(reversed(doomed)))
    if got:
        print("说明已存进", os.path.relpath(got, ROOT))
    ok = True
    for r in doomed:
        s, b = api("DELETE", "/repos/%s/releases/%d" % (TARGET, r["id"]))
        print("  剪掉", r.get("tag_name"), s)
        ok = ok and s in (204, 200)
    return ok


def _value(argv, flag):
    """``--version 1.20`` -> ``"1.20"``.  A look-ahead, not a way to skip the gate.

    Kept because the useful question the day before a release is "is the NEXT one
    allowed", and answering it by editing VERSION back and forth is how a tree ends
    up shipping a number nobody chose.
    """
    if flag in argv:
        i = argv.index(flag)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main(argv):
    # 跑一遍不等于发布。2026-11-29 玩家把规则说明白了：号码和内容由他定，我这边只
    # 负责把东西做出来。「这个脚本被执行了」不是「他同意发了」，所以默认只报告，
    # --yes 才是他点头的那一句。
    agreed = "--yes" in argv
    dry = "--dry-run" in argv or not agreed
    # 默认不删。每次发行 650 MB，剪旧档是省盘的收益，删掉的是别人手上一份装得回去的
    # 历史；2026-11-29 我把它当附带效果跑过一遍，删了不该删的。省盘这种不可逆动作
    # 必须是打字点名，不能是「顺手」。
    do_prune = "--prune" in argv
    ver = _value(argv, "--version") or A.VERSION
    tag = "v" + ver

    if "--archive-only" in argv:
        # Write the release notes of everything older into docs/CHANGELOG.md and
        # stop.  Separate from a prune on purpose: history can be saved weeks
        # before anyone decides to delete the megabytes.
        st, rows = api("GET", "/repos/%s/releases?per_page=100" % TARGET)
        if st != 200 or not isinstance(rows, list):
            print("列出发行失败", st, rows)
            return 1
        rows.sort(key=lambda r: r.get("published_at") or "", reverse=True)
        got = archive_notes(list(reversed([r for r in rows if not r.get("draft")])))
        print("写进", os.path.relpath(got, ROOT) if got else "（没有发行可记）")
        return 0

    # The gate.  Everything below this line costs 650 MB and a permanent tag, so
    # the answer is checked once, here, and a no stops the program instead of
    # printing a warning nobody reads at 2am.
    #
    # --force is the player overriding their own rule, in writing.  On 2026-11-23
    # they said 「发布1.61」 about a number that is not a boundary: the rule exists so
    # a string of small builds does not become fourteen installers, and a person
    # naming one number by hand is exactly the case the rule was never about.  The
    # flag has to be typed, so nothing becomes routine by accident.
    forced = "--force" in argv
    if not A.is_release_boundary(ver) and not forced:
        print("%s 不是发行边界（版本号必须落在 0.10 的整数倍上，例如 %s）。"
              % (ver, A.next_release(ver)))
        print("这次的改动先留在 CHANGES 里，攒到 %s 再发。" % (A.next_release(ver),))
        sys.exit(2)
    if A.is_release_boundary(ver):
        print("版本 %s 是发行边界，下一个是 %s" % (ver, A.next_release(ver)))
    else:
        print("版本 %s 不是发行边界，是点名要发的这一版（--force）" % ver)

    if "--prune-only" in argv:
        # Free the megabytes without touching the code.  Lets the nine gigabytes
        # of five-day-old builds go the same afternoon the rule changes, instead
        # of waiting for the next release that happens to be packaged.
        # 这一条不受 --yes 管：写着 --prune-only 就是在点名要删。
        if "--dry-run" in argv:
            return 0 if prune(dry=True) else 1
        return 0 if prune() else 1

    files = artifacts(ver)
    missing = [p for p, _ in files if not os.path.isfile(p)]
    for path, _ in files:
        if os.path.isfile(path):
            print("   %-52s %10.1f MB" % (os.path.basename(path),
                                          os.path.getsize(path) / 1048576.0))
    if dry:
        for path in missing:
            print("   还没打包", os.path.relpath(path, ROOT))
        # The prune preview runs even when the package is not built yet: the
        # question "how many megabytes are these fourteen builds holding" is
        # worth answering before the next 650 MB upload, not after.
        print("--dry-run：只看不动")
        if not agreed:
            print("没加 --yes：只是把要发的东西和要删的东西列出来，一个字节都没动。")
        if do_prune:
            prune(dry=True, protect=tag)
        return 0
    if missing:
        print("缺文件，先跑打包：")
        for path in missing:
            print("   ", os.path.relpath(path, ROOT))
        sys.exit(3)

    # The licence gate sits after the "everything packaged?" check and before the
    # first upload.  A release cannot be fixed in place: the asset is what
    # strangers download, and deleting and re-uploading 650 MB to add two text
    # files is not a thing that happens at 2am -- so refuse here, while the only
    # cost is re-running the packer.
    bad = []
    for path, _ctype in files:
        if not path.endswith(".zip"):
            continue
        absent, why = legal_absent(path)
        if why:
            print("cannot read %s: %s" % (os.path.basename(path), why))
            bad.append(os.path.basename(path))
            continue
        print("legal   %-34s %s" % (os.path.basename(path),
                                   "ok" if not absent else "MISSING " + " + ".join(absent)))
        if absent:
            bad.append(os.path.basename(path))
    if bad:
        print("REFUSING: %s 里没有 LICENSE / NOTICE。" % "、".join(bad))
        print("         NOTICE 第 48 行自己写着这两个文件必须随包，发出去就是自打嘴巴。")
        print("         先跑 make_bundle.py 与 pack_release_zip.py，再来发。")
        return 1

    name = "模组工坊 " + ver
    body = "".join("- " + line + "\n" for line in A.CHANGES)
    st, rel = api("GET", "/repos/%s/releases/tags/%s" % (TARGET, tag))
    if st == 404:
        # make_latest is explicit on purpose.  Left to its own devices GitHub
        # picks the newest *created_at*, and this repository's releases were all
        # backfilled to the same second (2026-11-29T14:20:14Z), so a 1.0.4 upload
        # left /releases/latest answering v1.0.1 -- which is what the README badge
        # and the 「最新版」 button on the Releases page both read.  Measured
        # 2026-12-10: badge said v1.0.1 while 1.0.4 was the newest asset.
        st, rel = api("POST", "/repos/%s/releases" % TARGET, json.dumps({
            "tag_name": tag, "target_commitish": "main",
            "name": name, "body": body, "draft": False, "prerelease": False,
            "make_latest": "true",
        }).encode("utf-8"))
    print("发行", st)
    if not isinstance(rel, dict) or "id" not in rel:
        print(rel)
        return 1
    rid = rel["id"]
    if st == 200:
        s, _ = api("PATCH", "/repos/%s/releases/%d" % (TARGET, rid), json.dumps({
            "name": name, "body": body, "draft": False, "make_latest": "true",
        }).encode("utf-8"))
        print("改标题说明", s)
    for a in rel.get("assets", []):
        s, _ = api("DELETE", "/repos/%s/releases/assets/%d" % (TARGET, a["id"]))
        print("  删旧 asset", a["name"], s)
    for path, ctype in files:
        base = os.path.basename(path)
        data = io.open(path, "rb").read()
        print("上传", base, "%.1f MB" % (len(data) / 1048576.0), flush=True)
        url = ("https://uploads.github.com/repos/%s/releases/%d/assets?name=%s"
               % (TARGET, rid, urllib.parse.quote(base)))
        s, b = api("POST", url, data, ctype)
        print("  ->", s, str(b)[:180], flush=True)
        if s not in (200, 201):
            return 1
    st, rel = api("GET", "/repos/%s/releases/tags/%s" % (TARGET, tag))
    for a in rel.get("assets", []):
        print("  在包里", a["name"], a.get("size"), a.get("digest"))
    st, latest = api("GET", "/repos/%s/releases/latest" % TARGET)
    got = latest.get("tag_name") if isinstance(latest, dict) else latest
    print("latest 指向", st, got)
    if got != tag:
        # Self-heal rather than warn: the badge and the green 「最新版」 button
        # read /releases/latest, so a wrong answer here is the first thing a
        # visitor sees.  make_latest is cheap to re-assert.
        s, _ = api("PATCH", "/repos/%s/releases/%d" % (TARGET, rid), json.dumps({
            "make_latest": "true",
        }).encode("utf-8"))
        st2, latest2 = api("GET", "/repos/%s/releases/latest" % TARGET)
        got2 = latest2.get("tag_name") if isinstance(latest2, dict) else latest2
        print("  latest 指向错了，改标", s, "->", got2)
        if got2 != tag:
            print("latest 不是 %s，README 徽章与 Releases 页会显示错的那个" % tag)
            return 1
    # Before the prune, never after: the prune deletes, and a deleted release plus
    # a stale gist is a player who cannot find the build at all.
    if not write_gist(ver):
        print("发行已经上传，但版本号没写进 gist，检查更新看不到这一版")
        return 1
    if do_prune:
        prune(protect=tag)
    print("PUBLISHED %s" % ver)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
