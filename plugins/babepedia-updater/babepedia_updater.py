#!/usr/bin/env python3
"""Babepedia Updater - Stash plugin (plugins/babepedia-updater)

Updates Stash performers from Babepedia through Stash's own scraper API, so it uses the
Babepedia community scraper (and its FlareSolverr setup) exactly as the Edit > Scrape button does.

Per performer:
  1. Babepedia link already on the performer          -> scrapePerformerURL(link)
  2. link built from the name (babepedia.com/babe/First_Last), accepted only on exact name/alias match
  3. name search with the Babepedia scraper (unless "Exact link only"), exact name/alias match only
  Birthdate check: if the performer has a birthdate and Babepedia's differs -> "mismatch", skipped.
  Merge: fill empty fields (or overwrite, setting), add aliases + URLs, image if missing, tags optional.

Field names are read from Stash's GraphQL schema, so it works across Stash versions
(career_length vs career_start/career_end, url vs urls, ...).

State: babepedia-updater.db (sqlite) in the plugin folder - who was checked, when, result.
Logs:  Stash log + logs/babepedia-updater-YYYY-MM.log (+ report CSVs) in the plugin folder.

Tag trigger: add the tag "Babepedia Scrape" to a performer (edit page or bulk edit) -> scraped right away
in the background (ignores history / gender / skip filters), then the tag is removed in the same save;
not found / birthdate mismatch / error -> tag swapped for "Babepedia Not Found" (settings).
Stdlib only.
"""
import csv
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

PLUGIN_ID = "babepedia-updater"
HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "babepedia-updater.db")
LOGDIR = os.path.join(HERE, "logs")
BASE = "https://www.babepedia.com/babe/"
PAUSE = os.path.join(HERE, "blocked-until.json")
# Cloudflare / Babepedia refusing us (IP blocked, rate limited, challenge not solved) - not "performer not found"
BLOCK_RE = re.compile(r"blocked|sorry, you have been|cloudflare|access denied|error 10\d\d|\b403\b|\b429\b|too many requests"
                      r"|rate.?limit|challenge|captcha|just a moment", re.I)


class Blocked(RuntimeError):
    pass


def is_block(e):
    return bool(BLOCK_RE.search(str(e)))


def paused():
    """-> (until datetime, reason) while the cool-down after a block is running, else None"""
    try:
        d = json.load(open(PAUSE))
        until = datetime.fromisoformat(d["until"])
        return (until, d.get("reason", "")) if until > datetime.now() else None
    except (OSError, ValueError, KeyError):
        return None


def set_pause(hours, reason):
    until = datetime.now() + timedelta(hours=hours)
    with open(PAUSE, "w") as f:
        json.dump({"until": until.isoformat(timespec="seconds"), "reason": str(reason)[:300],
                   "set": datetime.now().isoformat(timespec="seconds")}, f)
    return until


def clear_pause():
    try:
        os.remove(PAUSE); return True
    except OSError:
        return False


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
        self.url = f"{conn.get('Scheme', 'http')}://{host}:{conn.get('Port', 9999)}/graphql"
        self.headers = {"Content-Type": "application/json"}
        cookie = conn.get("SessionCookie") or {}
        if cookie.get("Value"):
            self.headers["Cookie"] = f"session={cookie['Value']}"
        key = conn.get("ApiKey") or os.environ.get("STASH_API_KEY", "")
        if key:
            self.headers["ApiKey"] = key

    def gql(self, query, variables=None, timeout=180):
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

    # --- schema --------------------------------------------------------------
    def type_info(self, name):
        q = """query($n: String!) { __type(name: $n) { kind enumValues { name }
                 fields { name type { kind name ofType { kind name ofType { kind name ofType { kind name } } } } }
                 inputFields { name type { kind name ofType { kind name ofType { kind name ofType { kind name } } } } } } }"""
        t = self.gql(q, {"n": name})["__type"] or {}
        out = {}
        for f in (t.get("fields") or []) + (t.get("inputFields") or []):
            out[f["name"]] = _unwrap(f["type"])
        return out, [e["name"] for e in t.get("enumValues") or []]


