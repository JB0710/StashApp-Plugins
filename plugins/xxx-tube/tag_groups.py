#!/usr/bin/env python3
"""
XXX Tube - tag group suggestions (v2.14.0).

Called by the "Suggest groups" dialog on Stash's Tags page (runPluginOperation plugin_id "xxx-tube",
args {mode: "suggest_groups", minScenes: 10, refresh: false}). Changes nothing - the dialog saves the groups
the user approves (custom fields Sidebar = true + SidebarAlias = group name, the same fields as the picker).

Groups come from
  words     tags sharing a word: "Anal", "Anal Creampie", "Ass to Mouth (Anal)" -> Anal. "Blow Job" = "Blowjob",
            plurals count as the word ("Toys" = "Toy"); very common / describing words (big, small, hair, woman ...)
            don't make groups
  stashdb   StashDB's tag categories (Breasts, Hair Color, Acts, Locations ...) for tags linked to StashDB.
            The StashDB tag -> category list is cached for 7 days in stashdb-tag-categories.json
Only tags used in at least minScenes scenes (default 10).
Python standard library only. Log: Stash log.
"""
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "stashdb-tag-categories.json")
CACHE_DAYS = 7

# words that describe rather than name a category - no group of their own
STOP = set("""a an the and or with of on in to for from by at her his their she he it its is are
woman women man men male female girl girls guy guys boy play playing scene scenes video
big small medium large huge tiny little long short tall young old new
black white red brown blond blonde dark light pale natural fake real side front back double single
other award awards nominee nominated winner best year years style position type body hair colour color sex
""".split())
SYNONYMS = [  # applied to the lower-cased name before splitting into words
    (r"\bblow[\s-]+jobs?\b", "blowjob"), (r"\bhand[\s-]+jobs?\b", "handjob"), (r"\bfoot[\s-]+jobs?\b", "footjob"),
    (r"\brim[\s-]+jobs?\b", "rimjob"), (r"\btit[\s-]+jobs?\b", "titjob"), (r"\bboob[\s-]?jobs?\b", "titjob"),
    (r"\bboobs\b", "tits"), (r"\btitties\b", "tits"), (r"\bcum[\s-]?shots?\b", "cumshot"),
    (r"\bthree[\s-]?some\b", "threesome"), (r"\bfour[\s-]?some\b", "foursome"), (r"\bgang[\s-]?bang\b", "gangbang"),
    (r"\bdeep[\s-]?throat\b", "deepthroat"), (r"\bstep[\s-]+", "step"),
]


def log(level, msg):
    sys.stderr.write(f"\x01{level}\x02[tag groups] {msg}\n")
    sys.stderr.flush()


def post(url, query, variables, headers, timeout=120):
    req = urllib.request.Request(url, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = json.load(r)
    if body.get("errors"):
        raise RuntimeError("; ".join(e.get("message", "") for e in body["errors"])[:300])
    return body.get("data") or {}


class Stash:
    def __init__(self, conn):
        host = conn.get("Host") or "localhost"
        if host in ("0.0.0.0", "::", ""):
            host = "localhost"
        self.url = f"{conn.get('Scheme', 'http')}://{host}:{conn.get('Port', 9999)}/graphql"
        self.h = {}
        if (conn.get("SessionCookie") or {}).get("Value"):
            self.h["Cookie"] = f"session={conn['SessionCookie']['Value']}"
        if conn.get("ApiKey") or os.environ.get("STASH_API_KEY"):
            self.h["ApiKey"] = conn.get("ApiKey") or os.environ.get("STASH_API_KEY")

    def gql(self, q, v=None):
        return post(self.url, q, v, self.h)


def words_of(name):
    t = re.sub(r"\([^)]*\)", " ", name.lower())          # "MILF (30+)" -> "milf"
    for rx, rep in SYNONYMS:
        t = re.sub(rx, rep, t)
    out = []
    for w in re.findall(r"[a-z0-9]+", t):
        if len(w) >= 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]                                   # toys -> toy, creampies -> creampie
        if len(w) >= 3 and w not in STOP and not w.isdigit():
            out.append(w)
    return out


def stashdb_categories(stash, refresh):
    """{StashDB tag id: category name}, cached for CACHE_DAYS."""
    if not refresh and os.path.exists(CACHE) and time.time() - os.path.getmtime(CACHE) < CACHE_DAYS * 86400:
        try:
            return json.load(open(CACHE, encoding="utf-8"))
        except (OSError, ValueError):
            pass
    boxes = stash.gql("{ configuration { general { stashBoxes { endpoint api_key } } } }")
    box = next((b for b in boxes["configuration"]["general"]["stashBoxes"] if "stashdb.org" in (b.get("endpoint") or "")), None)
    if not box:
        log("w", "StashDB isn't set up in Stash - word groups only")
        return {}
    h = {"ApiKey": box.get("api_key") or ""}
    cats = post(box["endpoint"], "{ queryTagCategories { tag_categories { id name } } }", {}, h)["queryTagCategories"]["tag_categories"]
    out = {}
    for c in cats:
        page = 1
        while True:
            d = post(box["endpoint"], "query($i: TagQueryInput!) { queryTags(input: $i) { count tags { id } } }",
                     {"i": {"category_id": c["id"], "per_page": 100, "page": page}}, h)["queryTags"]
            for t in d["tags"]:
                out[t["id"]] = c["name"]
            if page * 100 >= d["count"] or not d["tags"]:
                break
            page += 1
    try:
        json.dump(out, open(CACHE, "w", encoding="utf-8"))
    except OSError as e:
        log("w", f"could not write the cache: {e}")
    log("i", f"StashDB: {len(cats)} categories, {len(out)} tags (cached {CACHE_DAYS} days)")
    return out


