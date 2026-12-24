#!/usr/bin/env python3
"""
Babesbio Performer Stats (Stash plugin, id cup-size-babesbio) - reads performers' stats from babesbio.com:
the "Personal Details" + "Physical Attributes" cards (Age/Born, Gender, Career, Platform, Country, Height,
Hair Color, Eye Color, Ethnicity, Measurements, Breast Type, Cup Size, Tattoos, Piercings - every row on them)
plus the birth date / birthplace sentence of the bio.

Per performer (female by default; those without a cup tag first, then by number of scenes):
  1. page: the performer's saved babesbio.com link, else https://babesbio.com/model/<name-with-dashes>, then the
     aliases, then babesbio's own search (/models?q=<name>, exact name only)
  2. cup size -> tag "[Cup]: <size>" under "[Cup]: Size", the same tags as the cuptag plugin
     (DD -> "E/DD", DDD -> "F/DDD", DDDD -> "G/DDDD"); not added when the performer already has a cup tag
  3. Stash fields that are EMPTY get filled (setting "Overwrite Stash fields" = always): gender, birthdate (full
     date from the bio), country (nationality -> country code), height, hair / eye colour, ethnicity, breast type,
     career start/end, measurements (also when Stash's have no cup letter: 32-24-34 + D -> 32D-24-34)
  4. every row is also saved as a custom field "babesbio_<row>" (babesbio_platform, babesbio_tattoos, ...;
     setting "Don't save custom fields") and the babesbio link is added to the performer's URLs
Performers are re-read after "Re-check after (days)". Cloudflare challenge -> FlareSolverr; a hard block
stops the run. Task "Test the page reader" logs everything read for 'Test performer' and saves the page.
Python standard library only. Log: Stash log + logs/cup-size-babesbio-YYYY-MM.log
"""
import datetime as dt
import fcntl
import html
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PLUGIN_ID = "cup-size-babesbio"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.path.join(HERE, "logs")
DB = os.path.join(HERE, "cup-size-babesbio.db")
SITE = os.environ.get("BB_SITE", "https://babesbio.com")   # BB_SITE only for tests
PREFIX = "[Cup]: "
PARENT = PREFIX + "Size"
CONVERT = {"DD": "E/DD", "E": "E/DD", "DDD": "F/DDD", "F": "F/DDD", "DDDD": "G/DDDD", "G": "G/DDDD"}
CUP_OK = re.compile(r"^(AAA|AA|A|B|C|D{1,4}|[E-N])$")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
GENDERS = {"female": "FEMALE", "male": "MALE", "trans": "TRANSGENDER_FEMALE", "transgender": "TRANSGENDER_FEMALE",
           "transgender female": "TRANSGENDER_FEMALE", "transgender male": "TRANSGENDER_MALE", "non-binary": "NON_BINARY"}
NATION = {  # babesbio "Country" is a nationality word -> ISO code (what Stash stores)
    "american": "US", "canadian": "CA", "british": "GB", "english": "GB", "scottish": "GB", "welsh": "GB", "irish": "IE",
    "australian": "AU", "new zealander": "NZ", "german": "DE", "french": "FR", "italian": "IT", "spanish": "ES",
    "portuguese": "PT", "dutch": "NL", "belgian": "BE", "swiss": "CH", "austrian": "AT", "swedish": "SE", "norwegian": "NO",
    "danish": "DK", "finnish": "FI", "polish": "PL", "czech": "CZ", "slovak": "SK", "hungarian": "HU", "romanian": "RO",
    "bulgarian": "BG", "russian": "RU", "ukrainian": "UA", "belarusian": "BY", "latvian": "LV", "lithuanian": "LT",
    "estonian": "EE", "serbian": "RS", "croatian": "HR", "slovenian": "SI", "greek": "GR", "turkish": "TR",
    "brazilian": "BR", "argentinian": "AR", "argentine": "AR", "colombian": "CO", "venezuelan": "VE", "mexican": "MX",
    "chilean": "CL", "peruvian": "PE", "cuban": "CU", "dominican": "DO", "puerto rican": "PR", "japanese": "JP",
    "chinese": "CN", "korean": "KR", "south korean": "KR", "thai": "TH", "filipino": "PH", "vietnamese": "VN",
    "indonesian": "ID", "malaysian": "MY", "indian": "IN", "israeli": "IL", "south african": "ZA", "nigerian": "NG",
    "kenyan": "KE", "egyptian": "EG", "moroccan": "MA", "lebanese": "LB", "iranian": "IR", "taiwanese": "TW",
    "singaporean": "SG", "jamaican": "JM", "ecuadorian": "EC", "costa rican": "CR", "panamanian": "PA",
}