def _unwrap(t):
    """-> (base kind, base name, is_list)"""
    is_list = False
    while t.get("ofType"):
        if t["kind"] == "LIST":
            is_list = True
        t = t["ofType"]
    if t["kind"] == "LIST":
        is_list = True
    return t["kind"], t["name"], is_list


# ----------------------------------------------------------------------- state
def db():
    c = sqlite3.connect(DB, timeout=30)
    c.execute("""CREATE TABLE IF NOT EXISTS checked (
                   performer_id TEXT PRIMARY KEY, name TEXT, status TEXT, url TEXT,
                   changed TEXT, checked TEXT)""")
    return c


def mark(c, p, status, url="", changed=""):
    c.execute("INSERT OR REPLACE INTO checked VALUES (?,?,?,?,?,?)",
              (str(p["id"]), p.get("name", ""), status, url or "", changed, datetime.now().isoformat(timespec="seconds")))
    c.commit()


# Stash stores countries as ISO codes; Babepedia gives names
COUNTRIES = {
    "united states": "US", "usa": "US", "united kingdom": "GB", "uk": "GB", "england": "GB", "scotland": "GB",
    "wales": "GB", "canada": "CA", "australia": "AU", "new zealand": "NZ", "ireland": "IE", "germany": "DE",
    "france": "FR", "spain": "ES", "italy": "IT", "portugal": "PT", "netherlands": "NL", "belgium": "BE",
    "switzerland": "CH", "austria": "AT", "sweden": "SE", "norway": "NO", "denmark": "DK", "finland": "FI",
    "iceland": "IS", "poland": "PL", "czech republic": "CZ", "czechia": "CZ", "slovakia": "SK", "hungary": "HU",
    "romania": "RO", "bulgaria": "BG", "greece": "GR", "croatia": "HR", "serbia": "RS", "slovenia": "SI",
    "bosnia and herzegovina": "BA", "montenegro": "ME", "north macedonia": "MK", "albania": "AL", "ukraine": "UA",
    "russia": "RU", "russian federation": "RU", "belarus": "BY", "moldova": "MD", "lithuania": "LT", "latvia": "LV",
    "estonia": "EE", "georgia": "GE", "armenia": "AM", "kazakhstan": "KZ", "turkey": "TR", "israel": "IL",
    "brazil": "BR", "argentina": "AR", "colombia": "CO", "venezuela": "VE", "mexico": "MX", "chile": "CL",
    "peru": "PE", "ecuador": "EC", "cuba": "CU", "dominican republic": "DO", "puerto rico": "PR", "jamaica": "JM",
    "japan": "JP", "china": "CN", "south korea": "KR", "korea": "KR", "taiwan": "TW", "hong kong": "HK",
    "philippines": "PH", "thailand": "TH", "vietnam": "VN", "indonesia": "ID", "malaysia": "MY", "singapore": "SG",
    "india": "IN", "south africa": "ZA", "nigeria": "NG", "egypt": "EG", "morocco": "MA",
}


def country_code(v):
    v = (v or "").strip()
    return v.upper() if len(v) == 2 else COUNTRIES.get(v.lower(), v)


# ----------------------------------------------------------------------- helpers
def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def empty(v):
    return v in (None, "", [], 0, {})


def as_list(v):
    if v is None:
        return []
    if isinstance(v, list):
        return [x for x in v if x]
    return [x.strip() for x in re.split(r"[,;/]\s*|\n", str(v)) if x.strip()]


def is_babepedia(u):
    return "babepedia.com" in (u or "").lower()


def babepedia_url_for(name):
    slug = re.sub(r"\s+", "_", name.strip())
    return BASE + urllib.parse.quote(slug, safe="_-'.()")


def num(v, kind="Int"):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return int(v) if kind == "Int" else float(v)
    s = str(v)
    m = re.search(r"(\d+(?:\.\d+)?)\s*cm", s, re.I)
    if not m:
        ft = re.search(r"(\d)\s*['′]\s*(\d{1,2})?", s)       # 5'7" -> cm
        if ft and kind == "Int" and "kg" not in s.lower() and "lb" not in s.lower():
            return round((int(ft.group(1)) * 12 + int(ft.group(2) or 0)) * 2.54)
        m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    x = float(m.group(1))
    if "lb" in s.lower() and "kg" not in s.lower():
        x = x * 0.4536
    return int(round(x)) if kind == "Int" else x


