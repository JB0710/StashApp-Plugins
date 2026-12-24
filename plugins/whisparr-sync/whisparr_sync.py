#!/usr/bin/env python3
"""Whisparr Sync - Stash plugin (plugins/whisparr-sync)

Scene.Destroy.Post  -> find the scene in Whisparr (StashDB ID from the local map, else
                       file path), unmonitor it (or remove it) and add a list exclusion.
Scene.Create/Update -> keep the local map (scene id -> StashDB IDs + file paths) current.
Studio.Create/Update -> studio tagged "Block" (setting) -> Whisparr studio exclusion;
                       tag removed -> exclusion this plugin made is removed.
Task build_map      -> fill the map for every scene.   Task sync_studios -> all studios.
Task check          -> test Whisparr.
Operation whisparr_performers -> {Stash performer id: monitored?} for the UI badge
                       (whisparr-badge.js), cached 10 min in whisparr-performers.json.
Task tag_performers -> tag Whisparr-monitored performers (setting monitoredTag, default = the Monitor tag;
                       with the Monitor tag it only adds, never removes).
Operation delete_block -> "Delete & Block" button (whisparr-delete-block.js): remove each
                       scene from Whisparr with an exclusion (or add the exclusion if it isn't
                       in Whisparr), then delete it in Stash with its file.
Task import_performers -> bring Whisparr's monitored performers into Stash: create the
                       missing ones, fill empty fields of existing ones (never overwrite), and link a
                       single same-name unlinked Stash performer to StashDB (birthdate/gender checked).
Performer.Create/Update -> performer tagged "Monitor" (setting) -> monitored in Whisparr
                       (added if missing): Monitor Scene + Monitor New Items + quality profile +
                       root folder + Search on Add (settings). Untag -> unmonitor (optional).
Task monitor_tagged -> the same for every performer that already has the tag.
Scene.Create/Update -> scene tagged "Delete" (setting) -> Delete & Block it (Whisparr exclusion, then
                       Stash delete with the file), in the background, one at a time.
Task delete_tagged  -> the same for every scene that already has the tag.
Tag exclusions      -> Stash tags on Whisparr's tag exclusion list (keyed by StashDB tag ID):
                       operations tag_exclusions (UI data) / toggle_tag_exclusion (tag page button),
                       Tag.Create/Update hook (tag put under / taken out of the "Whisparr Exclude"
                       parent), tasks read_tag_exclusions (Whisparr -> Stash) + push_tag_exclusions.

Stdlib only. Logs to the Stash log and to logs/whisparr-sync-YYYY-MM.log in the plugin folder.
"""
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

PLUGIN_ID = "whisparr-sync"
HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "whisparr-sync.db")
LOGDIR = os.path.join(HERE, "logs")
DEFAULT_URL = "http://whisparr-v3:6969"


# ----------------------------------------------------------------------- logging
def _log(level, msg):
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    if level in "iwe":
        try:
            os.makedirs(LOGDIR, exist_ok=True)
            with open(os.path.join(LOGDIR, f"whisparr-sync-{datetime.now():%Y-%m}.log"), "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {dict(i='INFO', w='WARN', e='ERROR')[level]:5} {msg}\n")
        except OSError:
            pass


def debug(m): _log("d", m)
def info(m): _log("i", m)
def warn(m): _log("w", m)
def error(m): _log("e", m)
def progress(p): sys.stderr.write(f"\x01p\x02{p}\n")


# ----------------------------------------------------------------------- Stash
class Stash:
    def __init__(self, conn):
        scheme = conn.get("Scheme", "http")
        host = conn.get("Host", "localhost")
        if host in ("0.0.0.0", ""):
            host = "localhost"
        self.url = f"{scheme}://{host}:{conn.get('Port', 9999)}/graphql"
        self.headers = {"Content-Type": "application/json"}
        cookie = conn.get("SessionCookie") or {}
        if cookie.get("Value"):
            self.headers["Cookie"] = f"session={cookie['Value']}"
        key = conn.get("ApiKey") or os.environ.get("STASH_API_KEY", "")
        if key:
            self.headers["ApiKey"] = key

    def gql(self, query, variables=None):
        req = urllib.request.Request(self.url, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     headers=self.headers)
        with urllib.request.urlopen(req, timeout=120) as r:
            body = json.load(r)
        if body.get("errors"):
            raise RuntimeError("; ".join(e.get("message", "") for e in body["errors"]))
        return body["data"]

    def settings(self):
        try:
            plugins = self.gql("query { configuration { plugins } }")["configuration"]["plugins"] or {}
        except Exception as e:  # noqa: BLE001
            warn(f"could not read plugin settings: {e}")
            plugins = {}
        return plugins.get(PLUGIN_ID) or {}


SCENE_FIELDS = "id title files { path } stash_ids { endpoint stash_id }"


