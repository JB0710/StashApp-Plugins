#!/usr/bin/env python3
"""
VR Check (Stash plugin) - verifies that scenes tagged "Virtual Reality" really are VR videos and removes
the tag from the ones that aren't.

How a scene's (first) file is judged:
  VR      - the file says so: spherical / stereo-3D metadata (ffprobe), or VR frame shape:
            2:1 (e.g. 3840x1920, 5760x2880, 8192x4096), 1:1 (e.g. 4096x4096 top-bottom / fisheye) at
            1920 px wide or more, or very wide side-by-side (3.4:1 and wider)        -> tag kept
  NOT VR  - a normal flat frame (4:3 ... 1.9:1, or portrait) with no VR hint at all: no VR words in the
            file name (_180, _LR, _SBS, _TB, 3dh, MKX200, fisheye, oculus ...), not in a VR folder,
            no spherical metadata                                                       -> tag removed
  REVIEW  - mixed signals, e.g. a 16:9 file named _180_LR (old half-SBS VR) or a file in the VR folder
            with a flat frame, or no file size info                                     -> tag kept,
            "Review VR" tag added so you can look at it
Nothing else on the scene changes. Every decision goes to a CSV in the plugin's logs folder.

Task "Report untagged VR scenes" lists scenes WITHOUT the tag whose file is clearly VR (setting "Tag
untagged VR scenes" adds the tag to them).
Python standard library only (+ ffprobe from the Stash container). Log: Stash log + logs/vr-check-YYYY-MM.log
"""
import csv
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

PLUGIN_ID = "vr-check"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.path.join(HERE, "logs")
VR_WORDS = re.compile(
    r"(?:^|[\s_.\-\[\(])(?:vr|180|190|200|220|360|180x180|360x180|sbs|lr|rl|tb|bt|ou|3d|3dh|3dv|mkx200|mkx220|vrca220|rf52|"
    r"fisheye\d*|fb360|eac360|equirect\w*|oculus\w*|quest\d?|gear(?:vr)?|psvr|vive|pimax|stereo|"
    r"\d{3,4}p?_(?:lr|tb|sbs))(?=$|[\s_.\-\]\)])", re.I)


