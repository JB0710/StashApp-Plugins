#!/usr/bin/env python3
"""
Big Girls (Stash plugin) - tags the performers of chosen studios with "Big Girls".

Task "Tag performers":
  1. finds the studios from the setting "Studios" (default Plumper Pass, Pure BBW, Jeff's Models) by name or
     alias - case, spaces and punctuation are ignored (Plumperpass = Plumper Pass); sub-studios count too
  2. finds the performers of those studios' scenes that don't carry the tag yet
     (findPerformers performer_filter studios INCLUDES, depth -1; tags EXCLUDES the tag)
  3. keeps the genders from the setting "Genders" (default FEMALE; "Include performers without a gender" off)
  4. adds the tag (created if missing) with bulkPerformerUpdate, 100 at a time
Task "Report": the same counts, changes nothing.
Runs by hand (Settings > Tasks > Plugin Tasks > Big Girls) or every 6 h from cron (see the README).
Python standard library only. Log: Stash log + logs/big-girls-YYYY-MM.log in the plugin folder.
"""
import datetime as dt
import fcntl
import json
import os
import re
import sys
import urllib.request

PLUGIN_ID = "big-girls"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.path.join(HERE, "logs")
DEFAULT_STUDIOS = "Plumper Pass, Pure BBW, Jeff's Models"
DEFAULT_TAG = "Big Girls"
DEFAULT_GENDERS = "FEMALE"


def _log(level, msg):
    lv = {"d": "debug", "i": "info", "w": "warning", "e": "error"}[level]
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    try:
        os.makedirs(LOGDIR, exist_ok=True)
        with open(os.path.join(LOGDIR, f"big-girls-{dt.date.today():%Y-%m}.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {lv:<7} {msg}\n")
    except OSError:
        pass


def info(m): _log("i", m)
def warn(m): _log("w", m)
def error(m): _log("e", m)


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


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def split(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


class Run:
    def __init__(self, stash, cfg):
        self.s = stash
        self.dry = bool(cfg.get("dryRun"))
        self.studio_names = split(cfg.get("studios") or DEFAULT_STUDIOS)
        self.tag = (cfg.get("tagName") or DEFAULT_TAG).strip()
        self.genders = {g.upper() for g in split(cfg.get("genders") or DEFAULT_GENDERS)}
        self.no_gender = bool(cfg.get("includeNoGender"))

    def studios(self):
        """{id: name} of the configured studios, matched by name or alias ignoring case/spaces/punctuation."""
        want = {norm(n): n for n in self.studio_names}
        found = {}
        for n in self.studio_names:           # narrow server-side, compare exactly client-side
            words = re.findall(r"[A-Za-z0-9]+", n)
            rx = "(?i)" + ".?".join(re.escape(w) for w in words) if words else n
            d = self.s.gql("query($f:StudioFilterType){ findStudios(studio_filter:$f, filter:{per_page:-1}){ studios{ id name aliases } } }",
                           {"f": {"OR": {"aliases": {"value": rx, "modifier": "MATCHES_REGEX"}},
                                  "name": {"value": rx, "modifier": "MATCHES_REGEX"}}})
            for st in d["findStudios"]["studios"]:
                if norm(st["name"]) in want or any(norm(a) in want for a in st["aliases"]):
                    found[st["id"]] = st["name"]
        for k, n in want.items():
            if not any(norm(v) == k for v in found.values()):
                warn(f"Studio not found in Stash (by name or alias): {n}")
        return found

    def tag_id(self, create):
        d = self.s.gql("query($n:String!){ findTags(tag_filter:{name:{value:$n, modifier:EQUALS}}, filter:{per_page:1}){ tags{ id } } }",
                       {"n": self.tag})["findTags"]["tags"]
        if d:
            return d[0]["id"]
        d = self.s.gql("query($n:String!){ findTags(tag_filter:{aliases:{value:$n, modifier:EQUALS}}, filter:{per_page:1}){ tags{ id } } }",
                       {"n": self.tag})["findTags"]["tags"]
        if d:
            return d[0]["id"]
        if not create:
            return None
        tid = self.s.gql("mutation($i:TagCreateInput!){ tagCreate(input:$i){ id } }", {"i": {"name": self.tag}})["tagCreate"]["id"]
        info(f"Created tag '{self.tag}' (id {tid})")
        return tid

    def performers(self, studio_ids, tid):
        flt = {"studios": {"value": list(studio_ids), "modifier": "INCLUDES", "depth": -1}}
        if tid:
            flt["tags"] = {"value": [tid], "modifier": "EXCLUDES", "depth": 0}
        out, page = [], 1
        while True:
            d = self.s.gql("query($f:PerformerFilterType,$p:Int){ findPerformers(performer_filter:$f, filter:{per_page:500, page:$p, sort:\"name\"}){ count performers{ id name gender } } }",
                           {"f": flt, "p": page})["findPerformers"]
            out += d["performers"]
            if len(out) >= d["count"] or not d["performers"]:
                return out
            page += 1

    def pick(self, perfs):
        keep, skip = [], {}
        for p in perfs:
            g = p.get("gender")
            if (g and g.upper() in self.genders) or (not g and self.no_gender):
                keep.append(p)
            else:
                skip[g or "not set"] = skip.get(g or "not set", 0) + 1
        return keep, skip

    def run(self, report=False):
        st = self.studios()
        if not st:
            warn("None of the studios were found - nothing to do")
            return
        info(f"Studios: {', '.join(sorted(st.values()))} | tag '{self.tag}' | genders {', '.join(sorted(self.genders))}"
             f"{' + not set' if self.no_gender else ''}{' | DRY RUN' if self.dry and not report else ''}")
        tid = self.tag_id(create=not (report or self.dry))
        todo, skipped = self.pick(self.performers(st.keys(), tid))
        if tid:
            have = self.s.gql("query($t:[ID!]){ findPerformers(performer_filter:{tags:{value:$t, modifier:INCLUDES, depth:0}}, filter:{per_page:0}){ count } }",
                              {"t": [tid]})["findPerformers"]["count"]
            info(f"Performers already tagged '{self.tag}': {have}")
        info(f"Performers to tag: {len(todo)}" + (f" | skipped by gender: {skipped}" if skipped else ""))
        for p in todo[:20]:
            info(f"  {'would tag' if (report or self.dry) else 'tag'}: {p['name']}")
        if len(todo) > 20:
            info(f"  ... and {len(todo) - 20} more")
        if report or self.dry or not todo:
            return
        done = 0
        for i in range(0, len(todo), 100):
            ids = [p["id"] for p in todo[i:i + 100]]
            self.s.gql("mutation($i:BulkPerformerUpdateInput!){ bulkPerformerUpdate(input:$i){ id } }",
                       {"i": {"ids": ids, "tag_ids": {"ids": [tid], "mode": "ADD"}}})
            done += len(ids)
            sys.stderr.write(f"\x01p\x02{done / len(todo):.2f}\n")
        info(f"Tagged {done} performers '{self.tag}'")


def main():
    data = json.loads(sys.stdin.read() or "{}")
    stash = Stash(data.get("server_connection") or {})
    mode = (data.get("args") or {}).get("mode", "run")
    lock = open(os.path.join(HERE, ".big-girls.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        info("Big Girls is already running - skipped")
        print(json.dumps({"output": "busy"}))
        return
    try:
        Run(stash, stash.settings()).run(report=(mode == "report"))
    except Exception as e:  # noqa: BLE001
        error(f"Big Girls: {e}")
        print(json.dumps({"error": str(e)}))
        return
    print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