# ----------------------------------------------------------------------- map (sqlite)
def db():
    c = sqlite3.connect(DB, timeout=30)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS scenes (
                   scene_id TEXT PRIMARY KEY, title TEXT, stashdb_ids TEXT, paths TEXT, updated TEXT)""")
    c.execute("CREATE TABLE IF NOT EXISTS paths (path TEXT PRIMARY KEY, scene_id TEXT)")
    c.execute("""CREATE TABLE IF NOT EXISTS blocked_studios (
                   stashdb_id TEXT PRIMARY KEY, studio_id TEXT, name TEXT, exclusion_id INTEGER, created TEXT)""")
    return c


def remember(c, s):
    sdb = [x["stash_id"] for x in s.get("stash_ids") or [] if "stashdb.org" in x.get("endpoint", "")]
    paths = [f["path"] for f in s.get("files") or []]
    c.execute("INSERT OR REPLACE INTO scenes VALUES (?,?,?,?,?)",
              (str(s["id"]), s.get("title") or "", json.dumps(sdb), json.dumps(paths), datetime.now().isoformat()))
    c.execute("DELETE FROM paths WHERE scene_id=?", (str(s["id"]),))
    c.executemany("INSERT OR REPLACE INTO paths VALUES (?,?)", [(p, str(s["id"])) for p in paths])


def lookup(c, scene_id, path):
    row = c.execute("SELECT title, stashdb_ids, paths FROM scenes WHERE scene_id=?", (str(scene_id),)).fetchone()
    if not row and path:
        hit = c.execute("SELECT scene_id FROM paths WHERE path=?", (path,)).fetchone()
        if hit:
            row = c.execute("SELECT title, stashdb_ids, paths FROM scenes WHERE scene_id=?", (hit[0],)).fetchone()
    if not row:
        return None
    return {"title": row[0], "stashdb_ids": json.loads(row[1]), "paths": json.loads(row[2])}


def forget(c, scene_id):
    c.execute("DELETE FROM scenes WHERE scene_id=?", (str(scene_id),))
    c.execute("DELETE FROM paths WHERE scene_id=?", (str(scene_id),))


# ----------------------------------------------------------------------- Whisparr
class Whisparr:
    def __init__(self, url, key, dry):
        self.base = (url or DEFAULT_URL).rstrip("/") + "/api/v3"
        self.key, self.dry = key, dry
        self._all = None

    def call(self, method, ep, body=None):
        req = urllib.request.Request(self.base + ep, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Api-Key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Whisparr {method} {ep}: HTTP {e.code} {e.read().decode(errors='replace')[:200]}")
        except urllib.error.URLError as e:
            raise RuntimeError(f"can't reach Whisparr at {self.base}: {e.reason}")

    def by_stash_id(self, sid):
        res = self.call("GET", "/movie?stashId=" + urllib.parse.quote(sid)) or []
        return res[0] if res else None

    def by_path(self, path):
        if self._all is None:
            self._all = self.call("GET", "/movie?excludeLocalCovers=true") or []
        for m in self._all:
            if (m.get("movieFile") or {}).get("path") == path:
                return m
        for m in self._all:                      # same folder (one scene per folder)
            folder = (m.get("path") or "").rstrip("/")
            if folder and os.path.dirname(path) == folder:
                return m
        return None

    def excluded(self, foreign_id):
        res = self.call("GET", "/exclusions?stashId=" + urllib.parse.quote(foreign_id)) or []
        return bool(res)

    def unmonitor(self, m):
        if not m.get("monitored"):
            info(f'  already unmonitored in Whisparr: {m.get("title")}')
            return
        if self.dry:
            info(f'  DRY RUN would unmonitor: {m.get("title")}')
            return
        self.call("PATCH", f'/movie/{m["id"]}', {"monitored": False})
        info(f'  unmonitored in Whisparr: {m.get("title")}')

    def remove(self, m):
        if self.dry:
            info(f'  DRY RUN would remove from Whisparr (+ exclusion): {m.get("title")}')
            return
        self.call("DELETE", f'/movie/{m["id"]}?deleteFiles=false&addImportExclusion=true')
        info(f'  removed from Whisparr with import exclusion: {m.get("title")}')

    def exclusion(self, foreign_id, item_type):
        for e in self.call("GET", "/exclusions?stashId=" + urllib.parse.quote(foreign_id)) or []:
            if str(e.get("type", "")).lower() == item_type:
                return e
        return None

    def add_exclusion(self, foreign_id, title, item_type):
        """Returns the new exclusion id (None in dry run)."""
        if self.dry:
            info(f"  DRY RUN would add {item_type} exclusion: {title} ({foreign_id})")
            return None
        res = self.call("POST", "/exclusions", {"foreignId": foreign_id, "movieTitle": title or foreign_id,
                                                "type": item_type, "reason": "manual"})
        if not (res or {}).get("id"):
            e = self.exclusion(foreign_id, item_type)
            return (e or {}).get("id")
        return res["id"]

    def delete_exclusion(self, ex_id, title):
        if self.dry:
            info(f"  DRY RUN would remove exclusion: {title}")
            return
        self.call("DELETE", f"/exclusions/{ex_id}")

    def unmonitor_studio(self, foreign_id, title):
        ids = self.call("GET", "/movie/listByStudioForeignId?studioForeignId=" + urllib.parse.quote(foreign_id)) or []
        studios = self.call("GET", "/studio?stashId=" + urllib.parse.quote(foreign_id)) or []
        if self.dry:
            info(f"  DRY RUN would unmonitor {len(ids)} Whisparr scenes" + (" and the studio" if studios else "") + f" of {title}")
            return
        if ids:
            self.call("PATCH", "/movie/bulk/monitor?monitored=false", ids)
        for st in studios:
            if st.get("monitored"):
                st["monitored"] = False
                self.call("PUT", f'/studio/{st["id"]}', st)
        info(f"  unmonitored {len(ids)} Whisparr scenes" + (" and the studio" if studios else "") + f" of {title}")

    def exclude(self, foreign_id, title, item_type="scene"):
        if self.excluded(foreign_id):
            info(f"  already on the Whisparr exclusion list: {title}")
            return
        if self.dry:
            info(f"  DRY RUN would add list exclusion: {title} ({foreign_id})")
            return
        self.call("POST", "/exclusions", {"foreignId": foreign_id, "movieTitle": title or foreign_id,
                                          "type": item_type or "scene", "reason": "manual"})
        info(f"  added Whisparr list exclusion: {title} ({foreign_id})")


# ----------------------------------------------------------------------- actions
def on_destroy(stash, cfg, ctx):
    inp = ctx.get("input") or {}
    scene_id = ctx.get("id") or inp.get("id")
    path = inp.get("path") or ""
    file_deleted = bool(inp.get("delete_file"))
    c = db()
    known = lookup(c, scene_id, path)
    title = (known or {}).get("title") or os.path.basename(path) or f"scene {scene_id}"
    info(f"Scene deleted in Stash: {title} (id {scene_id}, file {'deleted' if file_deleted else 'kept'})")

    if not file_deleted and not cfg.get("alsoWhenFileKept"):
        info("  file kept - Whisparr left alone (enable 'Also when the file is kept' to change)")
        forget(c, scene_id); c.commit()
        return
    key = cfg.get("whisparrApiKey") or os.environ.get("WHISPARR_API_KEY", "")
    if not key:
        error("  no Whisparr API key - set it in Settings > Plugins > Whisparr Sync")
        return
    w = Whisparr(cfg.get("whisparrUrl"), key, bool(cfg.get("dryRun")))

    stash_ids = (known or {}).get("stashdb_ids") or []
    handled = set()
    for sid in stash_ids:
        m = w.by_stash_id(sid)
        act(w, cfg, m, sid, title)
        handled.add(sid)
    if not stash_ids:
        if not known:
            warn("  scene not in the map (run the 'Build scene map' task) - matching by file path")
        else:
            info("  scene has no StashDB ID - matching by file path")
        m = None
        for p in ([path] if path else []) + [p for p in (known or {}).get("paths", []) if p != path]:
            m = w.by_path(p)
            if m:
                break
        if m:
            act(w, cfg, m, m.get("foreignId") or m.get("stashId"), m.get("title") or title)
        else:
            info("  not found in Whisparr - nothing to do")
    if not cfg.get("dryRun"):
        forget(c, scene_id)
    c.commit()


def act(w, cfg, m, foreign_id, title):
    if m:
        info(f'  Whisparr match: {m.get("title")} (id {m["id"]})')
        if cfg.get("removeFromWhisparr"):
            w.remove(m)
            return
        w.unmonitor(m)
        item_type = str(m.get("itemType") or "scene").lower()
        foreign_id = m.get("foreignId") or foreign_id
    else:
        info(f"  not in Whisparr: {foreign_id}")
        item_type = "scene"
    if cfg.get("noExclusion") or not foreign_id:
        return
    w.exclude(foreign_id, m.get("title") if m else title, item_type)


def on_change(stash, ctx):
    sid = ctx.get("id")
    if not sid:
        return
    s = stash.gql(f"query($id: ID!) {{ findScene(id: $id) {{ {SCENE_FIELDS} }} }}", {"id": str(sid)})["findScene"]
    if s:
        c = db(); remember(c, s); c.commit()
        debug(f"map updated for scene {sid}")


def build_map(stash):
    c = db()
    page, per, done, total = 1, 1000, 0, None
    while True:
        d = stash.gql(f"""query($p: Int!, $n: Int!) {{ findScenes(filter: {{page: $p, per_page: $n, sort: "created_at", direction: ASC}})
                          {{ count scenes {{ {SCENE_FIELDS} }} }} }}""", {"p": page, "n": per})["findScenes"]
        total = d["count"]
        for s in d["scenes"]:
            remember(c, s)
        c.commit()
        done += len(d["scenes"])
        progress(done / total if total else 1)
        if not d["scenes"] or done >= total:
            break
        page += 1
    with_ids = sum(1 for (x,) in c.execute("SELECT stashdb_ids FROM scenes") if json.loads(x))
    info(f"Scene map built: {done} scenes, {with_ids} with a StashDB ID")


def check(cfg):
    key = cfg.get("whisparrApiKey") or os.environ.get("WHISPARR_API_KEY", "")
    if not key:
        error("No Whisparr API key set (Settings > Plugins > Whisparr Sync)")
        return
    w = Whisparr(cfg.get("whisparrUrl"), key, True)
    st = w.call("GET", "/system/status")
    info(f'Whisparr OK: {st.get("appName")} {st.get("version")} at {w.base}')
    c = db()
    n = c.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]
    info(f"Scene map: {n} scenes" + ("" if n else " - run the 'Build scene map' task"))
    try:
        t = MonitorTarget(w, cfg)
        info(f'Monitor tag "{t.tag}": quality profile "{t.profile}" (id {t.profile_id}), root folder {t.root} - OK')
    except RuntimeError as e:
        warn(f"Monitor tag settings: {e}")


# ----------------------------------------------------------------------- studios
STUDIO_FIELDS = ("id name tags { name } stash_ids { endpoint stash_id } "
                 "child_studios { id name stash_ids { endpoint stash_id } }")


def _sdb(obj):
    return [x["stash_id"] for x in obj.get("stash_ids") or [] if "stashdb.org" in x.get("endpoint", "")]


def _whisparr(cfg):
    key = cfg.get("whisparrApiKey") or os.environ.get("WHISPARR_API_KEY", "")
    if not key:
        error("no Whisparr API key - set it in Settings > Plugins > Whisparr Sync")
        return None
    return Whisparr(cfg.get("whisparrUrl"), key, bool(cfg.get("dryRun")))


def _targets(studio, cfg):
    """(stashdb_id, name, stash studio id) to block for this studio (+ children if enabled)."""
    out = [(sid, studio["name"], str(studio["id"])) for sid in _sdb(studio)]
    if cfg.get("blockChildStudios"):
        for ch in studio.get("child_studios") or []:
            out += [(sid, ch["name"], str(ch["id"])) for sid in _sdb(ch)]
    return out


def block(w, c, cfg, sid, name, studio_id):
    row = c.execute("SELECT exclusion_id FROM blocked_studios WHERE stashdb_id=?", (sid,)).fetchone()
    existing = w.exclusion(sid, "studio")
    if existing:
        if not row:
            info(f"  {name}: already excluded in Whisparr (not added by this plugin - left as is on untag)")
        else:
            debug(f"{name}: already blocked")
    else:
        ex_id = w.add_exclusion(sid, name, "studio")
        if not w.dry:
            c.execute("INSERT OR REPLACE INTO blocked_studios VALUES (?,?,?,?,?)",
                      (sid, studio_id, name, ex_id, datetime.now().isoformat()))
            info(f"  BLOCKED studio in Whisparr: {name} ({sid})")
    if cfg.get("unmonitorBlockedStudios"):
        w.unmonitor_studio(sid, name)


def unblock(w, c, cfg, sid, name):
    row = c.execute("SELECT exclusion_id FROM blocked_studios WHERE stashdb_id=?", (sid,)).fetchone()
    if not row:
        return
    if cfg.get("keepStudioExclusions"):
        info(f"  {name}: no longer tagged - exclusion kept (setting)")
    else:
        e = w.exclusion(sid, "studio")
        if e:
            w.delete_exclusion(e["id"], name)
        if not w.dry:
            info(f"  UNBLOCKED studio in Whisparr: {name}")
    if not w.dry:
        c.execute("DELETE FROM blocked_studios WHERE stashdb_id=?", (sid,))


# ----------------------------------------------------------------------- studios tagged "Monitor"
def _studio_root(cfg):
    return (cfg.get("monitorStudioRootFolder") or MONITOR_DEFAULTS["studio_root"]).strip().rstrip("/")


def _studio_db():
    c = db()
    c.execute("""CREATE TABLE IF NOT EXISTS monitored_studios (
                   stashdb_id TEXT PRIMARY KEY, studio_id TEXT, name TEXT, whisparr_id INTEGER, created TEXT)""")
    return c


def _whisparr_studio(w, sid):
    """Whisparr studio for a StashDB studio id, or None (GET /api/v3/studio?stashId=)."""
    res = w.call("GET", "/studio?stashId=" + urllib.parse.quote(sid)) or []
    if isinstance(res, dict):
        res = [res]
    return next((x for x in res if x.get("id") and x.get("foreignId") == sid), None)


def monitor_studio(w, c, t, sid, name, studio_id):
    """Monitor one StashDB studio in Whisparr (add it if missing). -> True if something changed.
    Whisparr studio fields (Whisparr-Eros StudioResource): monitored, moviesMonitored, searchOnAdd,
    qualityProfileId, rootFolderPath; refresh command RefreshStudios {studioIds}."""
    cur = _whisparr_studio(w, sid)
    settings = f'profile "{t.profile}", root {t.root}, search on add {"on" if t.search else "off"}'
    if cur:
        if cur.get("monitored"):
            debug(f"{name}: studio already monitored in Whisparr - left as is")
            wid, changed = cur["id"], False
        elif w.dry:
            info(f"  DRY RUN would monitor studio {name} in Whisparr ({settings})"); return False
        else:
            cur.update({"monitored": True, "searchOnAdd": t.search, "qualityProfileId": t.profile_id,
                        "rootFolderPath": t.root})
            cur.setdefault("searchTitle", cur.get("title") or name)
            w.call("PUT", f'/studio/{cur["id"]}', cur)
            w.call("POST", "/command", {"name": "RefreshStudios", "studioIds": [cur["id"]]})
            info(f"  MONITORED studio in Whisparr: {name} ({settings}) - refreshing to pick up scenes")
            wid, changed = cur["id"], True
    else:
        if w.dry:
            info(f"  DRY RUN would add + monitor studio {name} in Whisparr ({settings})"); return False
        body = {"foreignId": sid, "title": name, "searchTitle": name, "monitored": True, "moviesMonitored": False,
                "searchOnAdd": t.search, "qualityProfileId": t.profile_id, "rootFolderPath": t.root,
                "aliases": [], "tags": []}
        res = w.call("POST", "/studio", body) or {}
        wid = res.get("id") or (_whisparr_studio(w, sid) or {}).get("id")
        if wid:
            w.call("POST", "/command", {"name": "RefreshStudios", "studioIds": [wid]})
        info(f"  ADDED + MONITORED studio in Whisparr: {name} ({settings})")
        changed = True
    if changed or c.execute("SELECT 1 FROM monitored_studios WHERE stashdb_id=?", (sid,)).fetchone():
        c.execute("INSERT OR REPLACE INTO monitored_studios VALUES (?,?,?,?,?)",
                  (sid, str(studio_id), name, wid, datetime.now().isoformat()))
        c.commit()
    return changed


def unmonitor_studio(w, c, sid, name):
    if not c.execute("SELECT 1 FROM monitored_studios WHERE stashdb_id=?", (sid,)).fetchone():
        return False                                   # monitored by you, not by this plugin: leave it
    cur = _whisparr_studio(w, sid)
    if cur and cur.get("monitored"):
        if w.dry:
            info(f"  DRY RUN would unmonitor studio {name} in Whisparr"); return False
        cur["monitored"] = False
        cur.setdefault("searchTitle", cur.get("title") or name)
        w.call("PUT", f'/studio/{cur["id"]}', cur)
        info(f"  UNMONITORED studio in Whisparr: {name} (tag removed; its scenes are left as they are)")
    if not w.dry:
        c.execute("DELETE FROM monitored_studios WHERE stashdb_id=?", (sid,)); c.commit()
    return True


def on_studio_monitor(stash, cfg, ctx):
    """Studio hook: Monitor tag added -> monitor in Whisparr; removed (+ unmonitorOnUntag) -> unmonitor."""
    stid = ctx.get("id")
    if not stid:
        return
    st = stash.gql(f"query($id: ID!) {{ findStudio(id: $id) {{ {STUDIO_FIELDS} }} }}", {"id": str(stid)})["findStudio"]
    if not st:
        return
    tag_name = _monitor_cfg(cfg)[0]
    tagged = any(t["name"].strip().lower() == tag_name.lower() for t in st.get("tags") or [])
    c = _studio_db()
    mine = [r[0] for r in c.execute("SELECT stashdb_id FROM monitored_studios WHERE studio_id=?", (str(st["id"]),))]
    if not tagged and not (mine and cfg.get("unmonitorOnUntag")):
        return
    w = _whisparr(cfg)
    if not w:
        return
    if tagged:
        info(f'Studio tagged "{tag_name}": {st["name"]}')
        sids = _sdb(st)
        if not sids:
            warn(f"  {st['name']} has no StashDB ID - Whisparr adds studios by StashDB ID. "
                 "Link the studio to StashDB (Studio Tagger / Edit > StashDB), then save it again")
            return
        t = MonitorTarget(w, cfg, _studio_root(cfg))
        changed = False
        for sid in sids:
            changed |= monitor_studio(w, c, t, sid, st["name"], st["id"])
    else:
        info(f'Studio no longer tagged "{tag_name}": {st["name"]}')
        changed = any([unmonitor_studio(w, c, sid, st["name"]) for sid in mine])
    if changed:
        _drop_badge_cache()


def monitor_tagged_studios(stash, cfg, w):
    tag_name = _monitor_cfg(cfg)[0]
    tags = stash.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                     {"n": tag_name})["findTags"]["tags"]
    if not tags:
        return
    q = (f'query($t: [ID!]) {{ findStudios(studio_filter: {{tags: {{value: $t, modifier: INCLUDES}}}}, '
         f'filter: {{per_page: -1}}) {{ studios {{ {STUDIO_FIELDS} }} }} }}')
    studios = stash.gql(q, {"t": [tags[0]["id"]]})["findStudios"]["studios"]
    t = MonitorTarget(w, cfg, _studio_root(cfg))
    info(f'{len(studios)} studios tagged "{tag_name}" -> Whisparr profile "{t.profile}", root {t.root}'
         f'{" (DRY RUN)" if w.dry else ""}')
    c = _studio_db()
    done = skipped = 0
    for st in studios:
        sids = _sdb(st)
        if not sids:
            warn(f"  studio {st['name']}: no StashDB ID - skipped"); skipped += 1; continue
        try:
            for sid in sids:
                done += monitor_studio(w, c, t, sid, st["name"], st["id"])
        except RuntimeError as e:
            warn(f"  studio {st['name']}: {e}")
        time.sleep(0.3)
    if cfg.get("unmonitorOnUntag"):
        tagged_ids = {str(st["id"]) for st in studios}
        for sid, stid, name in list(c.execute("SELECT stashdb_id, studio_id, name FROM monitored_studios")):
            if stid not in tagged_ids:
                unmonitor_studio(w, c, sid, name)
    info(f"Studio monitor sync done: {done} changed, {skipped} without StashDB ID")


def on_studio_change(stash, cfg, ctx):
    sid = ctx.get("id")
    if not sid:
        return
    st = stash.gql(f"query($id: ID!) {{ findStudio(id: $id) {{ {STUDIO_FIELDS} }} }}", {"id": str(sid)})["findStudio"]
    if not st:
        return
    tag = (cfg.get("blockTagName") or "Block").strip().lower()
    tagged = any(t["name"].strip().lower() == tag for t in st.get("tags") or [])
    c = db()
    mine = {r[0] for r in c.execute("SELECT stashdb_id FROM blocked_studios WHERE studio_id=?", (str(st["id"]),))}
    if not tagged and not mine:
        return                                   # ordinary studio edit - nothing to do
    w = _whisparr(cfg)
    if not w:
        return
    targets = _targets(st, cfg)
    if tagged:
        info(f'Studio tagged "{cfg.get("blockTagName") or "Block"}": {st["name"]}')
        if not targets:
            warn(f"  {st['name']} has no StashDB ID - Whisparr can only exclude studios by StashDB ID")
        for t in targets:
            block(w, c, cfg, *t)
    else:
        info(f"Studio no longer tagged: {st['name']}")
        for t in targets:
            unblock(w, c, cfg, t[0], t[1])
        for sid_ in mine - {t[0] for t in targets}:
            unblock(w, c, cfg, sid_, st["name"])
    c.commit()


def sync_studios(stash, cfg):
    w = _whisparr(cfg)
    if not w:
        return
    tag = (cfg.get("blockTagName") or "Block").strip().lower()
    studios = stash.gql(f"query {{ findStudios(filter: {{per_page: -1}}) {{ studios {{ {STUDIO_FIELDS} }} }} }}")["findStudios"]["studios"]
    c = db()
    want = {}
    for st in studios:
        if any(t["name"].strip().lower() == tag for t in st.get("tags") or []):
            ts = _targets(st, cfg)
            if not ts:
                warn(f"{st['name']} is tagged but has no StashDB ID - can't exclude it in Whisparr")
            for sid, name, stid in ts:
                want[sid] = (name, stid)
    info(f"{len(want)} studios to block (tag '{cfg.get('blockTagName') or 'Block'}')")
    for i, (sid, (name, stid)) in enumerate(want.items(), 1):
        block(w, c, cfg, sid, name, stid)
        progress(i / max(len(want), 1))
    for (sid, name) in list(c.execute("SELECT stashdb_id, name FROM blocked_studios")):
        if sid not in want:
            unblock(w, c, cfg, sid, name)
    c.commit()
    n = c.execute("SELECT COUNT(*) FROM blocked_studios").fetchone()[0]
    info(f"Studio sync done: {n} studios blocked by this plugin")


# ----------------------------------------------------------------------- performer badges
BADGE_CACHE = os.path.join(HERE, "whisparr-performers.json")
BADGE_TTL = 300


def whisparr_performers(stash, cfg, force=False):
    """Map of Stash performer id -> {"m": monitored, "f": StashDB id} for performers in Whisparr."""
    try:
        cached = json.load(open(BADGE_CACHE))
        if not force and time.time() - cached.get("ts", 0) < BADGE_TTL:
            return cached
    except (OSError, ValueError):
        cached = None
    w = _whisparr(cfg)
    wp, ws, ws_names = {}, {}, {}
    if w:
        for p in w.call("GET", "/performer") or []:
            if p.get("foreignId"):
                wp[p["foreignId"]] = bool(p.get("monitored"))
        try:
            for st in w.call("GET", "/studio") or []:
                if st.get("foreignId"):
                    ws[st["foreignId"]] = bool(st.get("monitored"))
                    for nm in [st.get("title")] + list(st.get("aliases") or []):
                        if _norm_studio(nm):
                            ws_names.setdefault(_norm_studio(nm), set()).add(st["foreignId"])
        except Exception as e:  # noqa: BLE001
            _log("w", f"Whisparr studios not read: {e}")
    elif cached:
        return cached
    sp = stash.gql("""query { findPerformers(filter: {per_page: -1})
                      { performers { id stash_ids { endpoint stash_id } } } }""")["findPerformers"]["performers"]
    out, no_id = {}, []
    for p in sp:
        sdb = [x["stash_id"] for x in p.get("stash_ids") or [] if "stashdb.org" in (x.get("endpoint") or "") and x.get("stash_id")]
        if not sdb:
            no_id.append(str(p["id"]))                    # yellow "No StashDB ID" banner
        for sid in sdb:
            if sid in wp:
                out[str(p["id"])] = {"m": wp[sid], "f": sid}
                break
    studios = {}
    ss = stash.gql("""query { findStudios(filter: {per_page: -1})
                      { studios { id name aliases tags { id } stash_ids { endpoint stash_id } } } }""")["findStudios"]["studios"]
    no_id_studios = [str(st["id"]) for st in ss
                     if not any("stashdb.org" in (x.get("endpoint") or "") and x.get("stash_id") for x in st.get("stash_ids") or [])]
    if ws:
        # names used by more than one Stash studio can't be matched by name
        stash_names = {}
        for st in ss:
            for nm in [st.get("name")] + list(st.get("aliases") or []):
                if _norm_studio(nm):
                    stash_names.setdefault(_norm_studio(nm), set()).add(str(st["id"]))
        for st in ss:
            sdb = [x["stash_id"] for x in st.get("stash_ids") or [] if "stashdb.org" in (x.get("endpoint") or "") and x.get("stash_id")]
            hit = next((x for x in sdb if x in ws), None)
            how = "id"
            if not hit and not sdb:
                # no StashDB link in Stash: match Whisparr's studio by name/alias when it's unambiguous
                cands = set()
                for nm in [st.get("name")] + list(st.get("aliases") or []):
                    k = _norm_studio(nm)
                    if k and stash_names.get(k) == {str(st["id"])}:
                        cands |= ws_names.get(k, set())
                if len(cands) == 1:
                    hit, how = cands.pop(), "name"
            if hit:
                studios[str(st["id"])] = {"m": ws[hit], "f": hit}
                if how == "name":
                    studios[str(st["id"])]["n"] = 1
        try:
            tag_monitored_studios(stash, cfg, ss, studios)
        except Exception as e:  # noqa: BLE001
            _log("w", f"Monitor tag on studios failed: {e}")
    data = {"ts": time.time(), "performers": out, "noId": no_id, "studios": studios, "noIdStudios": no_id_studios}
    try:
        tmp = BADGE_CACHE + ".tmp"
        json.dump(data, open(tmp, "w")); os.replace(tmp, BADGE_CACHE)
    except OSError:
        pass
    debug(f"badge data: {sum(1 for v in out.values() if v['m'])} monitored / {len(out)} in Whisparr / {len(no_id)} without StashDB ID; "
          f"studios {sum(1 for v in studios.values() if v['m'])} monitored / {len(studios)} in Whisparr / {len(no_id_studios)} without StashDB ID "
          f"({sum(1 for v in studios.values() if v.get('n'))} matched by name)")
    return data


def _norm_studio(n):
    """'Amateur Boxxx', 'amateurboxxx', 'Amateur-Boxxx' -> 'amateurboxxx'"""
    return re.sub(r"[^0-9a-z]+", "", (n or "").lower())


STUDIO_TAG_BUSY = os.path.join(HERE, ".studio-tag-running")


def _studio_tag_busy():
    try:
        return time.time() - os.path.getmtime(STUDIO_TAG_BUSY) < 600
    except OSError:
        return False


def tag_monitored_studios(stash, cfg, ss, studios):
    """Add the Monitor tag to every Stash studio that is monitored in Whisparr and doesn't have it yet.
    Only adds - never removes (the tag may have been set by hand)."""
    name = _monitor_cfg(cfg)[0]
    want = {k for k, v in studios.items() if v["m"]}
    if not want:
        return 0
    found = stash.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                      {"n": name})["findTags"]["tags"]
    tid = found[0]["id"] if found else stash.gql('mutation($n: String!) { tagCreate(input: {name: $n}) { id } }',
                                                 {"n": name})["tagCreate"]["id"]
    todo = [st for st in ss if str(st["id"]) in want and str(tid) not in {str(t["id"]) for t in st.get("tags") or []}]
    if not todo:
        return 0
    if cfg.get("dryRun"):
        info(f'[dry run] would add the "{name}" tag to {len(todo)} Whisparr-monitored studios')
        return 0
    open(STUDIO_TAG_BUSY, "w").write(str(time.time()))   # the studio hook ignores these tag-only edits
    try:
        for st in todo:
            ids = [str(t["id"]) for t in st.get("tags") or []] + [str(tid)]
            stash.gql('mutation($i: StudioUpdateInput!) { studioUpdate(input: $i) { id } }',
                      {"i": {"id": st["id"], "tag_ids": ids}})
            st.setdefault("tags", []).append({"id": tid})
            debug(f'  "{name}" tag added to studio {st["id"]} {st.get("name")}')
    finally:
        try:
            os.remove(STUDIO_TAG_BUSY)
        except OSError:
            pass
    info(f'"{name}" tag added to {len(todo)} Whisparr-monitored studios')
    return len(todo)


def badge_payload(stash, cfg, data=None):
    data = data if data is not None else whisparr_performers(stash, cfg)
    pub = (cfg.get("whisparrPublicUrl") or "").rstrip("/")
    perf = data.get("performers", {})
    studios = data.get("studios", {})
    if not cfg.get("showUnmonitoredBadge"):
        perf = {k: v for k, v in perf.items() if v["m"]}
        studios = {k: v for k, v in studios.items() if v["m"]}
    no_id = [] if cfg.get("hideNoStashIdBadge") else data.get("noId", [])
    no_id_studios = [] if cfg.get("hideNoStashIdBadge") else data.get("noIdStudios", [])
    return {"publicUrl": pub, "performers": perf, "studios": studios, "noId": no_id, "noIdStudios": no_id_studios, "updated": data.get("ts"),
            "stale": time.time() - (data.get("ts") or 0) >= BADGE_TTL}


def badge_operation(stash, cfg):
    """UI request for the banner data - always fast: a stale cache is answered at once and refreshed
    in a background process (one at a time); only the very first request (no cache) waits."""
    try:
        cached = json.load(open(BADGE_CACHE))
    except (OSError, ValueError):
        cached = None
    if cached is None:
        print(json.dumps({"output": badge_payload(stash, cfg, whisparr_performers(stash, cfg, force=True))}))
        return
    if any(k not in cached for k in ("noId", "studios", "noIdStudios")):
        cached["ts"] = 0                                  # cache from an older version: refresh it
    print(json.dumps({"output": badge_payload(stash, cfg, cached)}))
    sys.stdout.flush()
    if time.time() - (cached.get("ts") or 0) < BADGE_TTL or not hasattr(os, "fork"):
        return
    import fcntl
    lock = open(os.path.join(HERE, "badge-refresh.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return                                            # a refresh is already running
    try:
        if os.fork() > 0:
            os._exit(0)
        os.setsid()
        if os.fork() > 0:
            os._exit(0)
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        whisparr_performers(stash, cfg, force=True)
    except Exception as e:  # noqa: BLE001
        _log("w", f"banner refresh failed: {e}")
    os._exit(0)


def tag_performers(stash, cfg):
    # default: the same tag as "Monitor: tag" (Monitor), so Stash and Whisparr agree on who is monitored
    name = (cfg.get("monitoredTag") or "").strip() or _monitor_cfg(cfg)[0]
    shared = name.lower() == _monitor_cfg(cfg)[0].lower()
    data = whisparr_performers(stash, cfg, force=True)
    want = {k for k, v in data.get("performers", {}).items() if v["m"]}
    tag = stash.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                    {"n": name})["findTags"]["tags"]
    tid = tag[0]["id"] if tag else stash.gql('mutation($n: String!) { tagCreate(input: {name: $n}) { id } }', {"n": name})["tagCreate"]["id"]
    have = {p["id"] for p in stash.gql("""query($t: [ID!]) { findPerformers(performer_filter: {tags: {value: $t, modifier: INCLUDES}},
                      filter: {per_page: -1}) { performers { id } } }""", {"t": [tid]})["findPerformers"]["performers"]}
    add, remove = sorted(want - have), sorted(have - want)
    if shared and remove:
        # the Monitor tag is also your "please monitor" request - never take it away; report instead
        info(f'  {len(remove)} performers have the "{name}" tag but are not monitored in Whisparr yet '
             "(run 'Monitor tagged performers in Whisparr'; performers without a StashDB ID can't be monitored)")
        remove = []
    if add:
        stash.gql('mutation($i: BulkPerformerUpdateInput!) { bulkPerformerUpdate(input: $i) { id } }',
                  {"i": {"ids": add, "tag_ids": {"ids": [tid], "mode": "ADD"}}})
    if remove:
        stash.gql('mutation($i: BulkPerformerUpdateInput!) { bulkPerformerUpdate(input: $i) { id } }',
                  {"i": {"ids": remove, "tag_ids": {"ids": [tid], "mode": "REMOVE"}}})
    info(f'Tag "{name}": {len(want)} monitored performers ({len(add)} added, {len(remove)} removed); '
         f'studios: {sum(1 for v in data.get("studios", {}).values() if v["m"])} monitored in Whisparr (Monitor tag added where missing)')


# ----------------------------------------------------------------------- delete & block
def delete_block(stash, cfg, ids):
    """Block in Whisparr first, then delete in Stash. A scene that can't be blocked is not deleted."""
    w = _whisparr(cfg)
    if not w:
        return {"error": "No Whisparr API key - set it in Settings > Plugins > Whisparr Sync"}
    dry = bool(cfg.get("dryRun"))
    results, to_delete = [], []
    c = db()
    for sid in ids:
        r = {"id": str(sid)}
        try:
            s = stash.gql(f"query($id: ID!) {{ findScene(id: $id) {{ {SCENE_FIELDS} }} }}", {"id": str(sid)})["findScene"]
            if not s:
                r.update(ok=False, msg="not found in Stash"); results.append(r); continue
            remember(c, s)                                   # keeps the map right for the delete hook
            r["title"] = s.get("title") or os.path.basename((s.get("files") or [{}])[0].get("path", "")) or f"scene {sid}"
            sdb = [x["stash_id"] for x in s.get("stash_ids") or [] if "stashdb.org" in x.get("endpoint", "")]
            movie = None
            for x in sdb:
                movie = w.by_stash_id(x)
                if movie:
                    break
            if not movie:
                for f in s.get("files") or []:
                    movie = w.by_path(f["path"])
                    if movie:
                        break
            if movie:
                fid = movie.get("foreignId") or (sdb[0] if sdb else None)
                if dry:
                    r["msg"] = f'DRY RUN: would remove "{movie.get("title")}" from Whisparr + exclusion, then delete'
                else:
                    w.call("DELETE", f'/movie/{movie["id"]}?deleteFiles=false&addImportExclusion=true')
                    if fid and not w.excluded(fid):                  # make sure the exclusion is there
                        w.exclude(fid, movie.get("title"), str(movie.get("itemType") or "scene").lower())
                    r["msg"] = f'removed from Whisparr and blocked ("{movie.get("title")}")'
                info(f'Delete & Block: {r["title"]} - removed from Whisparr (id {movie["id"]}) + exclusion')
            elif sdb:
                if dry:
                    r["msg"] = "DRY RUN: not in Whisparr - would add exclusion, then delete"
                else:
                    w.exclude(sdb[0], r["title"], "scene")
                    r["msg"] = "not in Whisparr - blocked (exclusion added)"
                info(f'Delete & Block: {r["title"]} - not in Whisparr, exclusion {sdb[0]}')
            else:
                r["msg"] = "no StashDB ID and not in Whisparr - nothing to block, deleted only"
                warn(f'Delete & Block: {r["title"]} - no StashDB ID / not in Whisparr, deleted without block')
            r["ok"] = True
            to_delete.append(str(sid))
        except Exception as e:  # noqa: BLE001
            r.update(ok=False, msg=f"NOT deleted - blocking failed: {e}")
            error(f"Delete & Block scene {sid}: {e}")
        results.append(r)
    c.commit()
    if to_delete and not dry:
        try:
            stash.gql("mutation($i: ScenesDestroyInput!) { scenesDestroy(input: $i) }",
                      {"i": {"ids": to_delete, "delete_file": True, "delete_generated": True}})
        except Exception as e:  # noqa: BLE001
            for r in results:
                if r["id"] in to_delete:
                    r.update(ok=False, msg=r.get("msg", "") + f" - but deleting in Stash failed: {e}")
            error(f"Delete & Block: scenesDestroy failed: {e}")
    return {"dryRun": dry, "results": results}


