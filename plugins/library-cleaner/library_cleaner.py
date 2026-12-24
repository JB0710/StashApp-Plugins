#!/usr/bin/env python3
"""
Library Cleaner (Stash plugin) - tidies Stash's library folders (Settings > Library).

What it removes (each kind can be switched off in Settings > Plugins > Library Cleaner):
  * artwork / NFO sidecars: *.nfo, and images named like -poster / -background / -fanart / -thumb / -banner /
    -Performer-...-image, poster.jpg, folder.jpg ... - Stash doesn't use them. With "Keep artwork next to videos"
    on, only orphans (no video with the same base name in the folder) go.
  * OS junk and partial files: Thumbs.db, desktop.ini, .DS_Store, ._*, *.part, *.partial, *.partial~, *.!qB,
    *.crdownload, *.tmp
  * empty folders (never a library root)
What it never touches: videos, gallery archives (zip/cbz/...), files Stash has as images or galleries, any image in a
library where Stash imports images unless it is named like artwork, anything under an excluded path (/downloads/,
_UNPACK_ ...), files / folders changed in the last 24 h (imports in progress), system folders (@eaDir, #recycle, .snapshot).

Removed files go to <library>/.stash-trash/<YYYYMMDD-HHMMSS>/<same path> with a manifest.json; trash runs older than
"Days to keep the trash" (default 14) are deleted for good at the start of each clean (or by "Empty old trash").
"Restore last cleanup" moves the newest run back. The plugin adds /.stash-trash/ to Stash's scan excludes.

Tasks: Preview (report only) / Clean up / Empty old trash / Restore last cleanup.
Report of every run: logs/library-cleaner-YYYYMMDD-HHMMSS.txt in the plugin folder (+ monthly log).
Python standard library only.
"""
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import sys
import time
import urllib.request

PLUGIN_ID = "library-cleaner"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.path.join(HERE, "logs")
TRASH = ".stash-trash"
TRASH_EXCLUDE = r"/\.stash-trash/"
STAMP_FMT = "%Y%m%d-%H%M%S"

VIDEO_EXT = {"mp4", "m4v", "mkv", "avi", "wmv", "mov", "webm", "flv", "f4v", "ts", "m2ts", "mts", "mpg", "mpeg",
             "vob", "3gp", "ogv", "divx", "xvid", "rm", "rmvb", "asf", "mpe", "qt", "swf", "mxf", "dvr-ms", "iso"}
GALLERY_EXT = {"zip", "cbz", "rar", "cbr", "7z"}
IMAGE_EXT = {"png", "jpg", "jpeg", "webp", "gif", "bmp", "tbn", "avif", "heic", "jxl"}
SIDECAR_SUFFIX = re.compile(r"[-_. ](poster|background|backdrop|fanart|thumb|banner|clearlogo|clearart|logo|landscape|"
                            r"cover|disc|keyart|folder|image)(\d*)$", re.I)
SIDECAR_NAMES = {"poster", "folder", "fanart", "background", "backdrop", "cover", "banner", "thumb", "landscape",
                 "logo", "clearlogo", "clearart", "disc", "keyart", "movie", "show", "season"}
JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store", "ehthumbs.db", "ehthumbs_vista.db", ".directory",
              "icon\r", ".localized"}
PARTIAL_RE = re.compile(r"\.(part|partial|partial~|!qb|crdownload|tmp|temp|filepart|aria2|unfinished)$", re.I)
SYSTEM_DIRS = {"@eadir", "#recycle", "#snapshot", ".snapshot", ".snapshots", "@recycle", "$recycle.bin",
               "system volume information", ".trash", ".trashes", ".recycle", "lost+found", TRASH}
MIN_AGE = 24 * 3600


