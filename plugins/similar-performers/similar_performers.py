#!/usr/bin/env python3
"""
Similar Performers (Stash plugin) - backend for the "Similar Performers" panel on a performer's page.

runPluginOperation(plugin_id "similar-performers", args {mode: "similar", performerId, refresh}) ->
  {found, url, slug, similar: [{name, slug, url, image, country, local: {id, name, image_path, favorite, scenes} | null}]}

  1. reads the performer's name, disambiguation and aliases from Stash
  2. tries BabeWiki pages https://babewiki.com/performer/<slug> for the name, then each alias
     (slug = lower case, anything not a-z/0-9 -> "-"); the first page that exists wins
  3. reads the page's "Similar Performers" grid (name, link, picture, country)
  4. finds which of them are in Stash (name or alias, case/spaces/punctuation ignored)
BabeWiki answers are cached 7 days (not-found 1 day) in cache/ in the plugin folder; "refresh" skips the cache.
Python standard library only.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

PLUGIN_ID = "similar-performers"
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
LOGDIR = os.path.join(HERE, "logs")
BASE = "https://babewiki.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TTL_OK, TTL_MISS = 7 * 86400, 86400


def log(level, msg):
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    try:
        os.makedirs(LOGDIR, exist_ok=True)
        with open(os.path.join(LOGDIR, f"similar-performers-{dt.date.today():%Y-%m}.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {level} {msg}\n")
    except OSError:
        pass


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

    def gql(self, query, variables=None):
        req = urllib.request.Request(self.url, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     headers=self.headers)
        with urllib.request.urlopen(req, timeout=60) as r:
            body = json.load(r)
        if body.get("errors"):
            raise RuntimeError("; ".join(e.get("message", "") for e in body["errors"]))
        return body["data"]


def slugify(name):
    s = re.sub(r"\([^)]*\)", " ", name or "")
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s


def norm(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html", "Accept-Language": "en"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


CARD = re.compile(r'<a href="/performer/([^"]+)"[^>]*>(.*?)</a>', re.S)


def parse_similar(page):
    """[{name, slug, url, image, country}] from the page's "Similar Performers" grid."""
    i = page.find("Similar Performers -->")
    if i < 0:
        m = re.search(r">\s*Similar Performers\s*<", page)
        if not m:
            return []
        i = m.start()
    end = page.find("<!-- Order", i + 30)
    sect = page[i:end if end > 0 else i + 60000]
    out, seen = [], set()
    for slug, body in CARD.findall(sect):
        if slug in seen:
            continue
        seen.add(slug)
        nm = re.search(r'<span class="truncate">([^<]+)</span>', body)
        img = re.search(r'<img[^>]+src="([^"]+)"', body)
        spans = [html.unescape(x).strip() for x in re.findall(r'<span class="truncate">([^<]+)</span>', body)]
        out.append({"name": html.unescape(nm.group(1)).strip() if nm else slug.replace("-", " ").title(),
                    "slug": slug, "url": f"{BASE}/performer/{slug}",
                    "image": html.unescape(img.group(1)) if img else "",
                    "country": spans[1] if len(spans) > 1 else ""})
    return out


def cache_get(slug):
    p = os.path.join(CACHE, slug + ".json")
    try:
        d = json.load(open(p, encoding="utf-8"))
        if time.time() - d["t"] < (TTL_OK if d["found"] else TTL_MISS):
            return d
    except (OSError, ValueError, KeyError):
        pass
    return None


def cache_put(slug, d):
    try:
        os.makedirs(CACHE, exist_ok=True)
        d = dict(d, t=time.time())
        with open(os.path.join(CACHE, slug + ".json"), "w", encoding="utf-8") as f:
            json.dump(d, f)
    except OSError:
        pass


def babewiki(names, refresh):
    """First BabeWiki page that exists for one of the names: {found, slug, url, similar}."""
    tried = []
    for n in names:
        slug = slugify(n)
        if not slug or slug in tried:
            continue
        tried.append(slug)
        d = None if refresh else cache_get(slug)
        if d is None:
            st, page = fetch(f"{BASE}/performer/{slug}")
            if st == 200 and page:
                d = {"found": True, "slug": slug, "url": f"{BASE}/performer/{slug}", "similar": parse_similar(page)}
            elif st == 404:
                d = {"found": False, "slug": slug}
            else:
                raise RuntimeError(f"BabeWiki answered HTTP {st} for {slug}")
            cache_put(slug, d)
        if d["found"]:
            return d
    return {"found": False, "tried": tried, "similar": []}


def match_local(stash, people):
    """Adds "local" (Stash performer) to each similar performer found in Stash by name or alias."""
    if not people:
        return
    alts = "|".join(re.escape(p["name"]) for p in people)
    rx = f"(?i)^({alts})$"
    d = stash.gql("query($f: PerformerFilterType){ findPerformers(performer_filter: $f, filter: {per_page: -1}){"
                  " performers{ id name alias_list image_path favorite scene_count } } }",
                  {"f": {"name": {"value": rx, "modifier": "MATCHES_REGEX"},
                         "OR": {"aliases": {"value": rx, "modifier": "MATCHES_REGEX"}}}})
    index = {}
    for pf in d["findPerformers"]["performers"]:
        for n in [pf["name"]] + (pf.get("alias_list") or []):
            k = norm(n)
            if k and (k not in index or norm(pf["name"]) == k):     # a real name beats an alias
                index[k] = pf
    for p in people:
        pf = index.get(norm(p["name"]))
        p["local"] = pf and {"id": pf["id"], "name": pf["name"], "image_path": pf["image_path"],
                             "favorite": pf["favorite"], "scenes": pf["scene_count"]}


def similar(stash, pid, refresh=False):
    p = stash.gql("query($id: ID!){ findPerformer(id: $id){ id name disambiguation alias_list } }", {"id": pid})["findPerformer"]
    if not p:
        raise RuntimeError(f"performer {pid} not found")
    names = [p["name"]] + (p.get("alias_list") or [])
    d = babewiki(names, refresh)
    people = [dict(x) for x in d.get("similar") or [] if norm(x["name"]) != norm(p["name"])]
    match_local(stash, people)
    return {"found": d["found"], "url": d.get("url", ""), "slug": d.get("slug", ""), "tried": d.get("tried", []),
            "performer": p["name"], "similar": people}


def main():
    data = json.loads(sys.stdin.read() or "{}")
    args = data.get("args") or {}
    stash = Stash(data.get("server_connection") or {})
    try:
        if args.get("mode", "similar") != "similar" or not args.get("performerId"):
            raise RuntimeError("expected mode=similar and performerId")
        out = similar(stash, str(args["performerId"]), bool(args.get("refresh")))
    except Exception as e:  # noqa: BLE001
        log("e", f"Similar Performers: {e}")
        print(json.dumps({"output": {"error": str(e)}}))
        return
    print(json.dumps({"output": out}))


if __name__ == "__main__":
    main()