# ----------------------------------------------------------------------- import performers
import re as _re

_GENDER = {"female": "FEMALE", "male": "MALE", "transfemale": "TRANSGENDER_FEMALE", "transgenderfemale": "TRANSGENDER_FEMALE",
           "transmale": "TRANSGENDER_MALE", "transgendermale": "TRANSGENDER_MALE", "intersex": "INTERSEX",
           "nonbinary": "NON_BINARY"}


def _words(v):
    """'middleEastern' / 'MIDDLE_EASTERN' -> 'Middle Eastern'"""
    if v in (None, "", "unknown", "Unknown"):
        return None
    v = _re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(v)).replace("_", " ")
    return " ".join(w.capitalize() for w in v.split())


def _stash_fields(wp):
    """Whisparr performer resource -> Stash PerformerCreate/Update fields (only known values)."""
    f = {}
    f["name"] = (wp.get("fullName") or wp.get("name") or "").strip()
    al = [a for a in wp.get("aliases") or [] if a and a.strip().lower() != f["name"].lower()]
    if al:
        f["alias_list"] = al
    g = _GENDER.get(str(wp.get("gender") or "").replace("_", "").replace(" ", "").lower())
    if g:
        f["gender"] = g
    for src, dst in (("birthDate", "birthdate"), ("deathDate", "death_date")):
        if wp.get(src):
            f[dst] = str(wp[src])[:10]
    for src, dst in (("ethnicity", "ethnicity"), ("eyeColor", "eye_color"), ("hairColor", "hair_color")):
        v = _words(wp.get(src))
        if v:
            f[dst] = v
    if wp.get("country"):
        f["country"] = wp["country"]
    if wp.get("height"):
        f["height_cm"] = int(wp["height"])
    cup, band, waist, hip = (wp.get(k) for k in ("cupSize", "bandSize", "waistSize", "hipSize"))
    if band or cup or waist or hip:
        f["measurements"] = "-".join(x for x in (f"{band or ''}{cup or ''}", str(waist or ""), str(hip or "")) if x) 
    bt = str(wp.get("breastType") or "").lower()
    if bt in ("natural",):
        f["fake_tits"] = "Natural"
    elif bt in ("fake", "augmented"):
        f["fake_tits"] = "Augmented"
    for src, dst in (("tattoos", "tattoos"), ("piercings", "piercings")):
        if wp.get(src):
            f[dst] = "; ".join(t for t in wp[src] if t)
    if wp.get("careerStart"):
        f["career_start"] = str(wp["careerStart"])
    if wp.get("careerEnd"):
        f["career_end"] = str(wp["careerEnd"])
    img = None
    for i in wp.get("images") or []:
        u = i.get("remoteUrl") or i.get("url")
        if u and u.startswith("http"):
            img = u
            if str(i.get("coverType", "")).lower() in ("headshot", "poster"):
                break
    if img:
        f["image"] = img
    return f