def date_ok(s):
    return bool(re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", (s or "").strip()))


def years(s):
    ys = re.findall(r"(19\d{2}|20\d{2})", str(s or ""))
    start = int(ys[0]) if ys else None
    end = int(ys[1]) if len(ys) > 1 else None
    return start, end


# ----------------------------------------------------------------------- updater
class Updater:
    MAP = {"height": "height_cm", "aliases": "alias_list", "weight": "weight"}
    SKIP = {"name", "disambiguation", "urls", "url", "images", "image", "tags", "aliases", "remote_site_id",
            "stored_id", "id"}

    def __init__(self, stash, cfg):
        self.s, self.cfg = stash, cfg
        self.dry = bool(cfg.get("dryRun"))
        self.overwrite = bool(cfg.get("overwrite"))
        self.images = not cfg.get("noImages")
        self.tags = bool(cfg.get("addTags"))
        self.name_search = not cfg.get("noNameSearch")
        self.include_male = bool(cfg.get("includeMale"))
        self.delay = float(cfg.get("delaySeconds") or 3)
        self.recheck = int(cfg.get("recheckDays") or 30)
        self.max = int(cfg.get("maxPerRun") or 0)
        self.only_tag = (cfg.get("onlyTag") or "").strip()
        self.skip_tag = (cfg.get("skipTag") or "Babepedia skip").strip()

        self.inp, _ = stash.type_info("PerformerUpdateInput")
        self.ptype, _ = stash.type_info("Performer")
        self.stype, _ = stash.type_info("ScrapedPerformer")
        self.gender_enum = stash.type_info("GenderEnum")[1]
        # what to read from Stash performers: scalar fields that can also be updated
        pf = [f for f, (k, n, lst) in self.ptype.items()
              if f in self.inp and k in ("SCALAR", "ENUM") and f not in ("id",)]
        extra = ["image_path"] + (["urls"] if "urls" in self.ptype else ["url"] if "url" in self.ptype else [])
        self.pfields = "id " + " ".join(sorted(set(pf + extra))) + " tags { id name }"
        sf = [f for f, (k, n, lst) in self.stype.items() if k in ("SCALAR", "ENUM")]
        self.sfields = " ".join(sorted(sf)) + (" tags { name stored_id }" if "tags" in self.stype else "")
        self.scraper_id = self._find_scraper()
        self.fails_in_row = 0
        self.enums = {}
        self.cooldown = float(cfg.get("cooldownHours") or 24)

    # --- scraper -------------------------------------------------------------
    def _find_scraper(self):
        q = "query { listScrapers(types: [PERFORMER]) { id name performer { urls supported_scrapes } } }"
        for s in self.s.gql(q)["listScrapers"]:
            if "babepedia" in (s["id"] + s["name"]).lower():
                sup = (s.get("performer") or {}).get("supported_scrapes") or []
                info(f"Using scraper '{s['name']}' (id {s['id']}, supports {', '.join(sup)})")
                self.supports_name = "NAME" in sup
                return s["id"]
        raise RuntimeError("No Babepedia performer scraper installed - Settings > Metadata Providers > "
                           "Available Scrapers > Community > Babepedia")

    def scrape_url(self, url):
        q = f"query($u: String!) {{ scrapePerformerURL(url: $u) {{ {self.sfields} }} }}"
        return self.s.gql(q, {"u": url})["scrapePerformerURL"]

    def search(self, name):
        if not (self.name_search and self.supports_name):
            return []
        q = (f"query($s: ScraperSourceInput!, $i: ScrapeSinglePerformerInput!) "
             f"{{ scrapeSinglePerformer(source: $s, input: $i) {{ {self.sfields} }} }}")
        return self.s.gql(q, {"s": {"scraper_id": self.scraper_id}, "i": {"query": name}})["scrapeSinglePerformer"] or []

    # --- matching ------------------------------------------------------------
    def names_of(self, p):
        return {norm(p["name"])} | {norm(a) for a in p.get("alias_list") or [] if a}

    def matches(self, p, sp):
        if not sp or not sp.get("name"):
            return False
        cand = {norm(sp["name"])} | {norm(a) for a in as_list(sp.get("aliases"))}
        return bool(self.names_of(p) & cand)

    def links(self, p):
        return p.get("urls") or ([p["url"]] if p.get("url") else [])

    def find(self, p):
        """-> (scraped, url) or (None, reason)"""
        own = next((u for u in self.links(p) if is_babepedia(u)), None)
        if own:
            try:
                sp = self.scrape_url(own)
            except Exception as e:  # noqa: BLE001
                raise Blocked(str(e)) if is_block(e) else e
            return (sp, own) if sp and sp.get("name") else (None, "link on performer returned nothing")
        tried, errs, calls = set(), [], 0
        for nm in [p["name"]] + [a for a in p.get("alias_list") or [] if a][:2]:
            url = babepedia_url_for(nm)
            if url in tried:
                continue
            tried.add(url); calls += 1
            try:
                sp = self.scrape_url(url)      # a missing page usually comes back empty or as an error
            except Exception as e:  # noqa: BLE001
                if is_block(e):
                    raise Blocked(str(e))
                errs.append(e); sp = None
            if self.matches(p, sp):
                return sp, url
            time.sleep(min(self.delay, 2))
        try:
            cands = self.search(p["name"])[:10]
            calls += 1 if self.name_search and self.supports_name else 0
        except Exception as e:  # noqa: BLE001
            if is_block(e):
                raise Blocked(str(e))
            errs.append(e); cands = []; calls += 1
        if errs and len(errs) >= calls:        # every request failed -> real error, not "not found"
            raise errs[-1]
        for cand in cands:
            if not self.matches(p, cand):
                continue
            curl = next((u for u in as_list(cand.get("urls") or cand.get("url")) if is_babepedia(u)), None)
            if curl and curl not in tried:
                full = self.scrape_url(curl)
                if self.matches(p, full):
                    return full, curl
            elif cand.get("birthdate") or cand.get("country"):
                return cand, curl or ""
        return None, "not found"

    # --- merge ---------------------------------------------------------------
    def coerce(self, field, value):
        kind, tname, is_list = self.inp[field]
        if value in (None, ""):
            return None
        if field == "gender":
            g = re.sub(r"[^A-Z]+", "_", str(value).upper()).strip("_")
            g = {"TRANS_FEMALE": "TRANSGENDER_FEMALE", "TRANS_MALE": "TRANSGENDER_MALE"}.get(g, g)
            return g if g in self.gender_enum else None
        if kind == "ENUM":
            v = re.sub(r"[^A-Z]+", "_", str(value).upper()).strip("_")
            if tname not in self.enums:
                self.enums[tname] = self.s.type_info(tname)[1]
            return v if v in self.enums[tname] else None
        if field == "country":
            return country_code(value)
        if tname in ("Int", "Float") and not is_list:
            return num(value, tname)
        if field in ("birthdate", "death_date"):
            return str(value).strip() if date_ok(str(value)) else None
        if is_list:
            return as_list(value)
        return str(value).strip()

    def build(self, p, sp, url):
        upd, changes = {}, []

        def put(field, new, label=None):
            if field not in self.inp or new in (None, "", []):
                return
            cur = p.get(field)
            if empty(cur) or (self.overwrite and str(cur) != str(new)):
                if str(cur) != str(new):
                    upd[field] = new
                    changes.append(f"{label or field}: {cur!r} -> {new!r}" if not empty(cur) else f"{label or field}={new!r}")

        # plain + mapped fields
        for sf, val in sp.items():
            if sf in self.SKIP or val in (None, "", []):
                continue
            if sf == "career_length":
                if "career_length" in self.inp:
                    put("career_length", self.coerce("career_length", val))
                else:
                    a, b = years(val)
                    for fld, y in (("career_start", a), ("career_end", b)):
                        if fld in self.inp and y:
                            put(fld, str(y) if self.inp[fld][1] == "String" else y)
                continue
            field = self.MAP.get(sf, sf)
            if field in self.inp and field not in ("alias_list",):
                put(field, self.coerce(field, val))

        # aliases: union
        if "alias_list" in self.inp:
            have = p.get("alias_list") or []
            known = {norm(a) for a in have} | {norm(p["name"])}
            new = [a for a in as_list(sp.get("aliases")) if norm(a) and norm(a) not in known]
            if new:
                upd["alias_list"] = have + new
                changes.append(f"aliases +{new}")

        # urls: union (+ the Babepedia link)
        found = as_list(sp.get("urls")) + as_list(sp.get("url")) + ([url] if url else [])
        if "urls" in self.inp:
            have = p.get("urls") or []
            new = [u for u in dict.fromkeys(found) if u and u not in have]
            if new:
                upd["urls"] = have + new
                changes.append(f"urls +{len(new)}")
        elif "url" in self.inp and empty(p.get("url")) and found:
            upd["url"] = found[0]
            changes.append("url")

        # image
        img = sp.get("image") or (as_list(sp.get("images")) or [None])[0]
        if self.images and img and "image" in self.inp:
            no_img = "default=true" in (p.get("image_path") or "") or not p.get("image_path")
            if no_img or self.overwrite:
                upd["image"] = img
                changes.append("image")

        # tags (existing only)
        if self.tags and "tag_ids" in self.inp:
            have = {t["id"] for t in p.get("tags") or []}
            new = [t["stored_id"] for t in sp.get("tags") or [] if t.get("stored_id") and t["stored_id"] not in have]
            if new:
                upd["tag_ids"] = list(have) + new
                changes.append(f"tags +{len(new)}")
        return upd, changes

    def birthdate_conflict(self, p, sp):
        a, b = (p.get("birthdate") or "").strip(), (sp.get("birthdate") or "").strip()
        if not (a and b and date_ok(b)):
            return False
        n = min(len(a), len(b))
        return a[:n] != b[:n]

    # --- run -----------------------------------------------------------------
    def performers(self, mode, c):
        flt, tag_ids = {}, {}
        for label, name in (("only", self.only_tag), ("skip", self.skip_tag)):
            if name:
                r = self.s.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                               {"n": name})["findTags"]["tags"]
                tag_ids[label] = r[0]["id"] if r else None
        if self.only_tag:
            if not tag_ids.get("only"):
                warn(f"tag '{self.only_tag}' doesn't exist - nothing to do"); return []
            flt["tags"] = {"value": [tag_ids["only"]], "modifier": "INCLUDES"}
        q = (f"query($f: PerformerFilterType, $p: Int!) {{ findPerformers(performer_filter: $f, "
             f"filter: {{per_page: 500, page: $p, sort: \"name\", direction: ASC}}) {{ count performers {{ {self.pfields} }} }} }}")
        out, page = [], 1
        while True:
            d = self.s.gql(q, {"f": flt or None, "p": page})["findPerformers"]
            out += d["performers"]
            if len(out) >= d["count"] or not d["performers"]:
                break
            page += 1
        seen = {r[0]: (r[1], r[2]) for r in c.execute("SELECT performer_id, status, checked FROM checked")}
        cutoff = datetime.now() - timedelta(days=self.recheck)
        pick = []
        for p in out:
            if tag_ids.get("skip") and any(t["id"] == tag_ids["skip"] for t in p.get("tags") or []):
                continue
            if not self.include_male and (p.get("gender") or "") in ("MALE", "TRANSGENDER_MALE"):
                continue
            st = seen.get(str(p["id"]))
            if mode == "new" and st:
                continue
            if mode == "all" and st and datetime.fromisoformat(st[1]) > cutoff:
                continue
            if mode == "nolink" and any(is_babepedia(u) for u in self.links(p)):
                continue
            if mode == "retry" and not (st and st[0] in ("notfound", "mismatch", "error")):
                continue
            pick.append(p)
        return pick[: self.max] if self.max else pick

    def process(self, p, c, tag_edit=None):
        """Scrape + update one performer -> status. tag_edit(current tag ids, status) -> new tag ids
        lets the trigger-tag hook swap its tags in the same save."""
        label = p["name"] + (f" ({p['disambiguation']})" if p.get("disambiguation") else "")
        upd, changes, status, url = {}, [], "error", ""
        try:
            sp, url = self.find(p)
            self.fails_in_row = 0
            if not sp:
                status = "notfound"; info(f"{label}: not on Babepedia ({url})") if tag_edit else debug(f"{label}: {url}")
                url = ""
            elif self.birthdate_conflict(p, sp):
                status = "mismatch"
                warn(f"{label}: birthdate {p.get('birthdate')} != Babepedia {sp.get('birthdate')} ({url}) - skipped")
            else:
                upd, changes = self.build(p, sp, url)
                status = "updated" if upd else "nochange"
        except Blocked:
            raise                                  # Babepedia/Cloudflare refused us - nothing to record for this performer
        except Exception as e:  # noqa: BLE001
            self.fails_in_row += 1
            warn(f"{label}: {e}")
            mark(c, p, "error", "", str(e)[:300])
            if not tag_edit:
                return "error"
        if tag_edit and not self.dry:
            cur = upd.get("tag_ids") or [t["id"] for t in p.get("tags") or []]
            new = tag_edit([str(x) for x in cur], status)
            if sorted(new) != sorted(str(x) for x in cur) or "tag_ids" in upd:
                upd["tag_ids"] = new
        if upd and not self.dry:
            upd["id"] = p["id"]
            try:
                self.s.gql("mutation($i: PerformerUpdateInput!) { performerUpdate(input: $i) { id } }", {"i": upd})
            except RuntimeError as e:
                if "image" in upd and "image" in str(e).lower():
                    upd.pop("image"); changes = [x for x in changes if x != "image"]
                    warn(f"{label}: image rejected ({e}) - saved without it")
                    self.s.gql("mutation($i: PerformerUpdateInput!) { performerUpdate(input: $i) { id } }", {"i": upd})
                else:
                    raise
        if status != "error":
            mark(c, p, status, url, "; ".join(changes))
        if status == "updated":
            info(f"{'[dry] ' if self.dry else ''}{label}: {', '.join(changes)}")
        elif status == "nochange" and tag_edit:
            info(f"{label}: already complete ({url})")
        return status

    def run_ids(self, ids, tag_edit=None):
        """Scrape these performers now (trigger tag / task) - ignores history, gender and skip filters."""
        c = db()
        if self.dry:
            global mark
            mark = lambda *a, **k: None  # noqa: E731
        out = {}
        for pid in ids:
            p = self.s.gql(f"query($id: ID!) {{ findPerformer(id: $id) {{ {self.pfields} }} }}", {"id": str(pid)})["findPerformer"]
            if not p:
                continue
            try:
                out[str(pid)] = self.process(p, c, tag_edit)
            except Blocked as e:
                self.blocked(e)
                out[str(pid)] = "blocked"
                break
            time.sleep(self.delay)
        return out

    def blocked(self, e):
        until = set_pause(self.cooldown, e)
        error(f"Babepedia / Cloudflare is refusing requests: {str(e)[:250]}")
        error(f"Paused until {until:%Y-%m-%d %H:%M} (setting 'Pause after a block', {self.cooldown:g} h) - every extra "
              f"request makes the block last longer. Nothing was marked as not found. Task 'Clear pause' resumes early.")


    def run(self, mode):
        c = db()
        if self.dry:     # a dry run must not count as "checked", or the real run would skip everyone
            global mark
            mark = lambda *a, **k: None  # noqa: E731
        todo = self.performers(mode, c)
        info(f"Babepedia Updater: mode '{mode}', {len(todo)} performer(s) to check"
             f"{' - DRY RUN, nothing is saved' if self.dry else ''}"
             f" (overwrite {'on' if self.overwrite else 'off'}, images {'on' if self.images else 'off'},"
             f" tags {'on' if self.tags else 'off'}, name search {'on' if self.name_search else 'off'})")
        stats = {"updated": 0, "nochange": 0, "notfound": 0, "mismatch": 0, "error": 0}
        for i, p in enumerate(todo, 1):
            progress(i / max(len(todo), 1))
            try:
                stats[self.process(p, c)] += 1
            except Blocked as e:
                self.blocked(e)
                info(f"Stopped after {i - 1} of {len(todo)} performers; the rest are tried after the pause")
                break
            if self.fails_in_row >= 5:
                error("5 errors in a row - stopping (Babepedia/FlareSolverr down or blocking?). "
                      "Check: Stash log, docker logs flaresolverr. Re-run later; finished performers are kept.")
                break
            time.sleep(self.delay)
        info("Babepedia Updater done: " + ", ".join(f"{k} {v}" for k, v in stats.items())
             + (" (dry run)" if self.dry else ""))


