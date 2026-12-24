#!/usr/bin/env python3
"""Tag Images - Stash plugin (plugins/tag-images)

Gives Stash tags a picture taken from your own library - nothing is downloaded from websites, so
placeholder banners ("Hot Content") can't come back.

Per tag, candidates in this order:
  1. scene markers for the tag (primary tag first): the marker's animated preview (WebP) - or its
     still screenshot when "Static images only" is on or no animated preview was generated
  2. scenes with the tag: the scene cover (screenshot), best first (rating, then play count, O count)
  Sub-tags are used when the tag itself has no scenes. A scene is reused for another tag only when
  there is no other choice, so related tags don't all get the same picture.

Tasks:      Add images to tags without one / Replace placeholder images (shared by many tags) /
            Replace all tag images / Report
Operation:  next_image {tag_id} - the "New image from library" button on a tag page: next candidate.
State:      tag-images.db (sqlite) in the plugin folder - which candidate each tag shows.
Logs:       Stash log + logs/tag-images-YYYY-MM.log. Stdlib only.
"""
import base64
import hashlib
import json
import os
import sqlite3
import sys
import urllib.request
from collections import Counter
from datetime import datetime

PLUGIN_ID = "tag-images"
HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "tag-images.db")
LOGDIR = os.path.join(HERE, "logs")
DEFAULT_SKIP = "Whisparr Exclude, Babepedia Scrape, Babepedia Not Found, Babepedia skip, Monitor, Delete, Block"


# ----------------------------------------------------------------------- logging
def _log(level, msg):
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    if level in "iwe":
        try:
            os.makedirs(LOGDIR, exist_ok=True)
            with open(os.path.join(LOGDIR, f"{PLUGIN_ID}-{datetime.now():%Y-%m}.log"), "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {dict(i='INFO', w='WARN', e='ERROR')[level]:5} {msg}\n")
        except OSError:
            pass


def debug(m): _log("d", m)
def info(m): _log("i", m)
def warn(m): _log("w", m)
def error(m): _log("e", m)
def progress(p): sys.stderr.write(f"\x01p\x02{p:.3f}\n"); sys.stderr.flush()


# ----------------------------------------------------------------------- Stash
class Stash:
    def __init__(self, conn):
        host = conn.get("Host", "localhost")
        if host in ("0.0.0.0", ""):
            host = "localhost"
        self.base = f"{conn.get('Scheme', 'http')}://{host}:{conn.get('Port', 9999)}"
        self.headers = {}
        cookie = conn.get("SessionCookie") or {}
        if cookie.get("Value"):
            self.headers["Cookie"] = f"session={cookie['Value']}"
        key = conn.get("ApiKey") or os.environ.get("STASH_API_KEY", "")
        if key:
            self.headers["ApiKey"] = key

    def gql(self, query, variables=None):
        req = urllib.request.Request(self.base + "/graphql", data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     headers={"Content-Type": "application/json", **self.headers})
        with urllib.request.urlopen(req, timeout=180) as r:
            body = json.load(r)
        if body.get("errors"):
            raise RuntimeError("; ".join(e.get("message", "") for e in body["errors"]))
        return body["data"]

    def fetch(self, url):
        """Bytes + content type of a Stash URL (screenshots, previews, tag images)."""
        if url.startswith("/"):
            url = self.base + url
        req = urllib.request.Request(url, headers=self.headers)
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read(), (r.headers.get("Content-Type") or "").split(";")[0].strip()

    def settings(self):
        try:
            return (self.gql("query { configuration { plugins } }")["configuration"]["plugins"] or {}).get(PLUGIN_ID) or {}
        except Exception as e:  # noqa: BLE001
            warn(f"could not read plugin settings: {e}")
            return {}


# ----------------------------------------------------------------------- state
def db():
    c = sqlite3.connect(DB, timeout=30)
    c.execute("""CREATE TABLE IF NOT EXISTS shown (tag_id TEXT PRIMARY KEY, kind TEXT, source_id TEXT,
                   scene_id TEXT, idx INTEGER, sha TEXT, updated TEXT)""")
    return c