SP_FIELDS = ("id name disambiguation alias_list gender birthdate death_date ethnicity country eye_color hair_color "
             "height_cm measurements fake_tits tattoos piercings image_path stash_ids { endpoint stash_id }")


def _fill_empty(sp, fields):
    """Whisparr values for the Stash performer's empty fields (+ missing aliases, image if none)."""
    upd = {}
    for k, v in fields.items():
        if k in ("name", "career_start", "career_end"):
            continue
        if k == "image":
            if "default=true" in (sp.get("image_path") or "") or not sp.get("image_path"):
                upd[k] = v
        elif k == "alias_list":
            have = {a.lower() for a in sp.get("alias_list") or []} | {(sp.get("name") or "").lower()}
            new = [a for a in v if a.lower() not in have]
            if new:
                upd[k] = (sp.get("alias_list") or []) + new
        elif sp.get(k) in (None, "", 0, []):
            upd[k] = v
    return upd


def _link_conflict(sp, fields):
    """Reason not to link this same-name Stash performer to the Whisparr/StashDB one, or None."""
    if not sp:
        return "performer not found"
    other = [x for x in sp.get("stash_ids") or [] if "stashdb.org" in x.get("endpoint", "")]
    if other:
        return "it is already linked to another StashDB performer"
    a, b = (sp.get("birthdate") or "").strip(), (fields.get("birthdate") or "").strip()
    if a and b and a[:min(len(a), len(b))] != b[:min(len(a), len(b))]:
        return f"birthdates differ (Stash {a}, StashDB {b})"
    ga, gb = sp.get("gender"), fields.get("gender")
    if ga and gb and ga != gb:
        return f"genders differ (Stash {ga}, StashDB {gb})"
    if (sp.get("disambiguation") or "").strip():
        return f"it has a disambiguation ({sp['disambiguation']})"
    return None