def suggest(stash, args, field):
    min_scenes = max(1, int(args.get("minScenes") or 10))
    tags = stash.gql("{ findTags(filter: {per_page: -1}) { tags { id name aliases scene_count custom_fields stash_ids { endpoint stash_id } } } }")["findTags"]["tags"]
    tags = [t for t in tags if (t.get("scene_count") or 0) >= min_scenes]
    cats = stashdb_categories(stash, bool(args.get("refresh")))

    def cf(t, name):
        c = t.get("custom_fields") or {}
        k = next((k for k in c if k.lower() == name.lower()), None)
        return c.get(k) if k else None

    members = {}
    for t in tags:
        sid = next((s["stash_id"] for s in t.get("stash_ids") or [] if "stashdb.org" in (s.get("endpoint") or "")), None)
        members[t["id"]] = {"id": t["id"], "name": t["name"], "scenes": t["scene_count"],
                            "alias": str(cf(t, field + "Alias") or "").strip(),
                            "featured": str(cf(t, field) or "").strip().lower() in ("true", "1", "yes", "on"),
                            "category": cats.get(sid) if sid else None, "custom_fields": t.get("custom_fields") or {}}

    groups = {}
    by_word = {}
    for t in tags:
        for w in set(words_of(t["name"])):
            by_word.setdefault(w, set()).add(t["id"])
    for w, ids in by_word.items():
        if len(ids) < 2:
            continue
        exact = [members[i] for i in ids if words_of(members[i]["name"]) == [w]]
        label = max(exact, key=lambda m: m["scenes"])["name"] if exact else w.title()
        groups["w:" + w] = {"key": "w:" + w, "label": label, "source": "words", "ids": ids}
    for i, m in members.items():
        if m["category"]:
            g = groups.setdefault("c:" + m["category"], {"key": "c:" + m["category"], "label": m["category"], "source": "stashdb", "ids": set()})
            g["ids"].add(i)

    # word groups with exactly the same tags: keep one (the one whose label is a real tag, else the bigger word)
    seen = {}
    for k in list(sorted(groups, key=lambda k: (groups[k]["source"] != "words", -len(groups[k]["label"])))):
        if k not in groups:
            continue
        g = groups[k]
        if g["source"] != "words":
            continue
        sig = frozenset(g["ids"])
        if sig in seen:
            other = groups[seen[sig]]
            if any(members[i]["name"] == g["label"] for i in g["ids"]) and not any(members[i]["name"] == other["label"] for i in other["ids"]):
                del groups[seen[sig]]; seen[sig] = k
            else:
                del groups[k]
        else:
            seen[sig] = k

    out = []
    for g in groups.values():
        ms = sorted((members[i] for i in g["ids"]), key=lambda m: -m["scenes"])
        done = all(m["alias"] == g["label"] and m["featured"] for m in ms)
        out.append({"key": g["key"], "label": g["label"], "source": g["source"], "scenes": sum(m["scenes"] for m in ms),
                    "done": done, "members": ms})
    out.sort(key=lambda g: (g["done"], -g["scenes"]))
    log("i", f"{len(out)} suggested groups from {len(tags)} tags with {min_scenes}+ scenes "
             f"({sum(g['source'] == 'words' for g in out)} by words, {sum(g['source'] == 'stashdb' for g in out)} StashDB categories)")
    return {"groups": out, "tags": len(tags), "minScenes": min_scenes, "stashdb": bool(cats)}


def main():
    data = json.loads(sys.stdin.read() or "{}")
    args = data.get("args") or {}
    stash = Stash(data.get("server_connection") or {})
    try:
        if args.get("mode") != "suggest_groups":
            raise RuntimeError(f"unknown mode {args.get('mode')!r}")
        cfg = (stash.gql("{ configuration { plugins } }")["configuration"]["plugins"] or {}).get("xxx-tube") or {}
        field = (cfg.get("sidebarField") or "Sidebar").strip() or "Sidebar"
        print(json.dumps({"output": suggest(stash, args, field)}))
    except Exception as e:  # noqa: BLE001
        log("e", str(e))
        print(json.dumps({"error": str(e)}))


if __name__ == "__main__":
    main()
