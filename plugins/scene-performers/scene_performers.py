#!/usr/bin/env python3
"""
Scene Performers (Stash plugin) - adds performers to scenes that have none, from StashDB.

For every scene without performers it asks Stash to scrape the scene from the StashDB stash-box
by its fingerprints (scrapeMultiScenes - the same lookup as the Scene Tagger), in batches:
  - exactly one StashDB match (or several that list the same performers) -> its performers are
    added to the scene. Performers already in Stash are used (matched by StashDB ID / name, like
    the Tagger); missing ones are created with their StashDB link (setting "Don't create performers")
  - several matches with different performers -> tag "Review Scene Performers" (nothing changed)
  - no match -> remembered; tried again after "Re-check after" days
Only performers whose gender is in "Genders to add" (default FEMALE) are added or created; the others
are ignored (also when deciding whether several matches agree). v1.1.0
Scenes that got performers lose the review tag automatically. Task "Re-check scenes tagged Review Scene
Performers" (mode review) removes the tag from tagged scenes that have performers and looks the others up again
(with the gender filter, earlier ambiguous matches often agree now).

Tasks run by hand or from cron (cron, see the README: every 12 h).
Python standard library only. Log: Stash log + logs/scene-performers-YYYY-MM.log in the plugin folder.
"""
import datetime as dt
import json
import os
import sqlite3
import sys
import time
import urllib.request

PLUGIN_ID = "scene-performers"
HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "scene-performers.db")
LOGDIR = os.path.join(HERE, "logs")
REVIEW_DEFAULT = "Review Scene Performers"
GENDER_DEFAULT = "FEMALE"
GENDERS = {"MALE", "FEMALE", "TRANSGENDER_MALE", "TRANSGENDER_FEMALE", "INTERSEX", "NON_BINARY"}


# ----------------------------------------------------------------------------------------------- logging
def _log(level, msg):
    lv = {"d": "debug", "i": "info", "w": "warning", "e": "error"}[level]
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    try:
        os.makedirs(LOGDIR, exist_ok=True)
        with open(os.path.join(LOGDIR, f"scene-performers-{dt.date.today():%Y-%m}.log"), "a", encoding="utf-8") as f:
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