def import_performers(stash, cfg):
    w = _whisparr(cfg)
    if not w:
        return
    dry = bool(cfg.get("dryRun"))
    boxes = stash.gql("query { configuration { general { stashBoxes { endpoint name } } } }")["configuration"]["general"]["stashBoxes"]
    ep = next((b["endpoint"] for b in boxes if "stashdb.org" in b["endpoint"]), "https://stashdb.org/graphql")
    monitored = [p for p in (w.call("GET", "/performer") or []) if p.get("monitored") and p.get("foreignId")]
    info(f"Import: {len(monitored)} performers monitored in Whisparr{' (DRY RUN)' if dry else ''}")
    linked = {}
    for p in stash.gql(f"""query {{ findPerformers(performer_filter: {{stash_id_endpoint: {{endpoint: "{ep}", modifier: NOT_NULL}}}},
                         filter: {{per_page: -1}}) {{ performers {{ {SP_FIELDS} }} }} }}""")["findPerformers"]["performers"]:
        for x in p.get("stash_ids") or []:
            if x["endpoint"] == ep:
                linked[x["stash_id"]] = p
    created = updated = same = check = links = 0
    for i, wp in enumerate(monitored, 1):
        progress(i / len(monitored))
        fields = _stash_fields(wp)
        name = fields.get("name")
        if not name:
            continue
        sp = linked.get(wp["foreignId"])
        try:
            if sp:
                upd = _fill_empty(sp, fields)
                if not upd:
                    same += 1
                    continue
                if not dry:
                    stash.gql("mutation($i: PerformerUpdateInput!) { performerUpdate(input: $i) { id } }",
                              {"i": {"id": sp["id"], **upd}})
                info(f'  {"would update" if dry else "UPDATED"} {sp["name"]}: {", ".join(sorted(upd))}')
                updated += 1
                continue
            # not linked: is there a same-named Stash performer without a StashDB link?
            same_name = stash.gql("""query($n: String!) { findPerformers(performer_filter: {name: {value: $n, modifier: EQUALS}},
                                     filter: {per_page: 5}) { performers { id name disambiguation stash_ids { endpoint stash_id } } } }""",
                                  {"n": name})["findPerformers"]["performers"]
            unlinked = [p for p in same_name if not any(x["endpoint"] == ep for x in p.get("stash_ids") or [])]
            if unlinked:
                url = f"{ep.replace('/graphql', '')}/performers/{wp['foreignId']}"
                why = None
                if cfg.get("noAutoLink"):
                    why = "automatic linking is off"
                elif len(unlinked) > 1:
                    why = f"{len(unlinked)} unlinked Stash performers have this name (ids {', '.join(p['id'] for p in unlinked)})"
                else:
                    cand = stash.gql(f"query($id: ID!) {{ findPerformer(id: $id) {{ {SP_FIELDS} }} }}",
                                     {"id": unlinked[0]["id"]})["findPerformer"]
                    why = _link_conflict(cand, fields)
                if why:
                    warn(f"  CHECK {name}: Stash performer id {unlinked[0]['id']} has the same name but no StashDB link - "
                         f"{why}; link it by hand ({url}), not creating a duplicate")
                    check += 1
                    continue
                # exactly one same-name performer, nothing contradicts: link it to StashDB + fill its empty fields
                upd = _fill_empty(cand, fields)
                upd["stash_ids"] = [{"endpoint": x["endpoint"], "stash_id": x["stash_id"]} for x in cand.get("stash_ids") or []] \
                    + [{"endpoint": ep, "stash_id": wp["foreignId"]}]
                if not dry:
                    stash.gql("mutation($i: PerformerUpdateInput!) { performerUpdate(input: $i) { id } }",
                              {"i": {"id": cand["id"], **upd}})
                    linked[wp["foreignId"]] = cand
                extra = sorted(k for k in upd if k != "stash_ids")
                info(f'  {"would link" if dry else "LINKED"} {name} (Stash id {cand["id"]}) to StashDB {wp["foreignId"]}'
                     + (f' + filled {", ".join(extra)}' if extra else ""))
                links += 1
                continue
            new = {k: v for k, v in fields.items()}
            new["stash_ids"] = [{"endpoint": ep, "stash_id": wp["foreignId"]}]
            if same_name:     # a namesake already exists (linked to someone else): needs a disambiguation
                new["disambiguation"] = f"StashDB {wp['foreignId'][:8]}"
            if dry:
                info(f"  would create {name}")
            else:
                try:
                    stash.gql("mutation($i: PerformerCreateInput!) { performerCreate(input: $i) { id } }", {"i": new})
                except RuntimeError as e:
                    if "career_start" in str(e) or "career_end" in str(e):     # older Stash
                        cs, ce = new.pop("career_start", ""), new.pop("career_end", "")
                        if cs or ce:
                            new["career_length"] = f"{cs} - {ce}".strip()
                        stash.gql("mutation($i: PerformerCreateInput!) { performerCreate(input: $i) { id } }", {"i": new})
                    else:
                        raise
                info(f"  CREATED {name}")
            created += 1
        except RuntimeError as e:
            error(f"  {name}: {e}")
    info(f"Import done: {created} {'to create' if dry else 'created'}, {updated} {'to update' if dry else 'updated'}, "
         f"{links} {'to link' if dry else 'linked'} to StashDB, {same} already complete, {check} need a manual link")
    if not dry:
        whisparr_performers(stash, cfg, force=True)          # refresh the banner data
        tag_performers(stash, cfg)


# ----------------------------------------------------------------------- performers tagged "Monitor"
PERF_FIELDS = "id name disambiguation tags { name } stash_ids { endpoint stash_id }"
MONITOR_DEFAULTS = {"tag": "Monitor", "profile": "HD - 1080p/4K", "root": "/data/media/whisparr/performers",
                    "studio_root": "/data/media/whisparr/studios"}


def _monitor_cfg(cfg):
    return ((cfg.get("monitorTagName") or MONITOR_DEFAULTS["tag"]).strip(),
            (cfg.get("monitorQualityProfile") or MONITOR_DEFAULTS["profile"]).strip(),
            (cfg.get("monitorRootFolder") or MONITOR_DEFAULTS["root"]).strip().rstrip("/"),
            not cfg.get("monitorNoSearch"))


def _perf_db():
    c = db()
    c.execute("""CREATE TABLE IF NOT EXISTS monitored_performers (
                   stashdb_id TEXT PRIMARY KEY, performer_id TEXT, name TEXT, whisparr_id INTEGER, created TEXT)""")
    return c


class MonitorTarget:
    """Resolves the quality profile / root folder once per run."""
    def __init__(self, w, cfg, root=None):
        self.w = w
        self.tag, pname, self.root, self.search = _monitor_cfg(cfg)
        if root:
            self.root = root.strip().rstrip("/")
        profiles = w.call("GET", "/qualityprofile") or []
        key = lambda n: _re.sub(r"\s+", "", n).lower()       # "HD - 1080p / 4K" == "HD - 1080p/4K"  # noqa: E731
        hit = next((p for p in profiles if key(p["name"]) == key(pname)), None)
        if not hit:
            raise RuntimeError(f'Whisparr has no quality profile "{pname}" (has: '
                               + ", ".join(p["name"] for p in profiles) + ") - fix 'Monitor: quality profile'")
        self.profile_id, self.profile = hit["id"], hit["name"]
        roots = [r["path"].rstrip("/") for r in w.call("GET", "/rootfolder") or []]
        if self.root not in roots:
            raise RuntimeError(f'"{self.root}" is not a Whisparr root folder (has: {", ".join(roots) or "none"}) - '
                               "add it in Whisparr > Settings > Media Management > Root Folders")