# ----------------------------------------------------------------------- report / reset
def report():
    c = db()
    rows = list(c.execute("SELECT status, COUNT(*) FROM checked GROUP BY status"))
    info("Babepedia Updater history: " + (", ".join(f"{s} {n}" for s, n in rows) or "empty"))
    os.makedirs(LOGDIR, exist_ok=True)
    for status in ("notfound", "mismatch", "error"):
        data = list(c.execute("SELECT performer_id, name, url, changed, checked FROM checked WHERE status=? ORDER BY name", (status,)))
        path = os.path.join(LOGDIR, f"{PLUGIN_ID}-{status}.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["performer_id", "name", "url", "detail", "checked"]); w.writerows(data)
        info(f"  {status}: {len(data)} -> {path}")
    info("Tip: add the right babepedia.com/babe/... link to a not-found performer, then run 'Retry not found / errors'.")


# ----------------------------------------------------------------------- "Babepedia Scrape" tag
def _trigger_cfg(cfg):
    return ((cfg.get("scrapeTagName") or "Babepedia Scrape").strip(),
            (cfg.get("scrapeFailTag") if cfg.get("scrapeFailTag") is not None else "Babepedia Not Found").strip())


def _tag_id(stash, name, create=False):
    if not name:
        return None
    r = stash.gql('query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}) { tags { id } } }',
                  {"n": name})["findTags"]["tags"]
    if r:
        return str(r[0]["id"])
    if create:
        return str(stash.gql('mutation($n: String!) { tagCreate(input: {name: $n}) { id } }', {"n": name})["tagCreate"]["id"])
    return None


def tag_added(stash, ctx, tag_id):
    """Was tag_id added in this Performer.Create/Update hook? (edit page = full list, bulk = {ids, mode})"""
    raw = (ctx.get("input") or {}).get("tag_ids")
    if raw is None:
        return False
    mode = "SET"
    if isinstance(raw, dict):
        mode, raw = (raw.get("mode") or "SET").upper(), raw.get("ids") or []
    return mode != "REMOVE" and str(tag_id) in {str(x) for x in raw or []}


def scrape_tagged(stash, cfg, ids):
    """Scrape performers that carry the trigger tag, then take the tag off
    (or swap it for the 'not found' tag), in the same save as the scraped data."""
    trig_name, fail_name = _trigger_cfg(cfg)
    trig = _tag_id(stash, trig_name)
    fail = _tag_id(stash, fail_name, create=bool(fail_name)) if fail_name else None

    def tag_edit(cur, status):
        new = [t for t in cur if t != trig]
        if status in ("notfound", "mismatch", "error"):
            if fail and fail not in new:
                new.append(fail)
        elif fail in new:
            new.remove(fail)                               # found now: clear an old "not found"
        return new

    up = Updater(stash, cfg)
    res = up.run_ids(ids, tag_edit)
    for pid, st in res.items():
        if st == "blocked":
            info(f'"{trig_name}" performer {pid}: Babepedia blocked us - tag kept, scraped after the pause'); continue
        info(f'"{trig_name}" performer {pid}: {st}' + (f' -> tagged "{fail_name}"' if st in ("notfound", "mismatch", "error") and fail else ""))
    return res


def detach():
    """Hooks run inside Stash's save request - answer at once, scrape in the background."""
    if os.environ.get("BABEPEDIA_FOREGROUND") or not hasattr(os, "fork"):
        return
    try:
        if os.fork() > 0:
            sys.stdout.write(json.dumps({"output": "queued"}) + "\n"); sys.stdout.flush()
            os._exit(0)
        os.setsid()
        if os.fork() > 0:
            os._exit(0)
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
    except OSError:
        pass


def on_performer_hook(stash, ctx):
    fields = set(ctx.get("inputFields") or [])
    if fields and "tag_ids" not in fields:
        print(json.dumps({"output": "skipped"})); return
    cfg = stash.settings()
    trig = _tag_id(stash, _trigger_cfg(cfg)[0])
    if not trig or not tag_added(stash, ctx, trig):
        print(json.dumps({"output": "skipped"})); return
    pid = str(ctx.get("id"))
    pz = paused()
    if pz:
        info(f'Performer {pid} tagged "{_trigger_cfg(cfg)[0]}" - Babepedia paused until {pz[0]:%Y-%m-%d %H:%M} '
             f'(blocked); tag kept, run "Scrape performers tagged" later')
        print(json.dumps({"output": "paused"})); return
    detach()
    import fcntl
    with open(os.path.join(HERE, "scrape-tag.lock"), "w") as lk:   # bulk tagging: one scrape at a time
        fcntl.flock(lk, fcntl.LOCK_EX)
        p = stash.gql('query($id: ID!) { findPerformer(id: $id) { tags { id } } }', {"id": pid})["findPerformer"]
        if not p or trig not in [str(t["id"]) for t in p.get("tags") or []]:
            return                                         # already done by an earlier process
        info(f'Performer {pid} tagged "{_trigger_cfg(cfg)[0]}" - scraping Babepedia')
        scrape_tagged(stash, cfg, [pid])


def scrape_tag_task(stash, cfg):
    trig_name = _trigger_cfg(cfg)[0]
    trig = _tag_id(stash, trig_name)
    if not trig:
        info(f'No tag "{trig_name}" yet - create it and add it to performers to scrape them'); return
    ids = [p["id"] for p in stash.gql('query($t: [ID!]) { findPerformers(performer_filter: {tags: {value: $t, modifier: INCLUDES}}, '
                                      'filter: {per_page: -1}) { performers { id } } }', {"t": [trig]})["findPerformers"]["performers"]]
    info(f'{len(ids)} performers tagged "{trig_name}"')
    scrape_tagged(stash, cfg, ids)


def main():
    raw = json.loads(sys.stdin.read() or "{}")
    stash = Stash(raw.get("server_connection") or {})
    args = raw.get("args") or {}
    ctx = args.get("hookContext")
    if ctx:
        try:
            on_performer_hook(stash, ctx)
        except Exception as e:  # noqa: BLE001
            error(f"Babepedia Updater (tag): {e}")
        return
    mode = args.get("mode") or "new"
    if mode == "unpause":
        info("Babepedia Updater: pause cleared" if clear_pause() else "Babepedia Updater: no pause was set"); return
    pz = paused()
    if pz and mode not in ("report", "reset"):
        warn(f"Babepedia Updater: paused until {pz[0]:%Y-%m-%d %H:%M} after a block ({pz[1][:150]}). "
             f"Skipping '{mode}'. Task 'Clear pause' resumes early.")
        return
    if mode == "scrape_tagged":
        try:
            scrape_tag_task(stash, stash.settings())
        except Exception as e:  # noqa: BLE001
            error(f"Babepedia Updater: {e}")
        return
    if mode == "report":
        report(); return
    if mode == "reset":
        c = db(); n = c.execute("DELETE FROM checked").rowcount; c.commit()
        info(f"Babepedia Updater: history cleared ({n} performers)"); return
    try:
        Updater(stash, stash.settings()).run(mode)
    except Exception as e:  # noqa: BLE001
        error(f"Babepedia Updater: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