def _log(level, msg):
    lv = {"d": "debug", "i": "info", "w": "warning", "e": "error"}[level]
    sys.stderr.write(f"\x01{level}\x02{msg}\n")
    sys.stderr.flush()
    try:
        os.makedirs(LOGDIR, exist_ok=True)
        with open(os.path.join(LOGDIR, f"cup-size-babesbio-{dt.date.today():%Y-%m}.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {lv:<7} {msg}\n")
    except OSError:
        pass


def info(m): _log("i", m)
def warn(m): _log("w", m)
def error(m): _log("e", m)
def progress(p): sys.stderr.write(f"\x01p\x02{p}\n")


class Blocked(Exception):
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

    def gql(self, q, v=None):
        req = urllib.request.Request(self.url, data=json.dumps({"query": q, "variables": v or {}}).encode(), headers=self.headers)
        with urllib.request.urlopen(req, timeout=600) as r:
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


# ----------------------------------------------------------------------------------------------- page reading
def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("'", "")).strip("-")


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_stats(raw):
    """-> dict label -> value for every row of the stats cards (+ 'Born' from the Age row's sub line,
    + 'Birth date' / 'Birthplace' from the bio)"""
    out = {}
    for m in re.finditer(r'(?s)<div class="attr-dt">(.*?)</div>\s*<div class="attr-dd">(.*?)</div>\s*</div>', raw):
        label, val = clean(m.group(1)), m.group(2)
        sub = re.search(r'(?s)<div class="sub">(.*?)(?:</div>|$)', val)
        if sub:
            out["Born"] = re.sub(r"(?i)^born\s*", "", clean(sub.group(1)))
            val = val[:sub.start()]
        if label:
            out[label] = clean(val)
    bio = re.search(r'(?s)id="bio-text"[^>]*>(.*?)</(?:div|section)>', raw)
    text = clean(bio.group(1)) if bio else clean(raw)
    b = re.search(r"\bBorn\b[^.]{0,80}?\bon ([A-Z][a-z]+ \d{1,2}, \d{4})(?:,? in ([A-Z][^.;]{2,80}?))?(?=, (?:she|he|they|where|and|to)\b|[.;]|$)", text)
    if b:
        try:
            out["Birth date"] = dt.datetime.strptime(b.group(1), "%B %d, %Y").strftime("%Y-%m-%d")
        except ValueError:
            pass
        if b.group(2):
            out["Birthplace"] = b.group(2).strip()
    return out


def cup_of(stats):
    c = (stats.get("Cup Size") or "").upper().replace(" ", "")
    c = c.split("/")[0]
    c = re.sub(r"^\d{2,3}", "", c)
    if CUP_OK.match(c):
        return c
    m = re.match(r"^\s*\d{2,3}([A-N]{1,4})-", stats.get("Measurements") or "", re.I)
    return m.group(1).upper() if m and CUP_OK.match(m.group(1).upper()) else None