def _apply_monitor(res, t):
    res.update({"monitored": True,                 # "Monitor Scene"
                "whisparrMonitorNewItems": True,   # "Monitor New Items"
                "searchOnAdd": t.search,           # "Search on Add"
                "qualityProfileId": t.profile_id,
                "rootFolderPath": t.root})
    if str(res.get("visibility") or "").lower() == "hidden":
        res["visibility"] = "visible" if res["visibility"].islower() else "Visible"
    return res


def monitor_performer(w, c, t, sid, name, performer_id):
    """Monitor one StashDB performer in Whisparr (add it if missing). -> True if something changed."""
    try:
        cur = w.call("GET", "/performer/" + urllib.parse.quote(sid))
    except RuntimeError as e:
        if "HTTP 404" not in str(e):
            raise
        cur = None
    settings = f'profile "{t.profile}", root {t.root}, new items on, search on add {"on" if t.search else "off"}'
    if cur and cur.get("id"):
        same = (cur.get("monitored") and cur.get("whisparrMonitorNewItems") and cur.get("searchOnAdd") == t.search
                and cur.get("qualityProfileId") == t.profile_id
                and (cur.get("rootFolderPath") or "").rstrip("/") == t.root
                and str(cur.get("visibility") or "visible").lower() != "hidden")
        if same or cur.get("monitored"):
            # already monitored: keep that performer's own Whisparr settings (the tag task tags every
            # Whisparr-monitored performer with Monitor - that must not rewrite their profile/root folder)
            debug(f"{name}: already monitored in Whisparr - left as is")
            wid, changed = cur["id"], False
        elif w.dry:
            info(f"  DRY RUN would monitor {name} in Whisparr ({settings})"); return False
        else:
            w.call("PUT", f'/performer/{cur["id"]}', _apply_monitor(cur, t))
            w.call("POST", "/command", {"name": "RefreshPerformers", "performerIds": [cur["id"]]})
            info(f"  MONITORED in Whisparr: {name} ({settings}) - refreshing to pick up scenes")
            wid, changed = cur["id"], True
    else:
        if w.dry:
            info(f"  DRY RUN would add + monitor {name} in Whisparr ({settings})"); return False
        body = _apply_monitor({"foreignId": sid, "fullName": name, "name": name, "moviesMonitored": False,
                               "tags": []}, t)
        res = w.call("POST", "/performer", body) or {}
        wid = res.get("id")
        if not wid:
            res = w.call("GET", "/performer/" + urllib.parse.quote(sid)) or {}
            wid = res.get("id")
        if wid:
            w.call("POST", "/command", {"name": "RefreshPerformers", "performerIds": [wid]})
        info(f"  ADDED + MONITORED in Whisparr: {name} ({settings})")
        changed = True
    # remember only performers this plugin switched on (so untagging never unmonitors one you monitored yourself)
    if changed or c.execute("SELECT 1 FROM monitored_performers WHERE stashdb_id=?", (sid,)).fetchone():
        c.execute("INSERT OR REPLACE INTO monitored_performers VALUES (?,?,?,?,?)",
                  (sid, str(performer_id), name, wid, datetime.now().isoformat()))
        c.commit()
    return changed


def unmonitor_performer(w, c, sid, name):
    row = c.execute("SELECT whisparr_id FROM monitored_performers WHERE stashdb_id=?", (sid,)).fetchone()
    if not row:
        return False
    try:
        cur = w.call("GET", "/performer/" + urllib.parse.quote(sid))
    except RuntimeError:
        cur = None
    if cur and cur.get("monitored"):
        if w.dry:
            info(f"  DRY RUN would unmonitor {name} in Whisparr"); return False
        cur["monitored"] = False
        w.call("PUT", f'/performer/{cur["id"]}', cur)
        info(f"  UNMONITORED in Whisparr: {name} (tag removed; its scenes are left as they are)")
    if not w.dry:
        c.execute("DELETE FROM monitored_performers WHERE stashdb_id=?", (sid,)); c.commit()
    return True


def _drop_badge_cache():
    """Mark the banner data stale (not deleted): the UI keeps showing the old banners at once while
    the next request refreshes it in the background."""
    try:
        d = json.load(open(BADGE_CACHE))
        d["ts"] = 0
        tmp = BADGE_CACHE + ".tmp"
        json.dump(d, open(tmp, "w")); os.replace(tmp, BADGE_CACHE)
    except (OSError, ValueError):
        pass


def on_performer_change(stash, cfg, ctx):
    pid = ctx.get("id")
    if not pid:
        return
    p = stash.gql(f"query($id: ID!) {{ findPerformer(id: $id) {{ {PERF_FIELDS} }} }}", {"id": str(pid)})["findPerformer"]
    if not p:
        return
    tag = _monitor_cfg(cfg)[0].lower()
    tagged = any(t["name"].strip().lower() == tag for t in p.get("tags") or [])
    sids = _sdb(p)
    c = _perf_db()
    mine = [r[0] for r in c.execute("SELECT stashdb_id FROM monitored_performers WHERE performer_id=?", (str(p["id"]),))]
    if not tagged and not (mine and cfg.get("unmonitorOnUntag")):
        return                                   # ordinary performer edit
    w = _whisparr(cfg)
    if not w:
        return
    if tagged:
        info(f'Performer tagged "{_monitor_cfg(cfg)[0]}": {p["name"]}')
        if not sids:
            warn(f"  {p['name']} has no StashDB ID - Whisparr adds performers by StashDB ID. "
                 "Link the performer to StashDB (Tagger / Edit > StashDB), then save it again")
            return
        t = MonitorTarget(w, cfg)
        changed = False
        for sid in sids:
            changed |= monitor_performer(w, c, t, sid, p["name"], p["id"])
    else:
        info(f'Performer no longer tagged "{_monitor_cfg(cfg)[0]}": {p["name"]}')
        changed = any([unmonitor_performer(w, c, sid, p["name"]) for sid in mine])
    if changed:
        _drop_badge_cache()


def monitor_tagged(stash, cfg):
    """Task: monitor every performer carrying the Monitor tag."""
    w = _whisparr(cfg)
    if not w:
        return
    tag_name = _monitor_cfg(cfg)[0]
    tags = stash.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                     {"n": tag_name})["findTags"]["tags"]
    if not tags:
        info(f'No Stash tag "{tag_name}" yet - create it and tag performers to monitor them'); return
    q = (f'query($t: [ID!]) {{ findPerformers(performer_filter: {{tags: {{value: $t, modifier: INCLUDES}}}}, '
         f'filter: {{per_page: -1}}) {{ performers {{ {PERF_FIELDS} }} }} }}')
    perfs = stash.gql(q, {"t": [tags[0]["id"]]})["findPerformers"]["performers"]
    t = MonitorTarget(w, cfg)
    info(f'{len(perfs)} performers tagged "{tag_name}" -> Whisparr profile "{t.profile}", root {t.root}'
         f'{" (DRY RUN)" if w.dry else ""}')
    c = _perf_db()
    done = skipped = 0
    for i, p in enumerate(perfs, 1):
        progress(i / max(len(perfs), 1))
        sids = _sdb(p)
        if not sids:
            warn(f"  {p['name']}: no StashDB ID - skipped"); skipped += 1; continue
        try:
            for sid in sids:
                done += monitor_performer(w, c, t, sid, p["name"], p["id"])
        except RuntimeError as e:
            warn(f"  {p['name']}: {e}")
        time.sleep(0.3)
    if cfg.get("unmonitorOnUntag"):
        tagged_ids = {str(p["id"]) for p in perfs}
        for sid, perf_id, name in list(c.execute("SELECT stashdb_id, performer_id, name FROM monitored_performers")):
            if perf_id not in tagged_ids:
                unmonitor_performer(w, c, sid, name)
    info(f"Monitor sync done: {done} changed, {skipped} without StashDB ID")
    try:
        monitor_tagged_studios(stash, cfg, w)
    except RuntimeError as e:
        warn(f"Studios: {e}")
    _drop_badge_cache()


# ----------------------------------------------------------------------- scenes tagged "Delete"
def _delete_tag(cfg):
    return (cfg.get("deleteTagName") or "Delete").strip()