# ----------------------------------------------------------------------- helpers
def sniff(data):
    """Real image type from the bytes (servers sometimes send the wrong header)."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def is_animated_webp(data):
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP" and b"ANIM" in data[:200]


class TagImages:
    def __init__(self, stash, cfg):
        self.s, self.cfg = stash, cfg
        self.dry = bool(cfg.get("dryRun"))
        self.static = bool(cfg.get("staticOnly"))
        self.no_markers = bool(cfg.get("noMarkers"))
        self.max_mb = float(cfg.get("maxImageMB") or 4)
        self.shared_min = int(cfg.get("placeholderMin") or 5)
        skip = cfg.get("skipTags") if cfg.get("skipTags") is not None else DEFAULT_SKIP
        self.skip = {x.strip().lower() for x in str(skip).split(",") if x.strip()}
        self.used_scenes = Counter()          # scene -> how many tags use it (variety)
        c = db()
        for (sid,) in c.execute("SELECT scene_id FROM shown WHERE scene_id IS NOT NULL"):
            self.used_scenes[sid] += 1

    # --- candidates ----------------------------------------------------------
    def candidates(self, tag_id, variety=True):
        out = []
        if not self.no_markers:
            for depth in (0, -1):
                ms = self.s.gql("""query($t: [ID!], $d: Int) { findSceneMarkers(
                        scene_marker_filter: {tags: {value: $t, modifier: INCLUDES, depth: $d}}, filter: {per_page: 60}) {
                        scene_markers { id preview screenshot primary_tag { id } scene { id rating100 play_count o_counter } } } }""",
                                {"t": [str(tag_id)], "d": depth})["findSceneMarkers"]["scene_markers"]
                if ms:
                    ms.sort(key=lambda m: (m["primary_tag"]["id"] == str(tag_id), (m["scene"] or {}).get("rating100") or 0,
                                           (m["scene"] or {}).get("play_count") or 0), reverse=True)
                    for m in ms:
                        sid = (m.get("scene") or {}).get("id")
                        if not self.static and m.get("preview"):
                            out.append(("marker-preview", m["id"], sid, m["preview"]))
                        if m.get("screenshot"):
                            out.append(("marker-still", m["id"], sid, m["screenshot"]))
                    break
        for depth in (0, -1):
            sc = self.s.gql("""query($t: [ID!], $d: Int) { findScenes(
                    scene_filter: {tags: {value: $t, modifier: INCLUDES, depth: $d}},
                    filter: {per_page: 60, sort: "rating", direction: DESC}) {
                    scenes { id rating100 play_count o_counter paths { screenshot } } } }""",
                            {"t": [str(tag_id)], "d": depth})["findScenes"]["scenes"]
            if sc:
                sc.sort(key=lambda s: (s.get("rating100") or 0, s.get("play_count") or 0, s.get("o_counter") or 0), reverse=True)
                out += [("scene-cover", s["id"], s["id"], s["paths"]["screenshot"]) for s in sc if (s.get("paths") or {}).get("screenshot")]
                break
        # variety: candidates from scenes already used by other tags go to the back (stable order otherwise)
        if not variety:
            return out                                    # stable order: the tag page button cycles through it
        return sorted(out, key=lambda x: self.used_scenes.get(x[2], 0) > 0)

    def load(self, cand):
        kind, _, _, url = cand
        try:
            data, ctype = self.s.fetch(url)
        except Exception as e:  # noqa: BLE001
            debug(f"  {kind} {url}: {e}")
            return None
        real = sniff(data)
        if not real or len(data) < 2000:
            return None                                   # not an image / empty / "not generated" placeholder
        if len(data) > self.max_mb * 1024 * 1024:
            debug(f"  {kind}: {len(data) // 1024} KB is over the {self.max_mb} MB limit - skipped")
            return None
        if kind == "marker-preview" and not is_animated_webp(data):
            return None                                   # no animated preview generated - the still comes next
        return data, real

    # --- apply ---------------------------------------------------------------
    def set_image(self, tag, start=0, avoid_sha=None, variety=True):
        """Give `tag` the first usable candidate from index `start`. -> (ok, msg)"""
        cands = self.candidates(tag["id"], variety)
        if not cands:
            return False, f'"{tag["name"]}": no scenes or markers with this tag (or its sub-tags) - nothing to use'
        n = len(cands)
        for k in range(n):
            i = (start + k) % n
            got = self.load(cands[i])
            if not got:
                continue
            data, ctype = got
            sha = hashlib.sha256(data).hexdigest()
            if avoid_sha and sha == avoid_sha and n > 1:
                continue
            kind, src, scene, _ = cands[i]
            what = {"marker-preview": "animated marker preview", "marker-still": "marker screenshot",
                    "scene-cover": "scene cover"}[kind]
            if not self.dry:
                self.s.gql("mutation($i: TagUpdateInput!) { tagUpdate(input: $i) { id } }",
                           {"i": {"id": tag["id"], "image": f"data:{ctype};base64,{base64.b64encode(data).decode()}"}})
                c = db()
                old = c.execute("SELECT scene_id FROM shown WHERE tag_id=?", (str(tag["id"]),)).fetchone()
                if old and old[0]:
                    self.used_scenes[old[0]] -= 1
                c.execute("INSERT OR REPLACE INTO shown VALUES (?,?,?,?,?,?,?)",
                          (str(tag["id"]), kind, str(src), str(scene), i, sha, datetime.now().isoformat(timespec="seconds")))
                c.commit()
            self.used_scenes[str(scene)] += 1
            return True, f'{"[dry] " if self.dry else ""}"{tag["name"]}": {what} from scene {scene} ({len(data) // 1024} KB, choice {i + 1}/{n})'
        return False, f'"{tag["name"]}": {n} candidate(s), none had a usable picture (generate screenshots / marker previews in Stash)'

    # --- runs ----------------------------------------------------------------
    def all_tags(self):
        return self.s.gql("{ findTags(filter: {per_page: -1, sort: \"scenes_count\", direction: DESC}) "
                          "{ tags { id name image_path scene_count(depth: -1) scene_marker_count(depth: -1) } } }")["findTags"]["tags"]

    def placeholder_ids(self, tags):
        """Tags whose saved image is identical to that of >= placeholderMin other tags."""
        groups = {}
        with_img = [t for t in tags if t.get("image_path") and "default=true" not in t["image_path"]]
        info(f"Checking {len(with_img)} saved tag images for shared placeholders...")
        for i, t in enumerate(with_img, 1):
            if i % 100 == 0:
                progress(i / len(with_img) / 2)
            try:
                data, _ = self.s.fetch(t["image_path"])
            except Exception:  # noqa: BLE001
                continue
            groups.setdefault(hashlib.sha256(data).hexdigest(), []).append(t["id"])
        bad = set()
        for h, ids in groups.items():
            if len(ids) >= self.shared_min:
                bad.update(ids)
                info(f"  one image is shared by {len(ids)} tags - treated as a placeholder")
        return bad

    def run(self, mode):
        tags = [t for t in self.all_tags() if t["name"].strip().lower() not in self.skip]
        if mode == "missing":
            todo = [t for t in tags if not t.get("image_path") or "default=true" in t["image_path"]]
        elif mode == "placeholders":
            bad = self.placeholder_ids(tags)
            todo = [t for t in tags if t["id"] in bad]
        else:
            todo = tags
        todo = [t for t in todo if (t.get("scene_count") or 0) + (t.get("scene_marker_count") or 0) > 0]
        info(f"Tag Images: mode '{mode}', {len(todo)} tag(s) to do"
             + (" - DRY RUN, nothing is saved" if self.dry else "")
             + (" (static images only)" if self.static else " (animated marker previews preferred)"))
        done = failed = 0
        for i, t in enumerate(todo, 1):
            progress(0.5 + i / max(len(todo), 1) / 2 if mode == "placeholders" else i / max(len(todo), 1))
            try:
                ok, msg = self.set_image(t)
            except Exception as e:  # noqa: BLE001
                ok, msg = False, f'"{t["name"]}": {e}'
            (info if ok else debug)(msg)
            done += ok
            failed += not ok
        info(f"Tag Images done: {done} tag(s) {'would get' if self.dry else 'got'} a picture, {failed} without a usable source"
             + (" (dry run)" if self.dry else ""))

    def next_image(self, tag_id):
        t = self.s.gql("query($id: ID!) { findTag(id: $id) { id name image_path } }", {"id": str(tag_id)})["findTag"]
        if not t:
            return {"ok": False, "msg": f"tag {tag_id} not found"}
        row = db().execute("SELECT idx, sha FROM shown WHERE tag_id=?", (str(tag_id),)).fetchone()
        start, sha = ((row[0] + 1), row[1]) if row else (0, None)
        ok, msg = self.set_image(t, start=start, avoid_sha=sha, variety=False)
        info(msg) if ok else warn(msg)
        return {"ok": ok, "msg": msg, "dryRun": self.dry}


def report():
    c = db()
    rows = list(c.execute("SELECT kind, COUNT(*) FROM shown GROUP BY kind"))
    info("Tag Images: " + (", ".join(f"{k} {n}" for k, n in rows) or "no images set yet"))


def main():
    raw = json.loads(sys.stdin.read() or "{}")
    stash = Stash(raw.get("server_connection") or {})
    args = raw.get("args") or {}
    mode = args.get("mode") or "missing"
    try:
        if mode == "report":
            report()
        elif mode == "next_image":
            print(json.dumps({"output": TagImages(stash, stash.settings()).next_image(args.get("tag_id"))}))
            return
        else:
            TagImages(stash, stash.settings()).run(mode)
    except Exception as e:  # noqa: BLE001
        error(f"Tag Images: {e}")
        if mode == "next_image":
            print(json.dumps({"output": {"ok": False, "msg": str(e)}}))
            return
        sys.exit(1)
    print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