class Run:
    def __init__(self, stash, cfg):
        self.s, self.cfg = stash, cfg
        self.dry = bool(cfg.get("dryRun"))
        self.overwrite = bool(cfg.get("overwriteFields"))
        self.custom = not cfg.get("noCustomFields")
        self.all_genders = bool(cfg.get("allGenders"))
        self.template = (cfg.get("urlTemplate") or SITE + "/model/{slug}").strip()
        self.delay = float(cfg.get("delaySeconds") or 3)
        self.max = int(cfg.get("maxPerformers") or 200)
        self.recheck = int(cfg.get("recheckDays") or 30)
        self.flare = os.environ.get("FLARESOLVERR_URL") or "http://flaresolverr:8191/v1"
        self.c = sqlite3.connect(DB, timeout=30)
        self.c.execute("CREATE TABLE IF NOT EXISTS checked (performer_id TEXT PRIMARY KEY, result TEXT, url TEXT, checked TEXT)")
        self.tags = {}
        fields = self.s.gql('{ __type(name: "PerformerUpdateInput") { inputFields { name } } }')["__type"]["inputFields"]
        self.inputs = {f["name"] for f in fields}
        self.stats = {"checked": 0, "updated": 0, "cup_tags": 0, "fields": 0, "notfound": 0, "errors": 0}

    # ---- fetching
    def fetch(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml",
                                                   "Accept-Language": "en-US,en;q=0.9"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace") if e.fp else ""
            if e.code in (403, 429, 503) and re.search(r"(?i)cloudflare|cf-chl|just a moment|attention required", body):
                return self.fetch_flare(url)
            if e.code in (403, 429):
                raise Blocked(f"HTTP {e.code}")
            return e.code, body

    def fetch_flare(self, url):
        try:
            req = urllib.request.Request(self.flare, data=json.dumps({"cmd": "request.get", "url": url, "maxTimeout": 60000}).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.load(r)
            if d.get("status") != "ok":
                raise Blocked(f"FlareSolverr: {d.get('message')}")
            sol = d.get("solution") or {}
            return int(sol.get("status") or 200), sol.get("response") or ""
        except Blocked:
            raise
        except Exception as e:  # noqa: BLE001
            raise Blocked(f"Cloudflare challenge and FlareSolverr not usable ({e})")

    def page_for(self, p):
        """-> (url, html) or (None, None)"""
        tried = []
        urls = [u for u in p.get("urls") or [] if "babesbio.com/model/" in u.lower()]
        for n in [p["name"]] + list(p.get("alias_list") or [])[:3]:
            urls.append(self.template.replace("{slug}", slug(n)).replace("{name}", urllib.parse.quote(n)))
        for url in dict.fromkeys(urls):
            tried.append(url)
            code, body = self.fetch(url)
            if code == 200 and "attr-dt" in body:
                return url, body
            time.sleep(1)
        # babesbio search: exact (normalized) name match only
        code, body = self.fetch(SITE + "/models?q=" + urllib.parse.quote(p["name"]))
        if code == 200:
            want = slug(p["name"])
            for m in re.finditer(r'href="((?:https://babesbio\.com|' + re.escape(SITE) + r')/model/([a-z0-9-]+))"', body):
                if m.group(2) == want or m.group(2).startswith(want + "-"):
                    if m.group(1) not in tried:
                        code, page = self.fetch(m.group(1))
                        if code == 200 and "attr-dt" in page:
                            return m.group(1), page
                    break
        return None, None

    # ---- Stash
    def tag_id(self, name, parent=None, create=True):
        if name in self.tags:
            return self.tags[name]
        t = self.s.gql("""query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS},
                           OR: {aliases: {value: $n, modifier: EQUALS}}}) { tags { id } } }""", {"n": name})["findTags"]["tags"]
        tid = t[0]["id"] if t else None
        if not tid and create and not self.dry:
            inp = {"name": name, "ignore_auto_tag": True}
            if parent:
                inp["parent_ids"] = [parent]
            tid = self.s.gql("mutation($i: TagCreateInput!) { tagCreate(input: $i) { id } }", {"i": inp})["tagCreate"]["id"]
            info(f"  created tag '{name}'")
        self.tags[name] = tid
        return tid

    PFIELDS = ("id name alias_list gender birthdate country height_cm hair_color eye_color ethnicity fake_tits measurements "
               "urls tags { id parents { id } }")

    def candidates(self):
        parent = self.tag_id(PARENT)
        cutoff = (dt.datetime.now() - dt.timedelta(days=self.recheck)).isoformat()
        recent = {r[0] for r in self.c.execute("SELECT performer_id FROM checked WHERE checked > ?", (cutoff,))}
        base = {} if self.all_genders else {"gender": {"value": "FEMALE", "modifier": "EQUALS"}}
        extra = " career_start career_end" if "career_start" in self.inputs else (" career_length" if "career_length" in self.inputs else "")
        q = """query($pf: PerformerFilterType) { findPerformers(performer_filter: $pf, filter: {per_page: -1, sort: "scenes_count",
               direction: DESC}) { performers { %s%s } } }""" % (self.PFIELDS, extra)
        first = []
        if parent:   # performers without a cup tag first
            first = self.s.gql(q, {"pf": dict(base, tags={"value": [parent], "modifier": "EXCLUDES", "depth": -1})})["findPerformers"]["performers"]
        rest = self.s.gql(q, {"pf": base or None})["findPerformers"]["performers"]
        seen, out = set(), []
        for p in first + rest:
            if p["id"] in seen or p["id"] in recent:
                continue
            seen.add(p["id"]); out.append(p)
        return out[: self.max], len({p["id"] for p in first + rest})

    def has_cup_tag(self, p, parent):
        return any(t["id"] == parent or any(x["id"] == parent for x in t.get("parents") or []) for t in p.get("tags") or [])

    def build_update(self, p, st, url):
        inp, notes = {"id": p["id"]}, []

        def put(field, value, current):
            if value in (None, "") or field not in self.inputs:
                return
            if current not in (None, "", 0) and not self.overwrite:
                return
            if str(current or "") == str(value):
                return
            inp[field] = value
            notes.append(f"{field}={value}")

        g = GENDERS.get((st.get("Gender") or "").strip().lower())
        put("gender", g, p.get("gender"))
        put("birthdate", st.get("Birth date"), p.get("birthdate"))
        put("country", NATION.get((st.get("Country") or "").strip().lower()), p.get("country"))
        h = re.search(r"\(([\d.]+)\s*cm\)", st.get("Height") or "")
        put("height_cm", int(round(float(h.group(1)))) if h else None, p.get("height_cm"))
        for lab, fld in (("Hair Color", "hair_color"), ("Eye Color", "eye_color"), ("Ethnicity", "ethnicity")):
            v = (st.get(lab) or "").strip()
            put(fld, v.title() if v else None, p.get(fld))
        bt = (st.get("Breast Type") or "").strip().lower()
        put("fake_tits", {"natural": "Natural", "fake": "Fake", "enhanced": "Fake"}.get(bt), p.get("fake_tits"))
        car = re.match(r"\s*(\d{4})\s*[\u2013\-]\s*(\d{4}|present)?", st.get("Career") or "", re.I)
        if car:
            if "career_start" in self.inputs:
                put("career_start", int(car.group(1)), p.get("career_start"))
                if car.group(2) and car.group(2).isdigit():
                    put("career_end", int(car.group(2)), p.get("career_end"))
            elif "career_length" in self.inputs:
                put("career_length", f"{car.group(1)} - {car.group(2) if car.group(2) and car.group(2).isdigit() else ''}".strip(), p.get("career_length"))
        cup = cup_of(st)
        meas = (st.get("Measurements") or "").strip()
        mm = re.match(r"^(\d{2,3})([A-N]{0,4})-(\d{2,3})-(\d{2,3})$", meas, re.I)
        if mm:
            full = f"{mm.group(1)}{(mm.group(2) or cup or '').upper()}-{mm.group(3)}-{mm.group(4)}"
            cur = p.get("measurements") or ""
            if not cur.strip() or self.overwrite or (not re.search(r"[A-Za-z]", cur) and re.search(r"[A-Z]", full)):
                if cur != full:
                    inp["measurements"] = full; notes.append(f"measurements={full}")
        if url not in (p.get("urls") or []) and "urls" in self.inputs:
            inp["urls"] = (p.get("urls") or []) + [url]
        if self.custom and "custom_fields" in self.inputs:
            cf = {"babesbio_" + re.sub(r"[^a-z0-9]+", "_", k.lower()).strip("_"): v for k, v in st.items() if v}
            cf["babesbio_url"] = url
            cf["babesbio_checked"] = dt.date.today().isoformat()
            inp["custom_fields"] = {"partial": cf}
        return inp, notes, cup

    def update(self, p, url, st):
        parent = self.tag_id(PARENT)
        inp, notes, cup = self.build_update(p, st, url)
        if cup and not self.has_cup_tag(p, parent):
            tid = self.tag_id(PREFIX + CONVERT.get(cup, cup), parent)
            if tid:
                inp["tag_ids"] = [t["id"] for t in p.get("tags") or []] + [tid]
            notes.insert(0, f"cup {CONVERT.get(cup, cup)}")
            self.stats["cup_tags"] += 1
        self.stats["fields"] += len([n for n in notes if "=" in n])
        info(f"  {p['name']}: " + (", ".join(notes) if notes else "nothing new") + f"  ({url})")
        if not self.dry and len(inp) > 1:
            self.s.gql("mutation($i: PerformerUpdateInput!) { performerUpdate(input: $i) { id } }", {"i": inp})
        self.stats["updated"] += 1 if notes else 0

    def remember(self, pid, result, url=""):
        if not self.dry:
            self.c.execute("INSERT OR REPLACE INTO checked VALUES (?,?,?,?)", (pid, result, url or "", dt.datetime.now().isoformat()))
            self.c.commit()

    def run(self):
        todo, total = self.candidates()
        info(f"Babesbio stats{' (DRY RUN)' if self.dry else ''}: {total:,} performers, checking {len(todo):,} "
             f"(no cup tag first; each one is re-read after {self.recheck} days)")
        for i, p in enumerate(todo):
            progress(i / max(len(todo), 1))
            self.stats["checked"] += 1
            try:
                url, page = self.page_for(p)
                if not url:
                    self.stats["notfound"] += 1
                    self.remember(p["id"], "notfound")
                else:
                    self.update(p, url, parse_stats(page))
                    self.remember(p["id"], "read", url)
            except Blocked as e:
                error(f"babesbio.com is blocking requests ({e}) - stopping; try again later or raise 'Pause between performers'")
                break
            except Exception as e:  # noqa: BLE001
                self.stats["errors"] += 1
                warn(f"  {p['name']}: {e}")
            time.sleep(self.delay)
        st = self.stats
        info(f"Done: {st['checked']} checked - {st['updated']} updated ({st['cup_tags']} cup tags, {st['fields']} Stash fields), "
             f"{st['notfound']} not on babesbio, {st['errors']} errors")

    def test(self):
        name = (self.cfg.get("testPerformer") or "Riley Reid").strip()
        extra = " career_start career_end" if "career_start" in self.inputs else (" career_length" if "career_length" in self.inputs else "")
        d = self.s.gql("""query($n: String!) { findPerformers(performer_filter: {name: {value: $n, modifier: EQUALS}}) {
                performers { %s%s } } }""" % (self.PFIELDS, extra), {"n": name})["findPerformers"]["performers"]
        p = d[0] if d else {"id": "-", "name": name, "urls": [], "alias_list": [], "tags": []}
        url, page = self.page_for(p)
        os.makedirs(LOGDIR, exist_ok=True)
        if not url:
            info(f"Test {name}: no babesbio page found ({self.template.replace('{slug}', slug(name))} and search)")
            return
        with open(os.path.join(LOGDIR, "test-page.html"), "w", encoding="utf-8") as f:
            f.write(page)
        st = parse_stats(page)
        info(f"Test {name}: {url}")
        for k, v in st.items():
            info(f"    {k}: {v}")
        inp, notes, cup = self.build_update(p, st, url)
        info(f"  cup tag: {PREFIX + CONVERT.get(cup, cup) if cup else 'none'}; would set: {', '.join(notes) or 'nothing (fields already filled)'}"
             + ("" if d else " (performer not in Stash)"))
        info(f"Saved: {LOGDIR}/test-page.html")


def main():
    data = json.loads(sys.stdin.read() or "{}")
    stash = Stash(data.get("server_connection") or {})
    mode = (data.get("args") or {}).get("mode", "run")
    lock = open(os.path.join(HERE, ".cup-size-babesbio.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        info("Babesbio stats is already running - skipped")
        print(json.dumps({"output": "busy"}))
        return
    try:
        if mode == "reset":
            c = sqlite3.connect(DB)
            c.execute("CREATE TABLE IF NOT EXISTS checked (performer_id TEXT PRIMARY KEY, result TEXT, url TEXT, checked TEXT)")
            c.execute("DELETE FROM checked")
            c.commit()
            info("History cleared - the next runs read every performer again")
        else:
            r = Run(stash, stash.settings())
            (r.test if mode == "test" else r.run)()
    except Exception as e:  # noqa: BLE001
        error(f"Babesbio stats: {e}")
        print(json.dumps({"error": str(e)}))
        return
    print(json.dumps({"output": "ok"}))


if __name__ == "__main__":
    main()