def _serialized(fn):
    """Run one Delete-tag job at a time (bulk tagging starts one hook process per scene)."""
    import fcntl
    with open(os.path.join(HERE, "delete-tag.lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        return fn()


def _report_delete(res, label):
    if res.get("error"):
        error(f"{label}: {res['error']}"); return
    for r in res.get("results") or []:
        (info if r.get("ok") else error)(f'{label}: {r.get("title") or "scene " + r["id"]} - {r.get("msg")}')


def on_scene_delete_tag(stash, cfg, scene_id):
    if cfg.get("deleteTagOff"):
        return
    info(f'Scene {scene_id} tagged "{_delete_tag(cfg)}" - blocking in Whisparr, then deleting it with its file'
         + (" (DRY RUN)" if cfg.get("dryRun") else ""))
    _report_delete(_serialized(lambda: delete_block(stash, cfg, [str(scene_id)])), "Delete tag")
    _drop_badge_cache()


def delete_tagged(stash, cfg):
    """Task: block + delete every scene that has the Delete tag."""
    if cfg.get("deleteTagOff"):
        info("Delete tag is switched off (setting) - nothing done"); return
    name = _delete_tag(cfg)
    tags = stash.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                     {"n": name})["findTags"]["tags"]
    if not tags:
        info(f'No Stash tag "{name}" - nothing to delete'); return
    ids = [s["id"] for s in stash.gql("""query($t: [ID!]) { findScenes(scene_filter: {tags: {value: $t, modifier: INCLUDES}},
                     filter: {per_page: -1}) { scenes { id } } }""", {"t": [tags[0]["id"]]})["findScenes"]["scenes"]]
    info(f'{len(ids)} scenes tagged "{name}"{" (DRY RUN)" if cfg.get("dryRun") else ""}')
    for i in range(0, len(ids), 25):
        progress(i / max(len(ids), 1))
        _report_delete(_serialized(lambda: delete_block(stash, cfg, ids[i:i + 25])), "Delete tag")
    info(f'Delete tag done: {len(ids)} scenes processed')


# ----------------------------------------------------------------------- Stash tags -> Whisparr tag exclusions
# Whisparr excludes scenes that carry an excluded tag; tag exclusions are keyed by the StashDB tag ID
# (type "tag"). Whisparr is the source of truth; Stash shows it with a marker parent tag
# ("Whisparr Exclude"), a red label on tag cards and an Exclude / Remove button on the tag page.
TAGX_CACHE = os.path.join(HERE, "tag-exclusions.json")
TAGX_TTL = 300
TAGX_BUSY = os.path.join(HERE, ".tag-sync-running")
TAG_FIELDS = "id name aliases stash_ids { endpoint stash_id } parents { id name }"


def _tagx_cfg(cfg):
    return ((cfg.get("tagExcludeParent") or "Whisparr Exclude").strip(), not cfg.get("tagExcludeNoMarker"))


def _tag_db():
    c = db()
    c.execute("CREATE TABLE IF NOT EXISTS marked_tags (tag_id TEXT PRIMARY KEY, stashdb_id TEXT, name TEXT, created TEXT)")
    return c


def _norm_name(n):
    return " ".join(str(n or "").lower().split())


def _stashbox(stash):
    boxes = stash.gql("query { configuration { general { stashBoxes { endpoint api_key name } } } }")["configuration"]["general"]["stashBoxes"]
    return next((b for b in boxes if "stashdb.org" in b["endpoint"]), None)


def _stashdb_tag(box, name):
    """StashDB tag {id, name} for a name or alias, or None."""
    if not box or not box.get("api_key"):
        return None
    req = urllib.request.Request(box["endpoint"], data=json.dumps({
        "query": "query($n: String!) { findTagOrAlias(name: $n) { id name } }", "variables": {"n": name}}).encode(),
        headers={"Content-Type": "application/json", "ApiKey": box["api_key"]})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return (json.load(r).get("data") or {}).get("findTagOrAlias")
    except Exception as e:  # noqa: BLE001
        warn(f"  StashDB lookup for tag '{name}' failed: {e}")
        return None


def _whisparr_tag_exclusions(w):
    try:
        rows = w.call("GET", "/exclusions?type=tag") or []
    except RuntimeError:
        rows = w.call("GET", "/exclusions") or []
    return [e for e in rows if str(e.get("type", "")).lower() == "tag"]


def _all_tags(stash):
    return stash.gql(f"query {{ findTags(filter: {{per_page: -1}}) {{ tags {{ {TAG_FIELDS} }} }} }}")["findTags"]["tags"]


def _tag_sdb(t):
    return next((x["stash_id"] for x in t.get("stash_ids") or [] if "stashdb.org" in x.get("endpoint", "")), None)


def _marker_id(stash, name, create):
    r = stash.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                  {"n": name})["findTags"]["tags"]
    if r:
        return r[0]["id"]
    if not create:
        return None
    return stash.gql('mutation($i: TagCreateInput!) { tagCreate(input: $i) { id } }',
                     {"i": {"name": name, "description": "Tags under this one are on Whisparr's exclusion list "
                            "(scenes with them are never added/downloaded). Managed by the Whisparr Sync plugin."}})["tagCreate"]["id"]


def _set_marker(stash, tag, marker_id, on):
    parents = [p["id"] for p in tag.get("parents") or []]
    if on and marker_id not in parents:
        parents.append(marker_id)
    elif not on and marker_id in parents:
        parents.remove(marker_id)
    else:
        return False
    stash.gql("mutation($i: TagUpdateInput!) { tagUpdate(input: $i) { id } }", {"i": {"id": tag["id"], "parent_ids": parents}})
    return True


class _Busy:
    """While a task or the UI changes marker parents, the tag hook stays out of the way (re-entrant)."""
    depth = 0

    def __enter__(self):
        _Busy.depth += 1
        open(TAGX_BUSY, "w").write(str(time.time()))

    def __exit__(self, *a):
        _Busy.depth -= 1
        if _Busy.depth == 0:
            try:
                os.remove(TAGX_BUSY)
            except OSError:
                pass


def _busy():
    try:
        return time.time() - os.path.getmtime(TAGX_BUSY) < 900
    except OSError:
        return False


def tag_exclusion_state(stash, cfg, force=False):
    """{tags: {stash tag id: {x: excluded, e: exclusion id, f: StashDB id}}, unmatched: [...], marker}"""
    if not force:
        try:
            if time.time() - os.path.getmtime(TAGX_CACHE) < TAGX_TTL:
                return json.load(open(TAGX_CACHE))
        except (OSError, ValueError):
            pass
    w = _whisparr(cfg)
    if not w:
        return {"error": "No Whisparr API key - set it in Settings > Plugins > Whisparr Sync"}
    ex = _whisparr_tag_exclusions(w)
    by_id = {e["foreignId"]: e for e in ex if e.get("foreignId")}
    by_name = {_norm_name(e.get("movieTitle")): e for e in ex}
    out, used = {}, set()
    for t in _all_tags(stash):
        sid = _tag_sdb(t)
        e = by_id.get(sid) if sid else None
        if not e:
            for n in [t["name"]] + list(t.get("aliases") or []):
                e = by_name.get(_norm_name(n))
                if e:
                    break
        out[str(t["id"])] = {"x": bool(e), "e": (e or {}).get("id"), "f": sid or (e or {}).get("foreignId")}
        if e:
            used.add(e["id"])
    data = {"tags": out, "count": len(ex), "marker": _tagx_cfg(cfg)[0],
            "unmatched": sorted((e.get("movieTitle") or e.get("foreignId")) for e in ex if e["id"] not in used)}
    try:
        json.dump(data, open(TAGX_CACHE, "w"))
    except OSError:
        pass
    return data


def _drop_tagx_cache():
    try:
        os.remove(TAGX_CACHE)
    except OSError:
        pass


def set_tag_exclusion(stash, cfg, tag_id, exclude, w=None, box=None, quiet=False):
    """Exclude / un-exclude one Stash tag in Whisparr (+ marker parent). -> (ok, message)"""
    w = w or _whisparr(cfg)
    if not w:
        return False, "No Whisparr API key - set it in Settings > Plugins > Whisparr Sync"
    t = stash.gql(f"query($id: ID!) {{ findTag(id: $id) {{ {TAG_FIELDS} }} }}", {"id": str(tag_id)})["findTag"]
    if not t:
        return False, f"tag {tag_id} not found"
    marker, use_marker = _tagx_cfg(cfg)
    sid = _tag_sdb(t)
    if exclude and not sid:
        hit = _stashdb_tag(box if box is not None else _stashbox(stash), t["name"])
        if not hit:
            return False, (f'"{t["name"]}" has no StashDB ID and StashDB has no tag or alias with that name - '
                           "Whisparr can only exclude StashDB tags. Link it with the Tag Tagger first.")
        sid = hit["id"]
        ep = ((box if box is not None else _stashbox(stash)) or {}).get("endpoint") or "https://stashdb.org/graphql"
        if not w.dry:
            try:
                ids = [{"endpoint": x["endpoint"], "stash_id": x["stash_id"]} for x in t.get("stash_ids") or []]
                ids.append({"endpoint": ep, "stash_id": sid})
                stash.gql("mutation($i: TagUpdateInput!) { tagUpdate(input: $i) { id } }", {"i": {"id": t["id"], "stash_ids": ids}})
            except RuntimeError as e:
                debug(f"could not save the StashDB ID on tag {t['name']}: {e}")
        info(f'  {t["name"]}: StashDB tag "{hit["name"]}" ({sid})')
    existing = [e for e in _whisparr_tag_exclusions(w)
                if (sid and e.get("foreignId") == sid) or _norm_name(e.get("movieTitle")) == _norm_name(t["name"])]
    c = _tag_db()
    if exclude:
        if existing:
            msg = f'"{t["name"]}" is already excluded in Whisparr'
        else:
            w.add_exclusion(sid, t["name"], "tag")
            msg = f'{"DRY RUN: would exclude" if w.dry else "Excluded"} "{t["name"]}" in Whisparr'
    else:
        if not existing:
            msg = f'"{t["name"]}" is not on Whisparr\'s exclusion list'
        else:
            for e in existing:
                w.delete_exclusion(e["id"], t["name"])
            msg = f'{"DRY RUN: would remove" if w.dry else "Removed"} "{t["name"]}" from Whisparr\'s exclusions'
    if not w.dry:
        if use_marker:
            mid = _marker_id(stash, marker, create=exclude)
            if mid:
                with _Busy():
                    _set_marker(stash, t, mid, exclude)
        if exclude:
            c.execute("INSERT OR REPLACE INTO marked_tags VALUES (?,?,?,?)", (str(t["id"]), sid, t["name"], datetime.now().isoformat()))
        else:
            c.execute("DELETE FROM marked_tags WHERE tag_id=?", (str(t["id"]),))
        c.commit()
        _drop_tagx_cache()
    if not quiet:
        info(msg)
    return True, msg



def bulk_tag_exclusion(stash, cfg, tag_ids, exclude):
    """Operation for the bulk buttons (tag list / scene page): one Whisparr + StashDB connection for all."""
    w = _whisparr(cfg)
    if not w:
        return {"error": "No Whisparr API key - set it in Settings > Plugins > Whisparr Sync"}
    box = _stashbox(stash) if exclude else None
    results = []
    with _Busy():
        for tid in tag_ids:
            try:
                good, msg = set_tag_exclusion(stash, cfg, tid, exclude, w=w, box=box)
            except Exception as e:  # noqa: BLE001
                good, msg = False, f"tag {tid}: {e}"
                error(msg)
            results.append({"id": str(tid), "ok": good, "msg": msg})
    _drop_tagx_cache()
    return {"dryRun": w.dry, "results": results, "state": tag_exclusion_state(stash, cfg, force=True)}


def on_tag_change(stash, cfg, ctx):
    """Hook: the marker parent tag was added to / removed from a tag."""
    if _busy() or not _tagx_cfg(cfg)[1]:
        return
    marker = _tagx_cfg(cfg)[0]
    state = tag_in_hook(stash, dict(ctx, input={"tag_ids": (ctx.get("input") or {}).get("parent_ids")}), marker)
    tid = str(ctx.get("id"))
    c = _tag_db()
    was = c.execute("SELECT 1 FROM marked_tags WHERE tag_id=?", (tid,)).fetchone()
    if state == "added" and not was:
        info(f'Tag {tid} put under "{marker}" - excluding it in Whisparr')
        set_tag_exclusion(stash, cfg, tid, True)
    elif state in ("removed", "absent") and was and not cfg.get("tagKeepOnUnmark"):
        info(f'Tag {tid} taken out of "{marker}" - removing its Whisparr exclusion')
        set_tag_exclusion(stash, cfg, tid, False)