# ------------------------------------------------------------------ logging
class Log:
    def __init__(self):
        self.lines = []
        self.stamp = dt.datetime.now().strftime(STAMP_FMT)

    def _w(self, level, msg, stash=True):
        lv = {"d": "debug", "i": "info", "w": "warning", "e": "error"}[level]
        if stash:
            sys.stderr.write(f"\x01{level}\x02{msg}\n")
            sys.stderr.flush()
        self.lines.append(msg)
        try:
            os.makedirs(LOGDIR, exist_ok=True)
            with open(os.path.join(LOGDIR, f"library-cleaner-{dt.date.today():%Y-%m}.log"), "a", encoding="utf-8") as f:
                f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {lv:<7} {msg}\n")
        except OSError:
            pass

    def info(self, m, stash=True): self._w("i", m, stash)
    def warn(self, m): self._w("w", m)
    def error(self, m): self._w("e", m)

    def detail(self, m):          # report file only (too many lines for the Stash log)
        self.lines.append(m)

    def progress(self, x):
        sys.stderr.write(f"\x01p\x02{min(max(x, 0), 1):.2f}\n")

    def report(self, mode):
        try:
            os.makedirs(LOGDIR, exist_ok=True)
            p = os.path.join(LOGDIR, f"library-cleaner-{self.stamp}-{mode}.txt")
            with open(p, "w", encoding="utf-8") as f:
                f.write("\n".join(self.lines) + "\n")
            reps = sorted(x for x in os.listdir(LOGDIR) if re.match(r"library-cleaner-\d{8}-\d{6}-.*\.txt$", x))
            for old in reps[:-30]:                      # keep the last 30 reports
                os.remove(os.path.join(LOGDIR, old))
            return p
        except OSError:
            return ""