# ----------------------------------------------------------------------------------------------- logging
def _log(level, msg):
    lv = {"d": "debug", "i": "info", "w": "warning", "e": "error"}[level]
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    try:
        os.makedirs(LOGDIR, exist_ok=True)
        with open(os.path.join(LOGDIR, f"vr-check-{dt.date.today():%Y-%m}.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {lv:<7} {msg}\n")
    except OSError:
        pass


def info(m): _log("i", m)
def warn(m): _log("w", m)
def error(m): _log("e", m)
def progress(p): sys.stderr.write(f"\x01p\x02{p}\n")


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

    def gql(self, query, variables=None, timeout=600):
        req = urllib.request.Request(self.url, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     headers=self.headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.load(r)
        if body.get("errors"):
            raise RuntimeError("; ".join(e.get("message", "") for e in body["errors"]))
        return body["data"]

    def settings(self):
        try:
            return (self.gql("query { configuration { plugins } }")["configuration"]["plugins"] or {}).get(PLUGIN_ID) or {}
        except Exception as e:  # noqa: BLE001
            warn(f"could not read plugin settings: {e}")
            return {}


# ----------------------------------------------------------------------------------------------- judging
def geometry(w, h):
    """'vr' | 'flat' | 'odd' | None"""
    if not w or not h:
        return None
    r = w / h
    if abs(r - 2.0) <= 0.06 and w >= 2560:
        return "vr"                 # equirectangular / side-by-side 180
    if abs(r - 1.0) <= 0.03 and w >= 1920:
        return "vr"                 # top-bottom / fisheye
    if r >= 3.4:
        return "vr"                 # full side-by-side
    if 1.25 <= r <= 1.9 or r < 0.9:
        return "flat"               # 4:3 .. 16:9 .. 1.85, or portrait
    return "odd"


FFPROBE = shutil.which("ffprobe") or ("/usr/bin/ffprobe" if os.path.exists("/usr/bin/ffprobe") else None)


def spherical(path):
    """True if the file carries spherical / stereo-3D side data; None if unknown"""
    if not FFPROBE or not path or not os.path.exists(path):
        return None
    try:
        out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_streams", "-print_format", "json", path],
                             capture_output=True, text=True, timeout=60).stdout
        st = (json.loads(out or "{}").get("streams") or [{}])[0]
        types = " ".join(str(sd.get("side_data_type", "")) for sd in st.get("side_data_list") or [])
        return bool(re.search(r"spherical|stereo ?3d", types, re.I))
    except Exception:  # noqa: BLE001
        return None


class Run:
    def __init__(self, stash, cfg):
        self.s, self.cfg = stash, cfg
        self.dry = bool(cfg.get("dryRun"))
        self.use_ffprobe = not cfg.get("noFfprobe")
        names = [x.strip() for x in str(cfg.get("vrTags") or "Virtual Reality").split(",") if x.strip()]
        self.vr_tags = {}
        for n in names:
            tid = self.tag_id(n, create=False)
            if tid:
                self.vr_tags[tid] = n
            else:
                warn(f"tag '{n}' not found in Stash - skipped")
        self.review_name = (cfg.get("reviewTag") or "Review VR").strip()
        self.vr_paths = [p.strip().rstrip("/") + "/" for p in str(cfg.get("vrPaths") or "/data/media/vr,/data2/media/whisparr/vr").split(",") if p.strip()]
        self.rows = []
        self.stats = {"checked": 0, "vr": 0, "not_vr": 0, "review": 0, "removed": 0, "errors": 0}

    def tag_id(self, name, create=True):
        t = self.s.gql("""query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS},
                           OR: {aliases: {value: $n, modifier: EQUALS}}}, filter: {per_page: 1}) { tags { id } } }""",
                       {"n": name})["findTags"]["tags"]
        if t:
            return t[0]["id"]
        if not create or self.dry:
            return None
        return self.s.gql('mutation($n: String!) { tagCreate(input: {name: $n}) { id } }', {"n": name})["tagCreate"]["id"]

    def scenes(self, scene_filter):
        out, page = [], 1
        while True:
            d = self.s.gql("""query($f: SceneFilterType, $p: Int!) { findScenes(scene_filter: $f,
                    filter: {page: $p, per_page: 250, sort: "created_at", direction: DESC}) {
                    count scenes { id title studio { name } tags { id } files { path basename width height } } } }""",
                           {"f": scene_filter, "p": page})["findScenes"]
            out += d["scenes"]
            if len(d["scenes"]) < 250:
                return out
            page += 1

    def judge(self, sc):
        """(verdict, reason)"""
        f = (sc.get("files") or [{}])[0]
        w, h, path = f.get("width") or 0, f.get("height") or 0, f.get("path") or ""
        geo = geometry(w, h)
        words = sorted({m.group(0).strip(" _.-[]()").lower() for m in VR_WORDS.finditer(f.get("basename") or "")})
        in_folder = any(path.startswith(p) for p in self.vr_paths)
        size = f"{w}x{h}" if w else "no size"
        if geo == "vr":
            return "vr", f"VR frame {size}"
        hints = (["name: " + ",".join(words)] if words else []) + (["VR folder"] if in_folder else [])
        if geo == "flat" and not hints:
            sph = spherical(path) if self.use_ffprobe else None
            if sph:
                return "vr", f"{size} with spherical/3D metadata"
            return "not_vr", f"flat frame {size}, no VR hints" + ("" if sph is False else " (metadata not read)")
        if geo is None:
            return "review", "no width/height in Stash (scan / generate the file)" + (" - " + "; ".join(hints) if hints else "")
        sph = spherical(path) if self.use_ffprobe else None
        if sph:
            return "vr", f"{size} with spherical/3D metadata"
        return "review", f"{'flat' if geo == 'flat' else 'unusual'} frame {size}" + (" but " + "; ".join(hints) if hints else "")

    def check(self):
        if not self.vr_tags:
            raise RuntimeError("none of the VR tags exist in Stash (setting 'VR tags')")
        review_id = self.tag_id(self.review_name)
        scenes = self.scenes({"tags": {"value": list(self.vr_tags), "modifier": "INCLUDES", "depth": 0}})
        info(f"VR Check{' (DRY RUN)' if self.dry else ''}: {len(scenes):,} scenes tagged "
             f"{', '.join(repr(n) for n in self.vr_tags.values())}{'' if FFPROBE or not self.use_ffprobe else ' - ffprobe not found, metadata not read'}")
        for i, sc in enumerate(scenes):
            if i % 50 == 0:
                progress(i / max(len(scenes), 1))
            self.stats["checked"] += 1
            try:
                verdict, why = self.judge(sc)
                self.stats[verdict] += 1
                cur = [t["id"] for t in sc.get("tags") or []]
                new = list(cur)
                if verdict == "not_vr":
                    new = [t for t in cur if t not in self.vr_tags]
                    self.stats["removed"] += 1
                    info(f"  NOT VR  scene {sc['id']} {sc.get('title') or ''}: {why} -> VR tag {'would be ' if self.dry else ''}removed")
                elif verdict == "review":
                    if review_id and review_id not in cur:
                        new = cur + [review_id]
                    info(f"  REVIEW  scene {sc['id']} {sc.get('title') or ''}: {why}")
                elif review_id and review_id in cur:
                    new = [t for t in cur if t != review_id]          # was review, now clearly VR
                self.row(sc, verdict, why)
                if new != cur and not self.dry:
                    self.s.gql("mutation($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }",
                               {"i": {"id": sc["id"], "tag_ids": new}})
            except Exception as e:  # noqa: BLE001
                self.stats["errors"] += 1
                warn(f"  scene {sc['id']}: {e}")
        st = self.stats
        info(f"Done: {st['checked']:,} checked - {st['vr']:,} VR (kept), {st['not_vr']:,} not VR "
             f"({'would be ' if self.dry else ''}tag removed), {st['review']:,} to review "
             f"(tag '{self.review_name}'), {st['errors']} errors")
        self.write_csv("check")

    def untagged(self):
        tag_untagged = bool(self.cfg.get("tagUntagged"))
        first = next(iter(self.vr_tags), None)
        f = {"tags": {"value": list(self.vr_tags), "modifier": "EXCLUDES", "depth": 0}} if self.vr_tags else {}
        scenes = self.scenes(f)
        info(f"VR Check: looking for VR files among {len(scenes):,} scenes without the VR tag")
        found = 0
        for sc in scenes:
            fl = (sc.get("files") or [{}])[0]
            if geometry(fl.get("width"), fl.get("height")) != "vr":
                continue
            found += 1
            why = f"VR frame {fl.get('width')}x{fl.get('height')}"
            self.row(sc, "untagged_vr", why)
            info(f"  VR without tag: scene {sc['id']} {sc.get('title') or ''} ({why})")
            if tag_untagged and first and not self.dry:
                self.s.gql("mutation($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }",
                           {"i": {"id": sc["id"], "tag_ids": [t["id"] for t in sc.get("tags") or []] + [first]}})
        info(f"Done: {found:,} VR scenes without the tag" + (f" - tag {'would be ' if self.dry else ''}added" if tag_untagged and found else ""))
        self.write_csv("untagged")

    def row(self, sc, verdict, why):
        f = (sc.get("files") or [{}])[0]
        self.rows.append([sc["id"], verdict, why, sc.get("title") or "", (sc.get("studio") or {}).get("name") or "",
                          f.get("width") or "", f.get("height") or "", f.get("path") or ""])

    def write_csv(self, kind):
        os.makedirs(LOGDIR, exist_ok=True)
        path = os.path.join(LOGDIR, f"vr-check-{kind}-{dt.datetime.now():%Y-%m-%d_%H%M}.csv")
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["scene_id", "verdict", "reason", "title", "studio", "width", "height", "path"])
            w.writerows(self.rows)
        info(f"List: {path}")


def main():
    data = json.loads(sys.stdin.read() or "{}")
    stash = Stash(data.get("server_connection") or {})
    mode = (data.get("args") or {}).get("mode", "check")
    lock = open(os.path.join(HERE, ".vr-check.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        info("VR Check is already running - skipped")
        print(json.dumps({"output": "busy"}))
        return
    try:
        r = Run(stash, stash.settings())
        (r.untagged if mode == "untagged" else r.check)()
    except Exception as e:  # noqa: BLE001
        error(f"VR Check: {e}")
        print(json.dumps({"error": str(e)}))
        return
    print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