def read_tag_exclusions(stash, cfg):
    """Task: read Whisparr's tag exclusions and mirror them in Stash (marker parent)."""
    data = tag_exclusion_state(stash, cfg, force=True)
    if data.get("error"):
        error(data["error"]); return
    marker, use_marker = _tagx_cfg(cfg)
    ex = [k for k, v in data["tags"].items() if v["x"]]
    info(f"Whisparr has {data['count']} tag exclusions; {len(ex)} match a Stash tag, {len(data['unmatched'])} don't")
    if data["unmatched"]:
        info("  not in Stash: " + ", ".join(data["unmatched"][:60]) + (" ..." if len(data["unmatched"]) > 60 else ""))
    if not use_marker:
        return
    dry = bool(cfg.get("dryRun"))
    mid = _marker_id(stash, marker, create=not dry)
    tags = {str(t["id"]): t for t in _all_tags(stash)}
    c = _tag_db()
    added = removed = 0
    with _Busy():
        for i, tid in enumerate(ex, 1):
            progress(i / max(len(ex), 1))
            t = tags.get(tid)
            if t and not dry and _set_marker(stash, t, mid, True):
                added += 1
            if not dry:
                c.execute("INSERT OR REPLACE INTO marked_tags VALUES (?,?,?,?)", (tid, data["tags"][tid]["f"], t["name"] if t else "", datetime.now().isoformat()))
        # marker on tags Whisparr doesn't exclude (any more): take it off
        for tid, t in tags.items():
            if mid and any(p["id"] == mid for p in t.get("parents") or []) and not data["tags"].get(tid, {}).get("x"):
                if not dry and _set_marker(stash, t, mid, False):
                    removed += 1
                    c.execute("DELETE FROM marked_tags WHERE tag_id=?", (tid,))
    c.commit()
    info(f'Read done: "{marker}" {"would be " if dry else ""}added to {added} tags, removed from {removed}'
         + (" (DRY RUN)" if dry else ""))


def push_tag_exclusions(stash, cfg):
    """Task: every tag under the marker -> Whisparr exclusion (StashDB lookup for tags without an ID)."""
    marker, _ = _tagx_cfg(cfg)
    mid = _marker_id(stash, marker, create=False)
    if not mid:
        info(f'No tag "{marker}" in Stash - put tags under it (or use the button on a tag page) first'); return
    q = ('query($t: [ID!]) { findTags(tag_filter: {parents: {value: $t, modifier: INCLUDES}}, filter: {per_page: -1}) '
         '{ tags { id name } } }')
    tags = stash.gql(q, {"t": [mid]})["findTags"]["tags"]
    w = _whisparr(cfg)
    if not w:
        return
    box = _stashbox(stash)
    info(f'{len(tags)} tags under "{marker}"{" (DRY RUN)" if w.dry else ""}')
    ok = fail = 0
    with _Busy():
        for i, t in enumerate(tags, 1):
            progress(i / max(len(tags), 1))
            good, msg = set_tag_exclusion(stash, cfg, t["id"], True, w=w, box=box, quiet=True)
            (info if good else warn)("  " + msg)
            ok += good; fail += not good
    _drop_tagx_cache()
    info(f"Push done: {ok} excluded / already excluded, {fail} could not be excluded")


# ----------------------------------------------------------------------- main
MAP_FIELDS = {"stash_ids", "files", "file_ids", "primary_file_id", "title"}


def tag_in_hook(stash, ctx, name, untag_matters=False):
    """Look at a hook's input for tag `name`: 'added' = in tag_ids (set/add), 'removed' = bulk remove
    of it, 'absent' = tag_ids given without it, None = can't tell (no tag_ids / lookup failed)."""
    inp = ctx.get("input") or {}
    raw = inp.get("tag_ids")
    if raw is None:
        return None
    mode = "SET"
    if isinstance(raw, dict):
        mode, raw = (raw.get("mode") or "SET").upper(), raw.get("ids") or []
    ids = {str(x) for x in raw or []}
    try:
        tags = stash.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                         {"n": name})["findTags"]["tags"]
    except Exception:  # noqa: BLE001
        return None
    if not tags:
        return "absent" if not untag_matters else None
    tid = str(tags[0]["id"])
    if tid in ids:
        return "removed" if mode == "REMOVE" else "added"
    if mode == "ADD":                                     # bulk add of other tags: this tag unchanged
        return "absent"
    return "absent" if not untag_matters else None


def monitor_tag_in_hook(stash, ctx):
    try:
        cfg = stash.settings()
    except Exception:  # noqa: BLE001
        return None
    return tag_in_hook(stash, ctx, _monitor_cfg(cfg)[0], bool(cfg.get("unmonitorOnUntag")))


def detach():
    """Hooks run inside Stash's request: Stash (and Stashboard's MatchScene call) waits until
    every hook process exits. Answer Stash at once and do the work in a background process.
    Output then goes only to logs/whisparr-sync-YYYY-MM.log."""
    if os.environ.get("WHISPARR_SYNC_FOREGROUND") or not hasattr(os, "fork"):
        return
    try:
        if os.fork() > 0:
            sys.stdout.write(json.dumps({"output": "queued"}) + "\n")
            sys.stdout.flush()
            os._exit(0)
        os.setsid()
        if os.fork() > 0:
            os._exit(0)
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
    except OSError:
        pass


def main():
    data = json.loads(sys.stdin.read() or "{}")
    stash = Stash(data.get("server_connection") or {})
    args = data.get("args") or {}
    ctx = args.get("hookContext")
    if ctx:
        t = ctx.get("type", "")
        fields = set(ctx.get("inputFields") or [])
        if t in ("Scene.Create.Post", "Scene.Update.Post") and (not fields or "tag_ids" in fields):
            cfg0 = stash.settings()
            if not cfg0.get("deleteTagOff") and tag_in_hook(stash, ctx, _delete_tag(cfg0)) == "added":
                ctx["_delete"] = True                    # handled below, in the background
        # scene edits that don't touch StashDB IDs / files / title: nothing to remember
        if t == "Scene.Update.Post" and fields and not fields & MAP_FIELDS and not ctx.get("_delete"):
            print(json.dumps({"output": "skipped"}))
            return
        if t == "Studio.Update.Post" and fields and fields <= {"id", "tag_ids"} and _studio_tag_busy():
            print(json.dumps({"output": "skipped"}))          # Monitor tag added by tag_monitored_studios
            return
        if t == "Studio.Update.Post" and fields and not fields & {"tag_ids", "stash_ids", "name", "parent_id"}:
            print(json.dumps({"output": "skipped"}))
            return
        if t == "Performer.Update.Post" and fields and not fields & {"tag_ids", "stash_ids"}:
            print(json.dumps({"output": "skipped"}))
            return
        if t in ("Tag.Create.Post", "Tag.Update.Post"):
            if _busy() or (fields and "parent_ids" not in fields):
                print(json.dumps({"output": "skipped"}))       # our own marker change, or not a parent change
                return
        if t in ("Studio.Create.Post", "Studio.Update.Post") and monitor_tag_in_hook(stash, ctx) == "added":
            info(f"Monitor tag set on studio {ctx.get('id')} - updating Whisparr")
            ctx["_foreground"] = True                  # result shows in the Stash log right away
        if t in ("Performer.Create.Post", "Performer.Update.Post"):
            state = monitor_tag_in_hook(stash, ctx)
            if state == "added":
                # Monitor tag just set: run right away in the foreground (1-2 s) so the result -
                # or a problem like a wrong profile name - shows up in the Stash log
                info(f"Monitor tag set on performer {ctx.get('id')} - updating Whisparr")
                ctx["_foreground"] = True
            elif state == "absent":
                print(json.dumps({"output": "skipped"}))      # tags changed, but not the Monitor tag
                return
        if not ctx.get("_foreground"):
            detach()
    try:
        if ctx:
            t = ctx.get("type", "")
            if t == "Scene.Destroy.Post":
                on_destroy(stash, stash.settings(), ctx)
            elif t in ("Scene.Create.Post", "Scene.Update.Post"):
                if ctx.get("_delete"):
                    on_scene_delete_tag(stash, stash.settings(), ctx.get("id"))
                else:
                    on_change(stash, ctx)
            elif t in ("Studio.Create.Post", "Studio.Update.Post"):
                cfg_ = stash.settings()
                try:
                    on_studio_monitor(stash, cfg_, ctx)
                except Exception as e:  # noqa: BLE001
                    error(f"studio Monitor tag: {e}")
                on_studio_change(stash, cfg_, ctx)
            elif t in ("Performer.Create.Post", "Performer.Update.Post"):
                on_performer_change(stash, stash.settings(), ctx)
            elif t in ("Tag.Create.Post", "Tag.Update.Post"):
                on_tag_change(stash, stash.settings(), ctx)
        elif args.get("mode") == "build_map":
            build_map(stash)
        elif args.get("mode") == "sync_studios":
            sync_studios(stash, stash.settings())
        elif args.get("mode") == "whisparr_performers":
            badge_operation(stash, stash.settings())
            return
        elif args.get("mode") == "delete_block":
            ids = args.get("scene_ids") or []
            if isinstance(ids, str):
                ids = [x for x in ids.split(",") if x.strip()]
            print(json.dumps({"output": delete_block(stash, stash.settings(), ids)}))
            return
        elif args.get("mode") == "import_performers":
            import_performers(stash, stash.settings())
        elif args.get("mode") == "tag_performers":
            tag_performers(stash, stash.settings())
        elif args.get("mode") == "tag_exclusions":
            print(json.dumps({"output": tag_exclusion_state(stash, stash.settings(), force=bool(args.get("force")))}))
            return
        elif args.get("mode") == "toggle_tag_exclusion":
            good, msg = set_tag_exclusion(stash, stash.settings(), args.get("tag_id"),
                                          str(args.get("exclude")).lower() in ("1", "true", "yes"))
            print(json.dumps({"output": {"ok": good, "msg": msg, "state": tag_exclusion_state(stash, stash.settings(), force=True)}}))
            return
        elif args.get("mode") == "bulk_tag_exclusion":
            ids = args.get("tag_ids") or []
            if isinstance(ids, str):
                ids = [x for x in ids.split(",") if x.strip()]
            print(json.dumps({"output": bulk_tag_exclusion(stash, stash.settings(), [str(x) for x in ids],
                                                           str(args.get("exclude")).lower() in ("1", "true", "yes"))}))
            return
        elif args.get("mode") == "read_tag_exclusions":
            read_tag_exclusions(stash, stash.settings())
        elif args.get("mode") == "push_tag_exclusions":
            push_tag_exclusions(stash, stash.settings())
        elif args.get("mode") == "delete_tagged":
            delete_tagged(stash, stash.settings())
        elif args.get("mode") == "monitor_tagged":
            monitor_tagged(stash, stash.settings())
        elif args.get("mode") == "check":
            check(stash.settings())
    except Exception as e:  # noqa: BLE001
        error(f"Whisparr Sync: {e}")
        sys.exit(1)
    if not ctx or ctx.get("_foreground"):
        print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
