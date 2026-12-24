#!/usr/bin/env python3
"""
StashDB Favorites (Stash plugin) - keeps your StashDB account's favorite performers in step with the performers
you marked as favorite (heart) in Stash.

  - Performer favorited in Stash and linked to StashDB (StashDB ID)  -> favorited on StashDB
  - "Also remove on StashDB" on: performer UN-favorited in Stash       -> un-favorited on StashDB
    (only performers that are in your Stash and linked; StashDB favorites of performers you don't have stay)
  - "Also pull from StashDB" on: StashDB favorites -> the linked Stash performers get the heart too
Runs right away when you click the heart in Stash (hook, also bulk edits) and as the task
"Sync favorites with StashDB" (full sync; run it daily from cron as a catch-up).
Uses the StashDB endpoint + API key saved in Stash (Settings > Metadata Providers > Stash-box Endpoints).
Python standard library only. Log: Stash log + logs/stashdb-favorites-YYYY-MM.log in the plugin folder.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.request

PLUGIN_ID = "stashdb-favorites"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.path.join(HERE, "logs")


def _log(level, msg):
    lv = {"d": "debug", "i": "info", "w": "warning", "e": "error"}[level]
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    try:
        os.makedirs(LOGDIR, exist_ok=True)
        with open(os.path.join(LOGDIR, f"stashdb-favorites-{dt.date.today():%Y-%m}.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {lv:<7} {msg}\n")
    except OSError:
        pass


def info(m): _log("i", m)
def warn(m): _log("w", m)
def error(m): _log("e", m)


def post(url, headers, query, variables=None, timeout=120):
    req = urllib.request.Request(url, data=json.dumps({"query": query, "variables": variables or {}}).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = json.load(r)
    if body.get("errors"):
        raise RuntimeError("; ".join(e.get("message", "") for e in body["errors"]))
    return body["data"]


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

    def gql(self, q, v=None):
        return post(self.url, self.headers, q, v, 600)

    def settings(self):
        try:
            return (self.gql("query { configuration { plugins } }")["configuration"]["plugins"] or {}).get(PLUGIN_ID) or {}
        except Exception as e:  # noqa: BLE001
            warn(f"could not read plugin settings: {e}")
            return {}


class Sync:
    def __init__(self, stash, cfg):
        self.s, self.cfg = stash, cfg
        self.dry = bool(cfg.get("dryRun"))
        self.remove = bool(cfg.get("removeUnfavorited"))
        self.pull = bool(cfg.get("pullFromStashDB"))
        boxes = stash.gql("query { configuration { general { stashBoxes { endpoint api_key } } } }")["configuration"]["general"]["stashBoxes"] or []
        box = next((b for b in boxes if "stashdb.org" in (b.get("endpoint") or "").lower()), None)
        if not box or not box.get("api_key"):
            raise RuntimeError("StashDB (with API key) isn't set up in Stash (Settings > Metadata Providers > Stash-box Endpoints)")
        self.ep, self.h = box["endpoint"], {"Content-Type": "application/json", "ApiKey": box["api_key"]}

    def sdb(self, q, v=None):
        return post(self.ep, self.h, q, v)

    def sdb_id(self, p):
        return next((x["stash_id"] for x in p.get("stash_ids") or [] if x["endpoint"] == self.ep), None)

    def set_remote(self, sid, fav, name):
        if self.dry:
            info(f"  would {'favorite' if fav else 'un-favorite'} on StashDB: {name}")
            return True
        try:
            self.sdb("mutation($id: ID!, $f: Boolean!) { favoritePerformer(id: $id, favorite: $f) }", {"id": sid, "f": fav})
            info(f"  {'favorited' if fav else 'un-favorited'} on StashDB: {name}")
            return True
        except Exception as e:  # noqa: BLE001
            warn(f"  {name} ({sid}): {e}")
            return False

    def remote_favorites(self):
        out, page = {}, 1
        while True:
            d = self.sdb("""query($i: PerformerQueryInput!) { queryPerformers(input: $i) { count performers { id name } } }""",
                         {"i": {"is_favorite": True, "page": page, "per_page": 100, "sort": "NAME", "direction": "ASC"}})["queryPerformers"]
            for p in d["performers"]:
                out[p["id"]] = p["name"]
            if len(d["performers"]) < 100:
                return out
            page += 1

    def local_linked(self):
        try:
            d = self.s.gql("""query { findPerformers(performer_filter: {stash_id_endpoint: {endpoint: %s, modifier: NOT_NULL}},
                    filter: {per_page: -1}) { performers { id name favorite stash_ids { endpoint stash_id } } } }""" % json.dumps(self.ep))
            return d["findPerformers"]["performers"]
        except Exception:  # noqa: BLE001 - older/newer filter name: read all and filter here
            d = self.s.gql("query { findPerformers(filter: {per_page: -1}) { performers { id name favorite stash_ids { endpoint stash_id } } } }")
            return [p for p in d["findPerformers"]["performers"] if self.sdb_id(p)]

    def full(self):
        info(f"StashDB Favorites{' (DRY RUN)' if self.dry else ''}: reading favorites ...")
        remote = self.remote_favorites()
        local = self.local_linked()
        by_sid = {}
        for p in local:
            sid = self.sdb_id(p)
            if sid:
                by_sid[sid] = p
        added = removed = pulled = failed = 0
        for sid, p in by_sid.items():
            if p.get("favorite") and sid not in remote:
                ok = self.set_remote(sid, True, p["name"]); added += ok; failed += not ok; time.sleep(0.3)
            elif not p.get("favorite") and sid in remote:
                if self.pull:
                    if not self.dry:
                        self.s.gql("mutation($i: PerformerUpdateInput!) { performerUpdate(input: $i) { id } }",
                                   {"i": {"id": p["id"], "favorite": True}})
                    info(f"  {'would mark' if self.dry else 'marked'} favorite in Stash: {p['name']}"); pulled += 1
                elif self.remove:
                    ok = self.set_remote(sid, False, p["name"]); removed += ok; failed += not ok; time.sleep(0.3)
        favs = sum(1 for p in local if p.get("favorite"))
        try:
            allfav = self.s.gql("query { findPerformers(performer_filter: {filter_favorites: true}, filter: {per_page: 0}) { count } }")["findPerformers"]["count"]
            unlinked = max(0, allfav - favs - (0 if self.dry else pulled))
        except Exception:  # noqa: BLE001
            unlinked = 0
        info(f"Done: Stash favorites linked to StashDB {favs:,}, StashDB favorites {len(remote):,} -> "
             f"{added} favorited on StashDB, {removed} un-favorited, {pulled} hearts added in Stash, {failed} failed"
             + (f"; {unlinked:,} Stash favorites have no StashDB ID (link them with the Performer Tagger)" if unlinked else ""))

    def report(self):
        remote = self.remote_favorites()
        local = [p for p in self.local_linked() if p.get("favorite")]
        missing = [p["name"] for p in local if self.sdb_id(p) not in remote]
        info(f"StashDB favorites: {len(remote):,}; Stash favorites linked to StashDB: {len(local):,}; "
             f"not yet favorited on StashDB: {len(missing):,}" + (" - " + ", ".join(missing[:30]) if missing else ""))

    def hook(self, ctx):
        """Performer.Update.Post: the heart was clicked (single or bulk edit)"""
        inp = ctx.get("input") or {}
        if "favorite" not in (ctx.get("inputFields") or inp):
            return
        fav = bool(inp.get("favorite"))
        if not fav and not self.remove:
            return
        ids = inp.get("ids") or ([inp["id"]] if inp.get("id") else [ctx.get("id")])
        for pid in [i for i in ids if i]:
            p = self.s.gql("query($id: ID!) { findPerformer(id: $id) { id name favorite stash_ids { endpoint stash_id } } }",
                           {"id": pid})["findPerformer"]
            sid = p and self.sdb_id(p)
            if not sid:
                info(f"  {p['name'] if p else pid}: no StashDB ID - not synced")
                continue
            self.set_remote(sid, fav, p["name"])


def main():
    data = json.loads(sys.stdin.read() or "{}")
    stash = Stash(data.get("server_connection") or {})
    args = data.get("args") or {}
    ctx = args.get("hookContext")
    try:
        sync = Sync(stash, stash.settings())
        if ctx:
            sync.hook(ctx)
        elif args.get("mode") == "report":
            sync.report()
        else:
            sync.full()
    except Exception as e:  # noqa: BLE001
        (warn if ctx else error)(f"StashDB Favorites: {e}")
        print(json.dumps({"error": str(e)} if not ctx else {"output": "skipped"}))
        return
    print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