# ------------------------------------------------------------------ Stash
class Stash:
    def __init__(self, conn):
        host = conn.get("Host", "localhost")
        if host in ("0.0.0.0", ""):
            host = "localhost"
        self.url = f"{conn.get('Scheme', 'http')}://{host}:{conn.get('Port', 9999)}/graphql"
        self.headers = {"Content-Type": "application/json"}
        cookie = conn.get("SessionCookie") or {}
        if cookie.get("Value"):
            self.headers["Cookie"] = f"session={cookie['Value']}"
        key = conn.get("ApiKey") or os.environ.get("STASH_API_KEY", "")
        if key:
            self.headers["ApiKey"] = key

    def gql(self, query, variables=None, timeout=900):
        req = urllib.request.Request(self.url, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     headers=self.headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.load(r)
        if body.get("errors"):
            raise RuntimeError("; ".join(e.get("message", "") for e in body["errors"]))
        return body["data"]

    def settings(self):
        return (self.gql("query { configuration { plugins } }")["configuration"]["plugins"] or {}).get(PLUGIN_ID) or {}

    def library(self):
        g = self.gql("query { configuration { general { stashes { path excludeVideo excludeImage } excludes "
                     "imageExcludes videoExtensions imageExtensions galleryExtensions } } }")["configuration"]["general"]
        return g

    def add_exclude(self, log):
        g = self.gql("query { configuration { general { excludes imageExcludes } } }")["configuration"]["general"]
        ex, iex = list(g.get("excludes") or []), list(g.get("imageExcludes") or [])
        if TRASH_EXCLUDE in ex and TRASH_EXCLUDE in iex:
            return
        if TRASH_EXCLUDE not in ex:
            ex.append(TRASH_EXCLUDE)
        if TRASH_EXCLUDE not in iex:
            iex.append(TRASH_EXCLUDE)
        self.gql("mutation($i: ConfigGeneralInput!) { configureGeneral(input: $i) { excludes } }",
                 {"i": {"excludes": ex, "imageExcludes": iex}})
        log.info(f"Added {TRASH_EXCLUDE} to Stash's scan excludes (the trash is never scanned)")

    def known_files(self):
        """Paths of every image file and gallery file/folder Stash knows (they are never touched)."""
        known, folders = set(), set()
        page = 1
        while True:
            d = self.gql("query($p:Int!){ findImages(filter:{per_page:5000, page:$p}){ count images{ visual_files{"
                         " ... on ImageFile { path } ... on VideoFile { path } } } } }", {"p": page})["findImages"]
            for im in d["images"]:
                for f in im.get("visual_files") or []:
                    if f.get("path"):
                        known.add(f["path"])
            if page * 5000 >= d["count"] or not d["images"]:
                break
            page += 1
        d = self.gql("query { findGalleries(filter:{per_page:-1}){ galleries{ files{ path } folder{ path } } } }")
        for g in d["findGalleries"]["galleries"]:
            for f in g.get("files") or []:
                known.add(f["path"])
            if g.get("folder"):
                folders.add(g["folder"]["path"].rstrip("/"))
        return known, folders


# ------------------------------------------------------------------ classification
def ext_of(name):
    return name.rsplit(".", 1)[1].lower() if "." in name.strip(".") else ""


def stem_of(name):
    return name.rsplit(".", 1)[0] if "." in name.strip(".") else name


def is_junk(name):
    n = name.lower()
    return n in JUNK_NAMES or name.startswith("._") or bool(PARTIAL_RE.search(n))


def is_sidecar(name, library_imports_images):
    """True for artwork / NFO files. In libraries where Stash imports images, only names that look like artwork."""
    e = ext_of(name)
    if e == "nfo":
        return True
    if e not in IMAGE_EXT:
        return False
    st = stem_of(name)
    looks = bool(SIDECAR_SUFFIX.search(st)) or st.lower() in SIDECAR_NAMES or bool(re.search(r"-Performer-.+-image\d*$", st, re.I))
    return looks or not library_imports_images


def has_video(stem, video_stems):
    """A sidecar belongs to a video when the video's base name starts it ("Scene-poster" -> "Scene")."""
    s = stem.lower()
    if s in SIDECAR_NAMES:                    # poster.jpg / folder.jpg = folder art: kept while the folder has a video
        return bool(video_stems)
    return any(s == v or s.startswith(v + "-") or s.startswith(v + ".") or s.startswith(v + "_") or s.startswith(v + " ")
               or s.startswith(v + "(") for v in video_stems)


class Cleaner:
    def __init__(self, stash, cfg, log, now=None):
        self.s, self.log = stash, log
        self.days = int(cfg.get("trashDays") or 14)
        self.keep_with_video = bool(cfg.get("keepSidecarsWithVideo"))
        self.do_sidecars = not cfg.get("skipSidecars")
        self.do_junk = not cfg.get("skipJunk")
        self.do_empty = not cfg.get("skipEmptyFolders")
        self.extra_skip = [x.strip() for x in (cfg.get("skipPaths") or "").split(",") if x.strip()]
        self.now = now or time.time()
        self.stamp = log.stamp

    # -------------------------------------------------- scan
    def plan(self, lib, known, gallery_folders):
        """Returns {root: {"files": [(path, kind, size)], "dirs": [path], "skipped": n, "unknown": {ext: n}}}."""
        video_ext = VIDEO_EXT | {e.lower() for e in lib.get("videoExtensions") or []}
        gallery_ext = GALLERY_EXT | {e.lower() for e in lib.get("galleryExtensions") or []}
        excludes = []
        for rx in (lib.get("excludes") or []):
            try:
                excludes.append(re.compile(rx))
            except re.error:
                pass
        roots = {}
        stashes = lib.get("stashes") or []
        for i, st in enumerate(stashes):
            root = st["path"].rstrip("/")
            imports_images = not st.get("excludeImage")
            res = roots[root] = {"files": [], "dirs": [], "young": 0, "unknown": {}, "error": ""}
            if not os.path.isdir(root):
                res["error"] = "not found / not mounted"
                continue
            if not os.access(root, os.W_OK):
                res["error"] = "Stash can't write here (permissions)"
            emptied = set()
            for dp, dns, fns in os.walk(root, topdown=True):
                dns[:] = [d for d in dns if d.lower() not in SYSTEM_DIRS
                          and not any(r.search(os.path.join(dp, d) + "/") for r in excludes)
                          and not any(x in os.path.join(dp, d) for x in self.extra_skip)]
                if any(x in dp for x in self.extra_skip):
                    continue
                if dp.rstrip("/") in gallery_folders:      # folder-based gallery: leave as is
                    continue
                video_stems = {stem_of(f).lower() for f in fns if ext_of(f) in video_ext and not is_junk(f)}
                for f in fns:
                    p = os.path.join(dp, f)
                    e = ext_of(f)
                    junk = self.do_junk and is_junk(f)          # checked first: "._Scene.mp4" is Mac junk, not a video
                    if not junk and (e in video_ext or e in gallery_ext) or p in known:
                        continue
                    if any(r.search(p) for r in excludes):
                        continue
                    kind = ""
                    if junk:
                        kind = "junk"
                    elif self.do_sidecars and is_sidecar(f, imports_images):
                        if not has_video(stem_of(f), video_stems):
                            kind = "orphan"
                        elif not self.keep_with_video:
                            kind = "artwork"
                    if not kind:
                        res["unknown"][e or "(no ext)"] = res["unknown"].get(e or "(no ext)", 0) + 1
                        continue
                    try:
                        stt = os.lstat(p)
                    except OSError:
                        continue
                    if self.now - stt.st_mtime < MIN_AGE:
                        res["young"] += 1
                        continue
                    res["files"].append((p, kind, stt.st_size))
            self.log.progress((i + 1) / max(len(stashes), 1) * 0.5)
            if self.do_empty:
                res["dirs"] = self.empty_dirs(root, {p for p, _, _ in res["files"]}, excludes)
        return roots

    def empty_dirs(self, root, leaving, excludes):
        """Folders that are (or will be, once `leaving` is moved) empty; deepest first. Never the root."""
        out, gone = [], set()
        for dp, dns, fns in os.walk(root, topdown=False):
            if dp.rstrip("/") == root or TRASH in dp.split(os.sep):
                continue
            parts = {x.lower() for x in dp.split(os.sep)}
            if parts & (SYSTEM_DIRS - {TRASH}) or any(r.search(dp + "/") for r in excludes) or any(x in dp for x in self.extra_skip):
                continue
            files = [f for f in fns if os.path.join(dp, f) not in leaving]
            subs = [d for d in dns if os.path.join(dp, d) not in gone]
            if files or subs:
                continue
            had_content = bool(fns) or bool(dns)
            try:
                young = self.now - os.stat(dp).st_mtime < MIN_AGE
            except OSError:
                continue
            if young and not had_content:      # a brand-new empty folder may be an import in progress
                continue
            gone.add(dp)
            out.append(dp)
        return out

    # -------------------------------------------------- actions
    def trash_dir(self, root):
        return os.path.join(root, TRASH, self.stamp)

    def move(self, root, src, manifest):
        dst = os.path.join(self.trash_dir(root), os.path.relpath(src, root))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            os.rename(src, dst)
        except OSError:
            shutil.move(src, dst)
        manifest.append({"from": src, "to": dst})

    def run(self, mode):
        log = self.log
        lib = self.s.library()
        roots = [s["path"].rstrip("/") for s in lib.get("stashes") or []]
        log.info(f"Library Cleaner {mode}: {len(roots)} library folder(s): {', '.join(roots)}")
        if mode == "purge":
            self.purge(roots)
            return
        if mode == "restore":
            self.restore(roots)
            return
        if mode == "clean":
            self.s.add_exclude(log)
            self.purge(roots)
        known, gfolders = self.s.known_files()
        log.info(f"Stash knows {len(known):,} image/gallery files and {len(gfolders):,} gallery folders - those are kept")
        plan = self.plan(lib, known, gfolders)
        tot = {"orphan": [0, 0], "artwork": [0, 0], "junk": [0, 0]}
        tdirs = 0
        for root, r in plan.items():
            if r["error"]:
                log.warn(f"{root}: {r['error']}")
            by = {}
            for p, k, sz in r["files"]:
                by.setdefault(k, [0, 0])
                by[k][0] += 1
                by[k][1] += sz
                tot[k][0] += 1
                tot[k][1] += sz
            tdirs += len(r["dirs"])
            summ = ", ".join(f"{LABEL[k]} {n:,} ({gb(s)})" for k, (n, s) in by.items()) or "no files"
            log.info(f"{root}: {summ}; empty folders {len(r['dirs']):,}"
                     + (f"; {r['young']} changed in the last 24 h (left for now)" if r["young"] else ""))
            if r["unknown"]:
                log.info("   other files left alone: " + ", ".join(f".{e} {n:,}" for e, n in
                                                                   sorted(r["unknown"].items(), key=lambda x: -x[1])[:12]))
        nfiles = sum(v[0] for v in tot.values())
        size = sum(v[1] for v in tot.values())
        log.info(f"TOTAL: {nfiles:,} files ({gb(size)}) + {tdirs:,} empty folders"
                 + ("" if mode == "clean" else " would be removed (Preview - nothing changed)"))
        log.detail("")
        for root, r in plan.items():
            for p, k, sz in sorted(r["files"]):
                log.detail(f"{LABEL[k]:<22} {p}")
            for d in r["dirs"]:
                log.detail(f"{'empty folder':<22} {d}")
        if mode != "clean":
            return
        moved = failed = rmd = 0
        done = 0
        for root, r in plan.items():
            if r["error"] == "not found / not mounted":
                continue
            manifest = []
            for p, k, sz in r["files"]:
                try:
                    self.move(root, p, manifest)
                    moved += 1
                except OSError as e:
                    failed += 1
                    if failed <= 20:
                        log.warn(f"could not move {p}: {e}")
                done += 1
                if done % 200 == 0:
                    log.progress(0.5 + 0.5 * done / max(nfiles, 1))
            for d in r["dirs"]:
                try:
                    os.rmdir(d)
                    rmd += 1
                    manifest.append({"dir": d})
                except OSError:
                    pass
            if manifest:
                os.makedirs(self.trash_dir(root), exist_ok=True)
                with open(os.path.join(self.trash_dir(root), "manifest.json"), "w", encoding="utf-8") as f:
                    json.dump({"stamp": self.stamp, "root": root, "items": manifest}, f, indent=0)
        log.info(f"Cleaned: {moved:,} files moved to {TRASH}/{self.stamp} ({gb(size)}), {rmd:,} empty folders removed"
                 + (f", {failed:,} failed" if failed else "") + f". Deleted for good after {self.days} days; "
                 "'Restore last cleanup' puts them back.")
        log.progress(1)

    def runs(self, root):
        t = os.path.join(root, TRASH)
        if not os.path.isdir(t):
            return []
        return sorted(d for d in os.listdir(t) if re.match(r"\d{8}-\d{6}$", d))

    def purge(self, roots):
        cutoff = dt.datetime.fromtimestamp(self.now) - dt.timedelta(days=self.days)
        n = 0
        for root in roots:
            for run in self.runs(root):
                if dt.datetime.strptime(run, STAMP_FMT) < cutoff:
                    shutil.rmtree(os.path.join(root, TRASH, run), ignore_errors=True)
                    n += 1
                    self.log.info(f"Emptied trash {root}/{TRASH}/{run} (older than {self.days} days)")
        if not n:
            self.log.info(f"Trash: nothing older than {self.days} days")

    def restore(self, roots):
        last = max((r for root in roots for r in self.runs(root)), default="")
        if not last:
            self.log.info("Nothing to restore - the trash is empty")
            return
        back = fail = 0
        for root in roots:
            mf = os.path.join(root, TRASH, last, "manifest.json")
            if not os.path.isfile(mf):
                continue
            items = json.load(open(mf, encoding="utf-8"))["items"]
            for it in sorted((i for i in items if "dir" in i), key=lambda i: len(i["dir"])):
                os.makedirs(it["dir"], exist_ok=True)
            for it in items:
                if "from" not in it:
                    continue
                if os.path.exists(it["from"]) or not os.path.exists(it["to"]):
                    fail += 1
                    continue
                os.makedirs(os.path.dirname(it["from"]), exist_ok=True)
                try:
                    os.rename(it["to"], it["from"])
                    back += 1
                except OSError:
                    fail += 1
            shutil.rmtree(os.path.join(root, TRASH, last), ignore_errors=True)
        self.log.info(f"Restored cleanup {last}: {back:,} files back in place" + (f", {fail} skipped (already there or missing)" if fail else ""))


LABEL = {"orphan": "orphaned artwork/NFO", "artwork": "artwork/NFO", "junk": "junk/partial"}


def gb(n):
    return f"{n / 1e9:.2f} GB" if n >= 1e8 else f"{n / 1e6:.1f} MB"


def main():
    data = json.loads(sys.stdin.read() or "{}")
    stash = Stash(data.get("server_connection") or {})
    mode = (data.get("args") or {}).get("mode", "preview")
    log = Log()
    lock = open(os.path.join(HERE, ".library-cleaner.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log.info("Library Cleaner is already running - skipped")
        print(json.dumps({"output": "busy"}))
        return
    try:
        Cleaner(stash, stash.settings(), log).run(mode)
    except Exception as e:  # noqa: BLE001
        log.error(f"Library Cleaner: {e}")
        print(json.dumps({"error": str(e)}))
        return
    finally:
        p = log.report(mode)
        if p:
            log.info(f"Report: {p}", stash=True)
    print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