def db():
    c = sqlite3.connect(DB, timeout=30)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS checked (scene_id TEXT PRIMARY KEY, result TEXT, matches INTEGER,
                 detail TEXT, checked TEXT)""")
    return c


# ----------------------------------------------------------------------------------------------- helpers
class Run:
    def __init__(self, stash, cfg):
        self.s, self.cfg = stash, cfg
        self.dry = bool(cfg.get("dryRun"))
        self.create = not cfg.get("noCreatePerformers")
        self.link = bool(cfg.get("linkScene"))
        self.recheck = int(cfg.get("recheckDays") or 7)
        self.max = int(cfg.get("maxScenes") or 500)
        self.batch = 20
        self.review_name = (cfg.get("reviewTag") or REVIEW_DEFAULT).strip()
        self.genders = {g for g in (_g(x) for x in (cfg.get("genders") or GENDER_DEFAULT).split(",")) if g in GENDERS} \
            or {GENDER_DEFAULT}
        self.gender_cache = {}
        self.c = db()
        self.endpoint = self.stashdb_endpoint()
        self.perf_cache = {}
        self.stats = {"scenes": 0, "updated": 0, "performers_added": 0, "created": 0, "review": 0,
                      "nomatch": 0, "noperf": 0, "errors": 0, "skipped_gender": 0}

    def stashdb_endpoint(self):
        boxes = self.s.gql("query { configuration { general { stashBoxes { endpoint name } } } }")[
            "configuration"]["general"]["stashBoxes"]
        ep = next((b["endpoint"] for b in boxes if "stashdb.org" in b["endpoint"]), None)
        if not ep:
            raise RuntimeError("StashDB isn't set up in Stash (Settings > Metadata Providers > Stash-box Endpoints)")
        return ep

    def tag_id(self, name, create=True):
        t = self.s.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                       {"n": name})["findTags"]["tags"]
        if t:
            return t[0]["id"]
        if not create or self.dry:
            return None
        return self.s.gql('mutation($n: String!) { tagCreate(input: {name: $n}) { id } }', {"n": name})["tagCreate"]["id"]

    def scenes_without_performers(self, ignore_history):
        rid = self.tag_id(self.review_name, create=False)
        f = {"performer_count": {"value": 0, "modifier": "EQUALS"}}
        if rid:
            f["tags"] = {"value": [rid], "modifier": "EXCLUDES"}
        out, page = [], 1
        while True:
            res = self.s.gql("""query($f: SceneFilterType, $p: Int) { findScenes(scene_filter: $f,
                       filter: {per_page: 500, page: $p, sort: "created_at", direction: DESC}) { count scenes { id title } } }""",
                             {"f": f, "p": page})["findScenes"]
            out += res["scenes"]
            if len(out) >= res["count"] or not res["scenes"]:
                break
            page += 1
        total = len(out)
        if not ignore_history:
            cutoff = (dt.datetime.now() - dt.timedelta(days=self.recheck)).isoformat()
            recent = {r[0] for r in self.c.execute("SELECT scene_id FROM checked WHERE checked > ?", (cutoff,))}
            out = [s for s in out if s["id"] not in recent]
        info(f"{total} scenes without performers, {len(out)} to check now"
             + (f" (others checked in the last {self.recheck} days)" if total != len(out) else "")
             + (f", this run: first {self.max}" if len(out) > self.max else ""))
        return out[: self.max]

    # ------------------------------------------------------------------ performers
    def gender_of(self, sp):
        """gender of a scraped performer; falls back to the local performer's gender when StashDB gives none"""
        g = _g(sp.get("gender"))
        if g or not sp.get("stored_id"):
            return g
        pid = sp["stored_id"]
        if pid not in self.gender_cache:
            r = self.s.gql("query($id: ID!) { findPerformer(id: $id) { gender } }", {"id": pid})["findPerformer"]
            self.gender_cache[pid] = _g((r or {}).get("gender"))
        return self.gender_cache[pid]

    def wanted(self, perfs):
        """only the performers with a wanted gender (unknown gender = not added)"""
        keep = []
        for p in perfs or []:
            if self.gender_of(p) in self.genders:
                keep.append(p)
            else:
                self.stats["skipped_gender"] += 1
                debug(f"    {p.get('name')}: gender {p.get('gender') or 'unknown'} - not added")
        return keep

    def local_by_stashid(self, sid):
        q = """query($e: String!, $s: String!) { findPerformers(performer_filter: {stash_id_endpoint:
               {endpoint: $e, stash_id: $s, modifier: EQUALS}}) { performers { id name } } }"""
        r = self.s.gql(q, {"e": self.endpoint, "s": sid})["findPerformers"]["performers"]
        return r[0]["id"] if r else None

    def performer_id(self, sp):
        """local performer id for a scraped StashDB performer (create it if allowed)"""
        sid = sp.get("remote_site_id")
        key = sid or (sp.get("name") or "").lower()
        if key in self.perf_cache:
            return self.perf_cache[key]
        pid = sp.get("stored_id") or (self.local_by_stashid(sid) if sid else None)
        if not pid and self.create and sp.get("name"):
            inp = {"name": sp["name"]}
            if sp.get("disambiguation"):
                inp["disambiguation"] = sp["disambiguation"]
            g = _g(sp.get("gender"))
            if g in GENDERS:
                inp["gender"] = g
            if sid:
                inp["stash_ids"] = [{"endpoint": self.endpoint, "stash_id": sid}]
            if sp.get("aliases"):
                inp["alias_list"] = [a.strip() for a in sp["aliases"].split(",") if a.strip()]
            for k in ("birthdate", "country", "ethnicity", "hair_color", "eye_color", "measurements"):
                if sp.get(k):
                    inp[k] = sp[k]
            if sp.get("urls"):
                inp["urls"] = sp["urls"]
            if sp.get("images"):
                inp["image"] = sp["images"][0]
            if self.dry:
                info(f"    [dry run] would create performer {sp['name']} (StashDB {sid})")
                pid = f"new:{sp['name']}"
            else:
                try:
                    pid = self.s.gql("mutation($i: PerformerCreateInput!) { performerCreate(input: $i) { id } }",
                                     {"i": inp})["performerCreate"]["id"]
                except RuntimeError as e:          # e.g. name+disambiguation already exists, or a bad image
                    if "image" in inp:
                        inp.pop("image")
                        pid = self.s.gql("mutation($i: PerformerCreateInput!) { performerCreate(input: $i) { id } }",
                                         {"i": inp})["performerCreate"]["id"]
                    else:
                        raise e
                self.stats["created"] += 1
                info(f"    created performer {sp['name']} (StashDB {sid})")
        self.perf_cache[key] = pid
        return pid

    # ------------------------------------------------------------------ one batch
    def handle(self, scene, matches, review_id):
        sid, title = scene["id"], scene.get("title") or f"scene {scene['id']}"
        now = dt.datetime.now().isoformat(timespec="seconds")
        def remember(result, detail=""):
            if not self.dry:
                self.c.execute("INSERT OR REPLACE INTO checked VALUES (?,?,?,?,?)", (sid, result, len(matches), detail, now))
        matches = [dict(m, performers=self.wanted(m.get("performers"))) for m in matches if m]
        if not matches:
            self.stats["nomatch"] += 1
            debug(f"  {title}: no StashDB match")
            return remember("nomatch")
        sets = {tuple(sorted(p.get("remote_site_id") or p.get("name") or "" for p in (m.get("performers") or [])))
                for m in matches}
        if len(sets) > 1:
            self.stats["review"] += 1
            names = " | ".join(", ".join(p.get("name") or "?" for p in (m.get("performers") or [])) or "(none)"
                               for m in matches[:4])
            info(f"  {title}: {len(matches)} StashDB matches with different performers -> tag '{self.review_name}' ({names})")
            if not self.dry and review_id:
                self.s.gql("mutation($i: BulkSceneUpdateInput!) { bulkSceneUpdate(input: $i) { id } }",
                           {"i": {"ids": [sid], "tag_ids": {"ids": [review_id], "mode": "ADD"}}})
            return remember("review", names)
        m = matches[0]
        perfs = m.get("performers") or []
        if not perfs:
            self.stats["noperf"] += 1
            info(f"  {title}: StashDB scene '{m.get('title')}' lists no {'/'.join(sorted(self.genders)).lower()} performers")
            return remember("noperf", m.get("remote_site_id") or "")
        ids = []
        for p in perfs:
            pid = self.performer_id(p)
            if pid:
                ids.append(pid)
            else:
                info(f"    {p.get('name')}: not in Stash and creating is off - skipped")
        if not ids:
            return remember("noperf", "performers not in Stash")
        names = ", ".join(p.get("name") or "?" for p in perfs)
        upd = {"id": sid, "performer_ids": [i for i in ids if not str(i).startswith("new:")]}
        if self.link and len(matches) == 1 and m.get("remote_site_id"):   # only an unambiguous scene gets linked
            cur = self.s.gql("query($id: ID!) { findScene(id: $id) { stash_ids { endpoint stash_id } } }",
                             {"id": sid})["findScene"]["stash_ids"]
            if not any(x["endpoint"] == self.endpoint for x in cur):
                upd["stash_ids"] = [{"endpoint": x["endpoint"], "stash_id": x["stash_id"]} for x in cur] + \
                                   [{"endpoint": self.endpoint, "stash_id": m["remote_site_id"]}]
        if self.dry:
            info(f"  [dry run] {title}: would add {names}" + (" + StashDB link" if "stash_ids" in upd else ""))
        else:
            self.s.gql("mutation($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }", {"i": upd})
            info(f"  {title}: + {names}" + (" (+ StashDB link)" if "stash_ids" in upd else ""))
        self.stats["updated"] += 1
        self.stats["performers_added"] += len(ids)
        remember("updated", names)

    def run(self, ignore_history=False):
        info(f"Scene Performers: StashDB = {self.endpoint}{' - DRY RUN' if self.dry else ''}"
             f", genders {', '.join(sorted(self.genders))}"
             f"{'' if self.create else ', not creating performers'}")
        scenes = self.scenes_without_performers(ignore_history)
        self.lookup(scenes)
        self.cleanup_review()
        self.summary()

    def recheck_review(self):
        """scenes tagged with the review tag: tag removed when they have performers, the rest are looked up again"""
        info(f"Re-check '{self.review_name}': StashDB = {self.endpoint}{' - DRY RUN' if self.dry else ''}"
             f", genders {', '.join(sorted(self.genders))}")
        rid = self.tag_id(self.review_name, create=False)
        if not rid:
            info(f"Tag '{self.review_name}' doesn't exist - nothing to do")
            return
        fixed = self.cleanup_review()
        out, page = [], 1
        while True:
            res = self.s.gql("""query($t: [ID!], $p: Int) { findScenes(scene_filter: {tags: {value: $t, modifier: INCLUDES},
                     performer_count: {value: 0, modifier: EQUALS}}, filter: {per_page: 500, page: $p, sort: "created_at",
                     direction: DESC}) { count scenes { id title } } }""", {"t": [rid], "p": page})["findScenes"]
            out += res["scenes"]
            if len(out) >= res["count"] or not res["scenes"]:
                break
            page += 1
        info(f"{len(out)} scenes tagged '{self.review_name}' without performers - looking them up again")
        self.lookup(out, review_id=rid)
        fixed += self.cleanup_review()
        self.summary()
        info(f"Re-check done: '{self.review_name}' removed from {fixed} scenes, "
             f"{self.stats['review']} still need review")

    def lookup(self, scenes, review_id=None):
        if scenes and not review_id:
            review_id = self.tag_id(self.review_name)
        q = f"""query($ids: [ID!]) {{ scrapeMultiScenes(source: {{stash_box_endpoint: {json.dumps(self.endpoint)}}},
                input: {{scene_ids: $ids}}) {{ title remote_site_id
                  performers {{ stored_id name disambiguation gender aliases birthdate country ethnicity hair_color
                                eye_color measurements urls images remote_site_id }} }} }}"""
        errors_in_row = 0
        for i in range(0, len(scenes), self.batch):
            chunk = scenes[i:i + self.batch]
            progress(i / max(len(scenes), 1))
            try:
                res = self.s.gql(q, {"ids": [s["id"] for s in chunk]})["scrapeMultiScenes"]
                errors_in_row = 0
            except Exception as e:  # noqa: BLE001
                self.stats["errors"] += len(chunk)
                errors_in_row += 1
                warn(f"  StashDB lookup failed for {len(chunk)} scenes: {e}")
                if errors_in_row >= 3:
                    error("3 failed batches in a row - StashDB down or API key invalid? Stopping.")
                    break
                time.sleep(10)
                continue
            for scene, matches in zip(chunk, res):
                self.stats["scenes"] += 1
                try:
                    self.handle(scene, matches or [], review_id)
                except Exception as e:  # noqa: BLE001
                    self.stats["errors"] += 1
                    warn(f"  scene {scene['id']}: {e}")
            if not self.dry:
                self.c.commit()
            time.sleep(1)

    def summary(self):
        st = self.stats
        info(f"Done: {st['scenes']} checked - {st['updated']} scenes got performers ({st['performers_added']} added, "
             f"{st['created']} performers created), {st['review']} tagged '{self.review_name}', {st['nomatch']} no match, "
             f"{st['noperf']} match without wanted performers, {st['skipped_gender']} performers skipped (gender), "
             f"{st['errors']} errors")

    def cleanup_review(self):
        rid = self.tag_id(self.review_name, create=False)
        if not rid:
            return 0
        res = self.s.gql("""query($t: [ID!]) { findScenes(scene_filter: {tags: {value: $t, modifier: INCLUDES},
                 performer_count: {value: 0, modifier: GREATER_THAN}}, filter: {per_page: -1}) { scenes { id } } }""",
                         {"t": [rid]})["findScenes"]["scenes"]
        if res and not self.dry:
            self.s.gql("mutation($i: BulkSceneUpdateInput!) { bulkSceneUpdate(input: $i) { id } }",
                       {"i": {"ids": [s["id"] for s in res], "tag_ids": {"ids": [rid], "mode": "REMOVE"}}})
        if res:
            info(f"'{self.review_name}' {'would be ' if self.dry else ''}removed from {len(res)} scenes that have performers now")
        return len(res)

    def report(self):
        rows = self.c.execute("SELECT result, COUNT(*) FROM checked GROUP BY result").fetchall()
        info("History: " + (", ".join(f"{r}: {n}" for r, n in rows) or "empty"))
        path = os.path.join(LOGDIR, f"review-{dt.date.today():%Y-%m-%d}.csv")
        os.makedirs(LOGDIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("scene_id,result,matches,detail,checked\n")
            for r in self.c.execute("SELECT * FROM checked WHERE result IN ('review','noperf') ORDER BY checked DESC"):
                f.write(",".join('"' + str(x).replace('"', "'") + '"' for x in r) + "\n")
        info(f"Review / no-performer list: {path}")


def _g(v):
    return (v or "").strip().upper().replace(" ", "_").replace("-", "_")


def main():
    data = json.loads(sys.stdin.read() or "{}")
    stash = Stash(data.get("server_connection") or {})
    mode = (data.get("args") or {}).get("mode", "run")
    try:
        if mode == "reset":
            c = db()
            c.execute("DELETE FROM checked")
            c.commit()
            info("History cleared - the next run checks every scene without performers")
        else:
            r = Run(stash, stash.settings())
            if mode == "run":
                r.run()
            elif mode == "all":
                r.run(ignore_history=True)
            elif mode == "cleanup":
                r.cleanup_review()
            elif mode == "review":
                r.recheck_review()
            elif mode == "report":
                r.report()
    except Exception as e:  # noqa: BLE001
        error(f"Scene Performers: {e}")
        print(json.dumps({"error": str(e)}))
        return
    print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
