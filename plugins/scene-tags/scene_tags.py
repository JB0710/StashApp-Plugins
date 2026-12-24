#!/usr/bin/env python3
"""
Scene Tags (Stash plugin) - adds tags to scenes that have none, from StashDB and ThePornDB.

For every scene without tags (newest first, "Scenes per run" at a time):
  1. StashDB: a scene linked to StashDB (StashDB ID) is read straight from StashDB by that ID; any other
     scene is looked up by its fingerprints (scrapeMultiScenes - the same lookup as the Scene Tagger).
     Several fingerprint matches -> only the tags they all share.
  2. ThePornDB: the same through ThePornDB's stash-box endpoint - only for scenes that got no tags from
     StashDB (setting "Always ask both" = ask ThePornDB for every scene too).
  3. The tags found are added (tags already in Stash are matched by name / alias, like the Tagger; missing
     ones are created unless "Don't create tags" is on).
  4. A site that was asked and had no tags for the scene (scene not found there, or found without tags)
     adds the marker tag "No-Tags-StashDB" / "No-Tags-ThePornDB". Then the scene has a tag, so the next
     runs don't ask again. A lookup that FAILED (site down, timeout) adds nothing - the scene is retried.
Task "Re-check No-Tags scenes" asks the sites again for scenes carrying a marker tag: tags found ->
added and the marker removed.

Tasks run by hand (Settings > Tasks > Plugin Tasks > Scene Tags) or from cron
(cron, see the README: every 6 h + the re-check weekly).
Python standard library only. Log: Stash log + logs/scene-tags-YYYY-MM.log in the plugin folder.
"""
import datetime as dt
import fcntl
import json
import os
import sys
import time
import urllib.request

PLUGIN_ID = "scene-tags"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.path.join(HERE, "logs")
SITES = [  # key, label, endpoint match, default marker tag
    ("stashdb", "StashDB", "stashdb.org", "No-Tags-StashDB"),
    ("tpdb", "ThePornDB", "theporndb.net", "No-Tags-ThePornDB"),
]
SCENE_FIELDS = "id title stash_ids { endpoint stash_id } tags { id }"


# ----------------------------------------------------------------------------------------------- logging
def _log(level, msg):
    lv = {"d": "debug", "i": "info", "w": "warning", "e": "error"}[level]
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    try:
        os.makedirs(LOGDIR, exist_ok=True)
        with open(os.path.join(LOGDIR, f"scene-tags-{dt.date.today():%Y-%m}.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {lv:<7} {msg}\n")
    except OSError:
        pass


def debug(m): _log("d", m)
def info(m): _log("i", m)
def warn(m): _log("w", m)
def error(m): _log("e", m)
def progress(p): sys.stderr.write(f"\x01p\x02{p}\n")


# ----------------------------------------------------------------------------------------------- Stash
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
        return post(self.url, self.headers, query, variables, timeout)

    def settings(self):
        try:
            return (self.gql("query { configuration { plugins } }")["configuration"]["plugins"] or {}).get(PLUGIN_ID) or {}
        except Exception as e:  # noqa: BLE001
            warn(f"could not read plugin settings: {e}")
            return {}


def post(url, headers, query, variables=None, timeout=600):
    req = urllib.request.Request(url, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                 headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = json.load(r)
    if body.get("errors"):
        raise RuntimeError("; ".join(e.get("message", "") for e in body["errors"]))
    return body["data"]


class LookupFailed(Exception):
    pass


# ----------------------------------------------------------------------------------------------- run
class Run:
    def __init__(self, stash, cfg):
        self.s, self.cfg = stash, cfg
        self.dry = bool(cfg.get("dryRun"))
        self.create = not cfg.get("noCreateTags")
        self.both = bool(cfg.get("alwaysBoth"))
        self.max = int(cfg.get("maxScenes") or 500)
        self.delay = float(cfg.get("delaySeconds") or 1)
        self.batch = 20
        self.tag_cache = {}
        boxes = self.s.gql("query { configuration { general { stashBoxes { endpoint api_key name } } } }")[
            "configuration"]["general"]["stashBoxes"] or []
        self.sites = []
        for key, label, match, marker in SITES:
            box = next((b for b in boxes if match in (b.get("endpoint") or "").lower()), None)
            if not box:
                warn(f"{label} isn't set up in Stash (Settings > Metadata Providers > Stash-box Endpoints) - skipped")
                continue
            self.sites.append({"key": key, "label": label, "endpoint": box["endpoint"], "api_key": box.get("api_key") or "",
                               "marker": (cfg.get(key + "MarkerTag") or marker).strip(), "marker_id": None})
        if not self.sites:
            raise RuntimeError("neither StashDB nor ThePornDB is set up as a stash-box endpoint in Stash")
        self.stats = {"scenes": 0, "tagged": 0, "tags_added": 0, "created": 0, "errors": 0,
                      **{s["key"] + "_tags": 0 for s in self.sites}, **{s["key"] + "_none": 0 for s in self.sites},
                      "ambiguous": 0, "markers_removed": 0}
        for site in self.sites:
            site["marker_id"] = self.tag_id(site["marker"], create=True)

    # ---------------------------------------------------------------- tags in Stash
    def tag_id(self, name, create=True):
        k = name.lower()
        if k in self.tag_cache:
            return self.tag_cache[k]
        t = self.s.gql("""query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS},
                           OR: {aliases: {value: $n, modifier: EQUALS}}}, filter: {per_page: 1}) { tags { id } } }""",
                       {"n": name})["findTags"]["tags"]
        tid = t[0]["id"] if t else None
        if not tid and create:
            if self.dry:
                tid = f"new:{name}"
            else:
                tid = self.s.gql('mutation($n: String!) { tagCreate(input: {name: $n}) { id } }', {"n": name})["tagCreate"]["id"]
                self.stats["created"] += 1
                info(f"  created tag '{name}'")
        self.tag_cache[k] = tid
        return tid

    def local_ids(self, scraped):
        """scraped tags [{stored_id, name}] -> local tag ids (created if allowed)"""
        out = []
        for t in scraped:
            tid = t.get("stored_id")
            if not tid and (t.get("name") or "").strip():
                tid = self.tag_id(t["name"].strip(), create=self.create)
            if tid and tid not in out:
                out.append(tid)
        return out

    # ---------------------------------------------------------------- lookups
    def by_fingerprints(self, site, scenes):
        """{scene_id: [tags] | None (no match) | 'ambiguous'}"""
        q = f"""query($ids: [ID!]) {{ scrapeMultiScenes(source: {{stash_box_endpoint: {json.dumps(site['endpoint'])}}},
                input: {{scene_ids: $ids}}) {{ remote_site_id tags {{ stored_id name }} }} }}"""
        try:
            res = self.s.gql(q, {"ids": [s["id"] for s in scenes]})["scrapeMultiScenes"]
        except Exception as e:  # noqa: BLE001
            raise LookupFailed(str(e))
        out = {}
        for sc, matches in zip(scenes, res):
            matches = [m for m in (matches or []) if m and (m.get("remote_site_id") or m.get("tags"))]   # empty placeholder = no match
            if not matches:
                out[sc["id"]] = None
                continue
            sets = [{(t.get("stored_id") or "") + "|" + (t.get("name") or "").lower(): t for t in (m.get("tags") or [])} for m in matches]
            common = set(sets[0])
            for s_ in sets[1:]:
                common &= set(s_)
            if len(matches) > 1 and not common and any(sets):
                out[sc["id"]] = "ambiguous"
            else:
                out[sc["id"]] = [sets[0][k] for k in sorted(common)]
        return out

    def by_id(self, site, remote_id):
        h = {"Content-Type": "application/json"}
        if site["api_key"]:
            h["ApiKey"] = site["api_key"]
        try:
            d = post(site["endpoint"], h, "query($id: ID!) { findScene(id: $id) { id tags { name } } }", {"id": remote_id}, 60)
        except Exception as e:  # noqa: BLE001
            raise LookupFailed(str(e))
        sc = d.get("findScene")
        return None if not sc else [{"stored_id": None, "name": t["name"]} for t in sc.get("tags") or []]

    def lookup(self, site, scenes):
        """{scene_id: [tags] | None | 'ambiguous' | 'failed'}"""
        out, fp = {}, []
        for sc in scenes:
            rid = next((x["stash_id"] for x in sc.get("stash_ids") or [] if x["endpoint"] == site["endpoint"]), None)
            if rid:
                try:
                    out[sc["id"]] = self.by_id(site, rid)
                    if out[sc["id"]] is not None:
                        continue
                except LookupFailed as e:
                    warn(f"  {site['label']} scene {rid}: {e}")
                    out[sc["id"]] = "failed"
                    continue
            fp.append(sc)
        if fp:
            try:
                out.update(self.by_fingerprints(site, fp))
            except LookupFailed as e:
                warn(f"  {site['label']} fingerprint lookup failed for {len(fp)} scenes: {e}")
                out.update({sc["id"]: "failed" for sc in fp})
        return out

    # ---------------------------------------------------------------- apply
    def save(self, scene, add_ids, remove_ids, note):
        cur = [t["id"] for t in scene.get("tags") or []]
        new = [t for t in cur if t not in remove_ids] + [t for t in add_ids if t not in cur]
        if new == cur:
            return False
        info(f"  scene {scene['id']} {scene.get('title') or ''}: {note}")
        if not self.dry:
            self.s.gql("mutation($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }",
                       {"i": {"id": scene["id"], "tag_ids": [t for t in new if not str(t).startswith("new:")]}})
        scene["tags"] = [{"id": t} for t in new]
        return True

    def process(self, scenes, recheck=False):
        failures = 0
        for i in range(0, len(scenes), self.batch):
            chunk = scenes[i:i + self.batch]
            progress(i / max(len(scenes), 1))
            found = {sc["id"]: [] for sc in chunk}
            asked = {sc["id"]: {} for sc in chunk}         # site key -> result
            for site in self.sites:
                todo = chunk
                if recheck:
                    todo = [sc for sc in chunk if site["marker_id"] in {t["id"] for t in sc.get("tags") or []}]
                elif site["key"] != "stashdb" and not self.both:
                    todo = [sc for sc in chunk if not found[sc["id"]]]
                if not todo:
                    continue
                res = self.lookup(site, todo)
                for sc in todo:
                    r = res.get(sc["id"], "failed")
                    asked[sc["id"]][site["key"]] = r
                    if isinstance(r, list) and r:
                        found[sc["id"]] += [t for t in self.local_ids(r) if t not in found[sc["id"]]]
                time.sleep(self.delay)
            failed_all = 0
            for sc in chunk:
                self.stats["scenes"] += 1
                try:
                    add, remove, notes = list(found[sc["id"]]), [], []
                    for site in self.sites:
                        if site["key"] not in asked[sc["id"]]:
                            continue                                    # not asked
                        r = asked[sc["id"]][site["key"]]
                        if r == "failed":
                            failed_all += 1
                            continue
                        if r == "ambiguous":
                            self.stats["ambiguous"] += 1
                            notes.append(f"{site['label']}: several matches, no shared tags")
                            continue
                        n = len(self.local_ids(r)) if isinstance(r, list) else 0
                        if n:
                            self.stats[site["key"] + "_tags"] += 1
                            notes.append(f"{site['label']}: {n} tags")
                            if recheck:
                                remove.append(site["marker_id"])
                        else:
                            self.stats[site["key"] + "_none"] += 1
                            notes.append(f"{site['label']}: " + ("not found" if r is None else "no tags" if not r else "only tags not in Stash"))
                            if not recheck:
                                add.append(site["marker_id"])
                    if recheck and remove:
                        self.stats["markers_removed"] += len(remove)
                    before = {t["id"] for t in sc.get("tags") or []}
                    new_tags = [t for t in found[sc["id"]] if t not in before]
                    if self.save(sc, add, remove, "; ".join(notes)) and new_tags:
                        self.stats["tagged"] += 1
                        self.stats["tags_added"] += len(new_tags)
                except Exception as e:  # noqa: BLE001
                    self.stats["errors"] += 1
                    warn(f"  scene {sc['id']}: {e}")
            failures = failures + 1 if failed_all >= len(chunk) * len(self.sites) else 0
            if failures >= 3:
                error("3 batches in a row failed on every site - sites down or API keys invalid? Stopping.")
                break

    def scenes(self, scene_filter):
        out, page = [], 1
        while len(out) < self.max:
            per = min(100, self.max - len(out))
            d = self.s.gql(f"""query($f: SceneFilterType, $p: Int!, $n: Int!) {{ findScenes(scene_filter: $f,
                    filter: {{page: $p, per_page: $n, sort: "created_at", direction: DESC}}) {{ count scenes {{ {SCENE_FIELDS} }} }} }}""",
                           {"f": scene_filter, "p": page, "n": per})["findScenes"]
            out += d["scenes"]
            if len(d["scenes"]) < per:
                break
            page += 1
        return out, d["count"]

    def run(self):
        scenes, total = self.scenes({"tag_count": {"value": 0, "modifier": "EQUALS"}})
        info(f"Scene Tags{' (DRY RUN)' if self.dry else ''}: {total:,} scenes without tags, checking {len(scenes):,} "
             f"on {' + '.join(s['label'] for s in self.sites)}")
        self.process(scenes)
        self.summary()

    def recheck(self):
        ids = [s["marker_id"] for s in self.sites if s["marker_id"] and not str(s["marker_id"]).startswith("new:")]
        if not ids:
            info("No marker tags yet - nothing to re-check")
            return
        scenes, total = self.scenes({"tags": {"value": ids, "modifier": "INCLUDES", "depth": 0}})
        info(f"Scene Tags re-check{' (DRY RUN)' if self.dry else ''}: {total:,} scenes with a No-Tags marker, checking {len(scenes):,}")
        self.process(scenes, recheck=True)
        self.summary()

    def report(self):
        n = self.s.gql('query { findScenes(scene_filter: {tag_count: {value: 0, modifier: EQUALS}}, filter: {per_page: 0}) { count } }')["findScenes"]["count"]
        parts = [f"scenes without tags: {n:,}"]
        for s in self.sites:
            if s["marker_id"] and not str(s["marker_id"]).startswith("new:"):
                c = self.s.gql('query($t: [ID!]) { findScenes(scene_filter: {tags: {value: $t, modifier: INCLUDES}}, filter: {per_page: 0}) { count } }',
                               {"t": [s["marker_id"]]})["findScenes"]["count"]
                parts.append(f"'{s['marker']}': {c:,}")
        info("Scene Tags report - " + ", ".join(parts))

    def summary(self):
        st = self.stats
        per = ", ".join(f"{s['label']} tags {st[s['key'] + '_tags']} / none {st[s['key'] + '_none']}" for s in self.sites)
        info(f"Done: {st['scenes']} scenes checked - {st['tagged']} got tags ({st['tags_added']} tags, {st['created']} tags created); "
             f"{per}; {st['ambiguous']} ambiguous; {st['markers_removed']} markers removed; {st['errors']} errors")


def main():
    data = json.loads(sys.stdin.read() or "{}")
    stash = Stash(data.get("server_connection") or {})
    mode = (data.get("args") or {}).get("mode", "run")
    lock = open(os.path.join(HERE, ".scene-tags.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        info("Scene Tags is already running - skipped")
        print(json.dumps({"output": "busy"}))
        return
    try:
        r = Run(stash, stash.settings())
        {"run": r.run, "recheck": r.recheck, "report": r.report}.get(mode, r.run)()
    except Exception as e:  # noqa: BLE001
        error(f"Scene Tags: {e}")
        print(json.dumps({"error": str(e)}))
        return
    print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
