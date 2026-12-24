#!/usr/bin/env python3
"""
Performer Image Search - Multi-Source Image Search Backend
Searches multiple adult image sources and combines results.
Supports mainstream, JAV, male, and trans performers.

Sources (configurable in Settings > Plugins):
1. Babepedia - Female performers, curated photos
2. PornPics - Mainstream performers (incl. male)
3. FreeOnes - Large database with male and trans performers
4. EliteBabes - Female performers, high-quality photosets
5. Boobpedia - Female performers, wiki-style
6. JavDatabase - Japanese adult video performers
7. DuckDuckGo Images - General image search fallback (SafeSearch off)

Uses only Python standard library - no pip dependencies.
"""

import collections
import concurrent.futures
import http.client
import ipaddress
import json
import os
import re
import socket
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from html import unescape

# Import Stash-compatible logging
import log

# A current desktop Chrome. Sites behind Cloudflare treat old or non-browser user
# agents as bots, so bump the version now and then.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)

# Headers sent with every request (see _fetch)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

# Each source gets this long in total (index page plus galleries)
SOURCE_BUDGET_SECONDS = 25
# No single socket operation waits longer than this
REQUEST_TIMEOUT_SECONDS = 10
# Gallery pages fetched at the same time, per source
GALLERY_WORKERS = 4

# Markup of Cloudflare's "checking your browser" challenge page. Cloudflare sends that
# page with HTTP 403 or 503 (and a "cf-mitigated: challenge" header), never with 200,
# so only error responses are checked: a normal page may contain the same words.
CLOUDFLARE_CHALLENGE_MARKERS = ("/cdn-cgi/challenge-platform/", "_cf_chl_opt", "<title>Just a moment...</title>")

# Image hosts each scraper returns. The Stash server fetches the chosen URL itself
# (performerUpdate image:), so results pointing anywhere else are dropped.
SOURCE_IMAGE_HOSTS = {
    "Babepedia": {"www.babepedia.com"},
    "FreeOnes": {"thumbs.freeones.com", "ch-thumbs.freeones.com", "img.freeones.com"},
    "PornPics": {"cdni.pornpics.com"},
    "EliteBabes": {"cdn.elitebabes.com"},
    "Boobpedia": {"www.boobpedia.com"},
    "JavDatabase": {"www.javdatabase.com"},
    "HDPornPics": {"cdni.hdpornpics.com"},
    "HotPornPhotos": {"cdnth.hotpornphotos.com"},
    "PornPicturesHQ": {"cdn.pornpictureshq.com", "cdncontent.xxxwaffle.com"},
    "GlamFap": {"cdn.glamfap.com"},
    "BabeSource": {"babesource.com", "media.babesource.com"},
    "PicsX": {"www.pics-x.com", "pics-x.com"},
    # kljw.9: stash-box performer images
    "StashDB": {"cdn.stashdb.org", "stashdb.org"},
    "ThePornDB": {"cdn.metadataapi.net", "thumb.metadataapi.net", "cdn.theporndb.net", "thumb.theporndb.net",
                  "theporndb.net", "api.theporndb.net"},
}

# Sources whose images come from arbitrary sites. Only public hosts are allowed.
OPEN_WEB_SOURCES = {"DuckDuckGo"}

LOCAL_HOST_SUFFIXES = (".localhost", ".local", ".lan", ".internal", ".home.arpa", ".localdomain")


def _is_public_host(host):
    """True if host looks like an internet host rather than this machine or the LAN."""
    if not host or host == "localhost" or host.endswith(LOCAL_HOST_SUFFIXES):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    # Single-label names only resolve on a LAN. A numeric or hex last label is IPv4
    # shorthand (127.1, 0x7f.1) that some resolvers accept; no real TLD looks like that.
    last_label = host.rsplit(".", 1)[-1]
    return "." in host and not re.fullmatch(r"\d+|0x[0-9a-f]*", last_label)


def is_allowed_image_url(url, source):
    """Check that the Stash server may be asked to fetch this image URL for this source."""
    try:
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if source in SOURCE_IMAGE_HOSTS:
        return host in SOURCE_IMAGE_HOSTS[source]
    if source in OPEN_WEB_SOURCES:
        return _is_public_host(host)
    return False


def drop_disallowed_hosts(results, label):
    """Remove results whose image or thumbnail URL fails is_allowed_image_url.

    Returns (kept results, number dropped).
    """
    allowed = []
    for result in results:
        source = result.get("source")
        urls = [result.get("image", "")]
        if result.get("thumbnail"):
            urls.append(result["thumbnail"])
        if all(is_allowed_image_url(u, source) for u in urls):
            allowed.append(result)
    dropped = len(results) - len(allowed)
    if dropped:
        log.LogWarning(f"[{label}] Dropped {dropped} images from unexpected hosts")
    return allowed, dropped


# --- Fetching -----------------------------------------------------------------
#
# Every request goes through _fetch, which enforces a deadline and turns each kind
# of failure into one of the exceptions below. Scrapers return a SourceResult or
# raise; search_single_source turns the outcome into a status for the UI.


class SourceError(Exception):
    """A source could not be searched. The message is shown to the user."""

    result_status = "error"


class SourceTimeout(SourceError):
    """The deadline passed, or the site stopped answering."""

    result_status = "timeout"


class SourceBlocked(SourceError):
    """The site refused us: HTTP 403 or 429, or a Cloudflare challenge (sent with 403 or 503)."""

    result_status = "blocked"


class SourceHTTPError(SourceError):
    """The site answered with an HTTP status other than 200."""

    def __init__(self, status, url=""):
        self.status = status
        self.url = url
        super().__init__(f"{_host(url) or 'The site'} returned HTTP {status}")


class SourceNotFound(SourceHTTPError):
    """HTTP 404. On a performer page it means the site has no such performer."""

    def __init__(self, url=""):
        super().__init__(404, url)


class SourceResult(list):
    """A scraper's results (it is the list of results) plus what went wrong on the way.

    warnings are user-facing notes about pages that were skipped; partial is True
    when some pages failed, so the results are incomplete.
    """

    def __init__(self, results=(), warnings=(), partial=False):
        super().__init__(results)
        self.warnings = list(warnings)
        self.partial = partial


def _now():
    """The clock deadlines are measured on (tests replace it)."""
    return time.monotonic()


def _default_deadline(deadline):
    return deadline if deadline is not None else _now() + SOURCE_BUDGET_SECONDS


def _host(url):
    try:
        return urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        return ""


def _is_cloudflare_challenge(headers, body):
    """True when an error response is Cloudflare's challenge: its header, or its page."""
    mitigated = headers.get("cf-mitigated", "") if headers is not None else ""
    if mitigated.strip().lower() == "challenge":
        return True
    return any(marker in body for marker in CLOUDFLARE_CHALLENGE_MARKERS)


def _fetch(url, deadline, headers=None, raw=False, max_bytes=0, data=None):
    """GET url and return the body as text. This is the only place requests are made.

    Sends HEADERS plus any extra headers. deadline is a _now() value: no socket
    operation waits longer than REQUEST_TIMEOUT_SECONDS or past it.

    Raises SourceTimeout (the deadline passed or the site stopped answering),
    SourceBlocked (HTTP 403 or 429, or a Cloudflare challenge, which comes with 403 or
    503), SourceNotFound (HTTP 404), SourceHTTPError (any other status but 200) or
    SourceError (the site could not be reached). A 200 page is returned as it is,
    whatever it says. raw=True returns the bytes (also for 206 Partial Content), at most
    max_bytes of them when that is set (kljw.2: image size probes with a Range header).
    """
    host = _host(url) or url
    remaining = deadline - _now()
    if remaining <= 0:
        raise SourceTimeout(f"Ran out of time before fetching {host}")
    request = urllib.request.Request(url, headers={**HEADERS, **(headers or {})}, data=data)   # data -> POST (kljw.9 GraphQL)
    try:
        with urllib.request.urlopen(request, timeout=min(REQUEST_TIMEOUT_SECONDS, remaining)) as response:
            status = response.status
            # read1 returns whatever has arrived; read(n) would wait for all n bytes,
            # so a slow site could hold the download far past the deadline
            read = getattr(response, "read1", None) or (lambda size: response.read(min(size, 8192)))
            chunks = []
            while True:
                chunk = read(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                if max_bytes and sum(map(len, chunks)) >= max_bytes:
                    break
                if _now() > deadline:
                    raise SourceTimeout(f"{host} did not finish sending in time")
    except urllib.error.HTTPError as e:
        try:
            body = e.read(65536).decode("utf-8", errors="ignore")
        except Exception:
            body = ""
        if e.code == 404:
            raise SourceNotFound(url) from None
        if _is_cloudflare_challenge(e.headers, body):
            raise SourceBlocked(f"{host} answered with a Cloudflare challenge page (HTTP {e.code})") from None
        if e.code in (403, 429):
            raise SourceBlocked(f"{host} blocked the request (HTTP {e.code})") from None
        raise SourceHTTPError(e.code, url) from None
    except urllib.error.URLError as e:
        if isinstance(e.reason, (socket.timeout, TimeoutError)):
            raise SourceTimeout(f"{host} did not answer in time") from None
        raise SourceError(f"Could not reach {host}: {e.reason}") from None
    except (socket.timeout, TimeoutError):  # the same class from Python 3.10
        raise SourceTimeout(f"{host} did not answer in time") from None
    except (OSError, http.client.HTTPException) as e:
        raise SourceError(f"Could not read from {host}: {e}") from None

    if status != 200 and not (raw and status == 206):
        raise SourceHTTPError(status, url)
    if raw:
        return b"".join(chunks)[:max_bytes or None]
    return b"".join(chunks).decode("utf-8", errors="ignore")


def _fetch_performer_page(label, name, url, deadline):
    """Fetch a source's page for the performer; None when the site has no such page (404)."""
    log.LogDebug(f"[{label}] Fetching: {url}")
    try:
        return _fetch(url, deadline)
    except SourceNotFound:
        log.LogDebug(f"[{label}] Performer not found: {name}")
        return None


def _fetch_all(urls, deadline):
    """Fetch urls in parallel, GALLERY_WORKERS at a time, until the deadline.

    Returns a list in the order of urls holding each page's text, or the SourceError
    it failed with. Pages still loading at the deadline count as SourceTimeout; their
    threads are left to finish on their own, which _fetch's deadline makes quick.
    """
    if not urls:
        return []
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=GALLERY_WORKERS)
    try:
        futures = [executor.submit(_fetch, url, deadline) for url in urls]
        concurrent.futures.wait(futures, timeout=max(0.0, deadline - _now()))
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    pages = []
    for url, future in zip(urls, futures):
        if future.cancelled() or not future.done():
            pages.append(SourceTimeout(f"{_host(url)} did not answer in time"))
            continue
        error = future.exception()
        if error is None:
            pages.append(future.result())
        elif isinstance(error, SourceError):
            pages.append(error)
        else:
            pages.append(SourceError(f"{type(error).__name__}: {error}"))
    return pages


def _page_failures(pages, noun):
    """Summarize the failed entries of pages (from _fetch_all) for the user.

    Returns (warnings, error): one warning per kind of failure, and the error to raise
    when every page failed (None otherwise).
    """
    failures = [page for page in pages if isinstance(page, SourceError)]
    if not failures:
        return [], None
    total = len(pages)
    timeouts = [f for f in failures if isinstance(f, SourceTimeout)]
    others = [f for f in failures if not isinstance(f, SourceTimeout)]
    warnings = []
    if timeouts:
        warnings.append(f"{len(timeouts)} of {total} {noun} timed out")
    if others:
        warnings.append(f"{len(others)} of {total} {noun} failed to load ({others[0]})")
    if len(failures) < total:
        return warnings, None

    blocked = [f for f in failures if isinstance(f, SourceBlocked)]
    if blocked:
        return warnings, SourceBlocked(f"None of the {total} {noun} loaded ({blocked[0]})")
    if not others:
        return warnings, SourceTimeout(f"None of the {total} {noun} loaded in time")
    return warnings, SourceError(f"None of the {total} {noun} loaded ({others[0]})")


def _gallery_pages(label, urls, deadline):
    """Fetch gallery pages in parallel; returns (the loaded pages in url order, warnings, error).

    error is set only when every page failed (see _page_failures).
    """
    log.LogDebug(f"[{label}] Fetching {len(urls)} galleries")
    pages = _fetch_all(urls, deadline)
    for url, page in zip(urls, pages):
        if isinstance(page, SourceError):
            log.LogDebug(f"[{label}] Skipped {url}: {page}")
    warnings, error = _page_failures(pages, "galleries")
    for warning in warnings:
        log.LogWarning(f"[{label}] {warning}")
    loaded = [page for page in pages if not isinstance(page, SourceError)]
    return loaded, warnings, error


def search_babepedia(name, max_results=50, deadline=None):
    """
    Search Babepedia for performer images.

    Pulls the performer's profile photos plus the gallery preview images that
    Babepedia lists on the main /babe/<name> page. The numbered gallery pages
    are JS/ad-rendered and not worth following, so we harvest the gallery
    preview thumbnails (/galleries-thumbs/<gallery>/NN.jpg) shown on the profile
    and map each to its full-size image under /galleries/.

    Note: Babepedia sits behind Cloudflare and may refuse server, VPN or datacenter
    addresses. That raises SourceBlocked, which search_single_source reports to the
    UI as the source's "blocked" status.
    """
    deadline = _default_deadline(deadline)
    # Babepedia uses underscores in URLs
    url_name = name.replace(" ", "_")
    url = f"https://www.babepedia.com/babe/{urllib.parse.quote(url_name)}"
    html = _fetch_performer_page("Babepedia", name, url, deadline)
    if html is None:
        return SourceResult()

    results = []
    seen = set()

    # 1. Profile photos: href="/pics/Name.jpg" (full-size; *_thumb3.jpg are thumbs)
    for match in re.findall(r'href="(/pics/[^"]+\.jpg)"', html):
        if "_thumb" in match or match in seen:
            continue
        seen.add(match)
        image_url = f"https://www.babepedia.com{match}"
        thumb_url = image_url.replace(".jpg", "_thumb3.jpg")
        results.append({
            "thumbnail": thumb_url,
            "image": image_url,
            "title": f"{name} - Babepedia",
            "source": "Babepedia",
            "width": 0,
            "height": 0,
        })

    # 2. Gallery previews: "/galleries-thumbs/<gallery>/NN.jpg". The full-size
    #    image lives at the same path under "/galleries/".
    for thumb in re.findall(r'["\'](/galleries-thumbs/[^"\']+\.jpg)["\']', html):
        if thumb in seen:
            continue
        seen.add(thumb)
        thumb_url = f"https://www.babepedia.com{thumb}"
        image_url = thumb_url.replace("/galleries-thumbs/", "/galleries/")
        results.append({
            "thumbnail": thumb_url,
            "image": image_url,
            "title": f"{name} - Babepedia",
            "source": "Babepedia",
            "width": 0,
            "height": 0,
        })

    log.LogInfo(f"[Babepedia] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results])


def _positive_int(value):
    """value as a positive int (JSON numbers or digit strings), else 0."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    return value if isinstance(value, int) and value > 0 else 0


def _json_ld_objects(html):
    """The objects in a page's JSON-LD script blocks: each top-level object, and each one
    listed in an "@graph". Blocks that do not parse are skipped."""
    objects = []

    def add(data):
        if isinstance(data, list):
            for item in data:
                add(item)
        elif isinstance(data, dict):
            objects.append(data)
            add(data.get("@graph"))

    for text in re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            add(json.loads(text))
        except ValueError:
            continue
    return objects


def _json_ld_is(obj, type_name):
    """True when a JSON-LD object's @type is type_name, or a list that holds it."""
    types = obj.get("@type")
    return type_name in types if isinstance(types, list) else types == type_name


def _is_freeones_crop(url):
    """True for a FreeOnes image URL that cuts the photo down rather than just resizing it.

    FreeOnes images are resized by URL: "/350x350/center/middle/" crops to that box,
    "/290x100:744x554/" cuts out a region, while "/1440x0/" (one side 0) and
    "/fit-in/0x230/" keep the whole photo.
    """
    if re.search(r"/\d+x\d+:\d+x\d+/", url):
        return True
    box = re.search(r"/(fit-in/)?(\d+)x(\d+)/", url)
    return bool(box) and not box.group(1) and "0" not in box.group(2, 3)


# An unlocked photo on a FreeOnes gallery page: <a data-id href=".../1440x0/..." data-size="WxH">
# around a square crop. Other links (sponsors, related galleries) have no data-id.
FREEONES_PHOTO_LINK = re.compile(r'<a\b(?=[^>]*\sdata-id=)[^>]*>')


def _freeones_linked_photos(html):
    """(image, image, width, height) for each unlocked photo the page links full size.

    width and height are the linked copy's (data-size); there is no small uncropped
    copy to use as the thumbnail. Crops and links to other media are skipped.
    """
    photos = []
    for tag in FREEONES_PHOTO_LINK.findall(html):
        href = re.search(r'\shref="([^"]+)"', tag)
        kind = re.search(r'\sdata-type="([^"]*)"', tag)
        if not href or (kind and kind.group(1) != "photo"):
            continue
        image = unescape(href.group(1))
        if not image.startswith(("https://", "http://")) or _is_freeones_crop(image):
            continue
        size = re.search(r'\sdata-size="(\d+)x(\d+)"', tag)
        width, height = (int(size.group(1)), int(size.group(2))) if size else (0, 0)
        photos.append((image, image, width, height))
    return photos


def _freeones_gallery_photos(html):
    """(image, thumbnail, width, height) for each photo of a FreeOnes gallery page.

    The page shows only a few photos, as square crops, but its JSON-LD ImageGallery
    lists every one: url is the whole photo resized to 1440px wide, thumbnailUrl a
    small uncropped copy, width and height the original size. Photos listed only as
    a crop are skipped. A page without a usable ImageGallery falls back to the
    unlocked photos it links (see _freeones_linked_photos).
    """
    photos = []
    for obj in _json_ld_objects(html):
        if not _json_ld_is(obj, "ImageGallery"):
            continue
        for media in obj.get("associatedMedia") or []:
            if not isinstance(media, dict):
                continue
            image = media.get("url")
            if not isinstance(image, str) or not image or _is_freeones_crop(image):
                continue
            thumbnail = media.get("thumbnailUrl")
            if not isinstance(thumbnail, str) or not thumbnail:
                thumbnail = image
            photos.append((image, thumbnail, _positive_int(media.get("width")), _positive_int(media.get("height"))))
    return photos or _freeones_linked_photos(html)


def search_freeones(name, max_results=200, max_galleries=20, deadline=None):
    """
    Search FreeOnes for performer images.
    FreeOnes has extensive photo galleries for performers.
    Fetches the gallery list, then reads each gallery's photo list (see
    _freeones_gallery_photos); the rest of a gallery page is other performers,
    sponsors and crops.
    """
    deadline = _default_deadline(deadline)
    # FreeOnes uses hyphens in URLs
    url_name = name.lower().replace(" ", "-")
    base_url = f"https://www.freeones.com/{urllib.parse.quote(url_name)}/photos"
    html = _fetch_performer_page("FreeOnes", name, base_url, deadline)
    if html is None:
        return SourceResult()

    # Gallery links, format /performer-name/photos/gallery-slug, deduplicated in page order
    gallery_pattern = rf'href="(/{re.escape(url_name)}/photos/[^"]+)"'
    gallery_paths = list(dict.fromkeys(re.findall(gallery_pattern, html)))
    gallery_urls = [f"https://www.freeones.com{path}" for path in gallery_paths][:max_galleries]
    log.LogInfo(f"[FreeOnes] Found {len(gallery_paths)} unique galleries for: {name}")

    pages, warnings, error = _gallery_pages("FreeOnes", gallery_urls, deadline)

    results = []
    seen_images = set()
    for page in pages:
        for image_url, thumb_url, width, height in _freeones_gallery_photos(page):
            if image_url in seen_images:
                continue
            seen_images.add(image_url)
            results.append({
                "thumbnail": thumb_url,
                "image": image_url,
                "title": f"{name} - FreeOnes",
                "source": "FreeOnes",
                "width": width,
                "height": height,
            })

    if error and not results:
        raise error
    log.LogInfo(f"[FreeOnes] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results], warnings, partial=bool(warnings))


def search_pornpics(name, max_results=200, max_galleries=20, deadline=None):
    """
    Search PornPics for performer images.
    PornPics has extensive galleries organized by performer.
    Extracts gallery set IDs from performer page, then drills into each gallery.
    """
    deadline = _default_deadline(deadline)
    # PornPics uses hyphens and lowercase
    url_name = name.lower().replace(" ", "-")
    base_url = f"https://www.pornpics.com/pornstars/{urllib.parse.quote(url_name)}/"
    html = _fetch_performer_page("PornPics", name, base_url, deadline)
    if html is None:
        return SourceResult()

    results = []
    seen_images = set()

    # Get profile image first
    profile_pattern = r'(https://cdni\.pornpics\.com/models/[^"\']+\.jpg)'
    for img_url in re.findall(profile_pattern, html)[:1]:
        seen_images.add(img_url)
        results.append({
            "thumbnail": img_url,
            "image": img_url.replace("/460/", "/1280/"),
            "title": f"{name} - PornPics Profile",
            "source": "PornPics",
            "width": 0,
            "height": 0,
        })

    # Extract gallery set IDs from image URLs on the performer page
    # Format: /460/7/91/67655164/67655164_004_98f9.jpg
    # The 8-digit number (67655164) is the gallery/set ID. Deduplicated in page
    # order, so the cap takes the galleries the site lists first.
    gallery_ids = list(dict.fromkeys(re.findall(r'/(\d{8})/\d{8}_', html)))
    log.LogDebug(f"[PornPics] Found {len(gallery_ids)} unique gallery IDs for: {name}")
    gallery_urls = [f"https://www.pornpics.com/galleries/{gid}/" for gid in gallery_ids[:max_galleries]]

    pages, warnings, error = _gallery_pages("PornPics", gallery_urls, deadline)

    # Each photo links the 1280px image and shows the 460px one
    pattern = r'(https://cdni\.pornpics\.com/(?:460|1280)/[^"\'>\s]+\.jpg)'
    for page in pages:
        for img_url in re.findall(pattern, page):
            # Use 460 as thumbnail, 1280 as full
            thumb_url = img_url.replace("/1280/", "/460/")
            image_url = img_url.replace("/460/", "/1280/")
            if image_url in seen_images:
                continue
            seen_images.add(image_url)

            results.append({
                "thumbnail": thumb_url,
                "image": image_url,
                "title": f"{name} - PornPics",
                "source": "PornPics",
                "width": 0,
                "height": 0,
            })

    if error and not results:
        raise error
    log.LogInfo(f"[PornPics] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results], warnings, partial=bool(warnings))


# A gallery tile on an EliteBabes model page: a <figure> whose first link is the gallery,
# https://www.elitebabes.com/<slug>/. The other figures link /model/<name>/ or hold ads.
ELITEBABES_GALLERY_TILE = re.compile(r'<figure[^>]*>\s*<a href="(https://www\.elitebabes\.com/[a-z0-9-]+/)"')

# A photo on an EliteBabes gallery page: a link to the full-size file under the gallery's
# content id, with data-width and data-height, around the _w400 copy.
ELITEBABES_PHOTO_LINK = re.compile(
    r'<a href="(https://cdn\.elitebabes\.com/content/(\d+)/[^"/]+\.jpg)"([^>]*)>'
    r'(?:\s*<img\b[^>]*?\ssrc="(https://cdn\.elitebabes\.com/[^"]+)")?'
)


def _elitebabes_gallery_photos(html):
    """(image, thumbnail, width, height) for each of the gallery's own photos on its page.

    Only photo links with a size count, and only those under the content id most of
    them share: the page's related galleries, collections and /content/lists/ images
    are other sets, often of other performers.
    """
    links = []
    for image, content_id, attrs, thumbnail in ELITEBABES_PHOTO_LINK.findall(html):
        width = re.search(r'\sdata-width="(\d+)"', attrs)
        height = re.search(r'\sdata-height="(\d+)"', attrs)
        if width and height:
            thumbnail = thumbnail or re.sub(r"\.jpg$", "_w400.jpg", image)
            links.append((content_id, (image, thumbnail, int(width.group(1)), int(height.group(1)))))
    if not links:
        return []
    gallery_id = collections.Counter(content_id for content_id, _ in links).most_common(1)[0][0]
    return [photo for content_id, photo in links if content_id == gallery_id]


def search_elitebabes(name, max_results=100, max_galleries=10, deadline=None):
    """
    Search EliteBabes for performer images.
    EliteBabes has high-quality photosets with multiple size options.
    URL format: https://cdn.elitebabes.com/content/XXXXXX/filename_w400.jpg
    Sizes: _w200, _w400, _w600, _w800, or no suffix for full size (~400KB).
    Reads the gallery tiles on the model page, then each gallery's own photos
    (see _elitebabes_gallery_photos).
    """
    deadline = _default_deadline(deadline)
    # EliteBabes uses hyphens and lowercase
    url_name = name.lower().replace(" ", "-")
    base_url = f"https://www.elitebabes.com/model/{urllib.parse.quote(url_name)}/"
    html = _fetch_performer_page("EliteBabes", name, base_url, deadline)
    if html is None:
        return SourceResult()

    # Deduplicated in page order, so the cap takes the galleries the site lists first
    gallery_links = list(dict.fromkeys(ELITEBABES_GALLERY_TILE.findall(html)))
    gallery_urls = gallery_links[:max_galleries]
    log.LogDebug(f"[EliteBabes] Found {len(gallery_links)} gallery links")

    pages, warnings, error = _gallery_pages("EliteBabes", gallery_urls, deadline)

    results = []
    seen_images = set()
    for page in pages:
        for image_url, thumb_url, width, height in _elitebabes_gallery_photos(page):
            if image_url in seen_images:
                continue
            seen_images.add(image_url)
            results.append({
                "thumbnail": thumb_url,
                "image": image_url,
                "title": f"{name} - EliteBabes",
                "source": "EliteBabes",
                "width": width,
                "height": height,
            })

    if error and not results:
        raise error
    log.LogInfo(f"[EliteBabes] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results], warnings, partial=bool(warnings))

# ----------------------------------------------------------------------------- HDPornPics
# A PornPics sister site: https://hdpornpics.com/pornstars/<name-with-hyphens>/ lists gallery
# tiles linking https://hdpornpics.com/pics/<slug>-<id>/; a gallery links each 1280px photo
# (cdni.hdpornpics.com/1280/...) and shows the 460px one. Checked 2026-12-17.
HDPORNPICS_GALLERY_LINK = re.compile(r"""href=['"](https://hdpornpics\.com/pics/[a-z0-9-]+-\d+/)['"]""")
HDPORNPICS_PHOTO = re.compile(r"""(https://cdni\.hdpornpics\.com/(?:460|1280)/[^"'>\s]+\.jpg)""")
HDPORNPICS_MODEL = re.compile(r"""(https://cdni\.hdpornpics\.com/models/[^"'>\s]+\.jpg)""")


def search_hdpornpics(name, max_results=200, max_galleries=20, deadline=None):
    """Search HDPornPics: the performer page's galleries, then each gallery's photos."""
    deadline = _default_deadline(deadline)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    try:
        html = _fetch_performer_page("HDPornPics", name, f"https://hdpornpics.com/pornstars/{urllib.parse.quote(slug)}/", deadline)
    except SourceHTTPError as e:
        if e.status != 410:                                       # unknown performers get "410 Gone"
            raise
        html = None
    if html is None:
        return SourceResult()

    gallery_urls = list(dict.fromkeys(HDPORNPICS_GALLERY_LINK.findall(html)))
    log.LogDebug(f"[HDPornPics] Found {len(gallery_urls)} galleries for: {name}")
    pages, warnings, error = _gallery_pages("HDPornPics", gallery_urls[:max_galleries], deadline)

    # profile photo: cdni.hdpornpics.com/models/<initial>/<first_last>.jpg - only this performer's,
    # galleries with several performers show the others' too
    own_model = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") + ".jpg"
    results, seen = [], set()
    for page in pages:
        for model in [u for u in HDPORNPICS_MODEL.findall(page) if u.rsplit("/", 1)[-1] == own_model][:1]:
            if model not in seen:
                seen.add(model)
                results.insert(0, {"thumbnail": model, "image": model, "title": f"{name} - HDPornPics Profile",
                                   "source": "HDPornPics", "width": 0, "height": 0})
        for url in HDPORNPICS_PHOTO.findall(page):
            image = url.replace("/460/", "/1280/")
            if image in seen:
                continue
            seen.add(image)
            results.append({"thumbnail": image.replace("/1280/", "/460/"), "image": image, "title": f"{name} - HDPornPics",
                            "source": "HDPornPics", "width": 0, "height": 0})

    if error and not results:
        raise error
    log.LogInfo(f"[HDPornPics] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results], warnings, partial=bool(warnings))


# ----------------------------------------------------------------------------- HotPornPhotos
# https://www.hotpornphotos.com/pornstars/<First+Last> (any case) links galleries /gallery/<slug>-<id>/;
# a gallery links each full photo (cdnth.hotpornphotos.com/thumbs/.../<x>big.jpg) around its
# thumbnail (<x>.jpg). Checked 2026-12-17.
HOTPORNPHOTOS_GALLERY_LINK = re.compile(r"""href=['"](/gallery/[^'"]+?-\d+/)['"]""")
HOTPORNPHOTOS_PHOTO = re.compile(r"""href=['"](https://cdnth\.hotpornphotos\.com/thumbs/[^'"]+?big\.jpg)['"]""")
# the thumbnail inside the same link (sometimes under /thumbs/alt/, so it can't be derived from the big file)
HOTPORNPHOTOS_PAIR = re.compile(
    r"""href=['"](https://cdnth\.hotpornphotos\.com/thumbs/[^'"]+?big\.jpg)['"][^>]*>(?:(?!</a>).){0,600}?"""
    r"""<img\b[^>]*?\bsrc=['"](https://cdnth\.hotpornphotos\.com/[^'"]+?\.jpg)['"]""", re.S)


HOTPORNPHOTOS_WHO = re.compile(r"""class='pyre-c pyre-who' href='/pornstars/([^']+)'""")
HOTPORNPHOTOS_KEYWORDS = re.compile(r'''"keywords":"([^"]*)"''')
HOTPORNPHOTOS_H1 = re.compile(r"""<h1[^>]*>(.*?)</h1>""", re.S)


def search_hotpornphotos(name, max_results=200, max_galleries=20, deadline=None):
    """Search HotPornPhotos: the performer page's galleries, then each gallery's full photos.

    kljw.2: galleries with other performers / partner tags are skipped when 'single person only' is on, and photos
    are filtered on size (the full file's long side is 1600 px) and orientation (--r = height / width per photo).
    """
    deadline = _default_deadline(deadline)
    html = _fetch_performer_page("HotPornPhotos", name,
                                 f"https://www.hotpornphotos.com/pornstars/{urllib.parse.quote_plus(name.strip())}", deadline)
    if html is None:
        return SourceResult()

    gallery_urls = list(dict.fromkeys(
        urllib.parse.urljoin("https://www.hotpornphotos.com/", unescape(path)) for path in HOTPORNPHOTOS_GALLERY_LINK.findall(html)))
    log.LogDebug(f"[HotPornPhotos] Found {len(gallery_urls)} galleries for: {name}")
    pages, warnings, error = _gallery_pages("HotPornPhotos", gallery_urls[:max_galleries], deadline)

    results, seen, skipped = [], set(), 0
    for page in pages:
        models = [urllib.parse.unquote_plus(m) for m in HOTPORNPHOTOS_WHO.findall(page)]
        text = " ".join(HOTPORNPHOTOS_KEYWORDS.findall(page)[:1] + [re.sub(r"<[^>]+>", " ", (HOTPORNPHOTOS_H1.search(page) or [None, ""])[1])])
        if not _gallery_is_single(name, models, text):
            skipped += 1
            continue
        items = []
        for m in HOTPORNPHOTOS_PHOTO.finditer(page):             # each full photo link + what's inside it
            inner = page[m.end():m.end() + 900].split("</a>", 1)[0]
            ratio = re.search(r"--r:([\d.]+)", inner)
            thumb = re.search(r"""<img\b[^>]*?\bsrc=['"](https://cdnth\.hotpornphotos\.com/[^'"]+?\.jpg)['"]""", inner)
            if not ratio:                                         # no ratio: thumbnail width / height
                wh = re.search(r"""width=['"](\d+)['"][^>]*height=['"](\d+)['"]""", inner)
                ratio = str(int(wh.group(2)) / int(wh.group(1))) if wh and int(wh.group(1)) else "0"
            else:
                ratio = ratio.group(1)
            items.append((m.group(1), ratio, thumb.group(1) if thumb else m.group(1)[:-len("big.jpg")] + ".jpg"))
        for image, ratio, thumb in items:
            r = float(ratio or 0)                                 # height / width
            width, height = ((round(1600 / r), 1600) if r >= 1 else (1600, round(1600 * r))) if r else (0, 0)
            if image in seen or not _photo_ok(width, height):
                continue
            seen.add(image)
            results.append({"thumbnail": thumb, "image": image, "title": f"{name} - HotPornPhotos",
                            "source": "HotPornPhotos", "width": width, "height": height})
    if skipped:
        log.LogDebug(f"[HotPornPhotos] Skipped {skipped} galleries with more than one person")
    if error and not results:
        raise error
    log.LogInfo(f"[HotPornPhotos] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results], warnings, partial=bool(warnings))


# ----------------------------------------------------------------------------- PornPicturesHQ
# https://www.pornpictureshq.com/pornstars/<name-with-hyphens>/ shows 20 gallery covers; more come
# from /block/thumbs/search?q=<name-with-hyphens>&page=N. Covers are <...>_300x_.jpg on
# cdn.pornpictureshq.com or cdncontent.xxxwaffle.com; the same file exists as _1200x1200.jpg
# (fits 1200x1200). Covers of its own galleries link /hit/<id>/?url=https://www.pornpictureshq.com/galleries/<slug>/;
# those galleries link every photo as _1200x1200.jpg with data-width / data-height.
# Covers on c1.bhcont.com are 300px social-media thumbnails only and are skipped. Checked 2026-12-17.
PPHQ_COVER = re.compile(
    r"""data-src=["'](https://(?:cdn\.pornpictureshq\.com/galleries|cdncontent\.xxxwaffle\.com)/gthumb/[^"']+?)_300x_\.jpg["']""")
PPHQ_OWN_GALLERY = re.compile(r"""url=https?%3A//www\.pornpictureshq\.com/galleries/([a-z0-9-]+)/""")
PPHQ_PHOTO = re.compile(r"""<a\b[^>]*\bhref=["'](https://cdn\.pornpictureshq\.com/galleries/gthumb/[^"']+?)_1200x1200\.jpg["'][^>]*>""")
PPHQ_DIM = re.compile(r"""data-(width|height)=["'](\d+)["']""")


PPHQ_MAX_COVER_CHECKS = 80   # covers whose full-size image is checked (the rest are left out)


def search_pornpictureshq(name, max_results=150, max_pages=3, max_galleries=6, deadline=None):
    """Search PornPicturesHQ: gallery covers from the performer pages, plus the photos of its own galleries."""
    deadline = _default_deadline(deadline)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    html = _fetch_performer_page("PornPicturesHQ", name, f"https://www.pornpictureshq.com/pornstars/{urllib.parse.quote(slug)}/", deadline)
    if html is None:
        return SourceResult()

    more_urls = [f"https://www.pornpictureshq.com/block/thumbs/search?q={urllib.parse.quote(slug)}&page={n}"
                 for n in range(2, max_pages + 1)]
    more = _fetch_all(more_urls, deadline)
    listing = [html] + [p for p in more if not isinstance(p, SourceError)]
    warnings, _ = _page_failures(more, "result pages") if more else ([], None)

    own = list(dict.fromkeys(g for page in listing for g in PPHQ_OWN_GALLERY.findall(page)))
    gallery_urls = [f"https://www.pornpictureshq.com/galleries/{g}/" for g in own[:max_galleries]]
    pages, gallery_warnings, error = _gallery_pages("PornPicturesHQ", gallery_urls, deadline)
    warnings += gallery_warnings

    results, seen = [], set()
    for page in pages:                                            # full photos of its own galleries first
        for m in PPHQ_PHOTO.finditer(page):
            base, dims = m.group(1), dict(PPHQ_DIM.findall(m.group(0)))
            width, height = dims.get("width"), dims.get("height")
            image = base + "_1200x1200.jpg"
            if image in seen:
                continue
            seen.add(image)
            results.append({"thumbnail": base + "_300x_.jpg", "image": image, "title": f"{name} - PornPicturesHQ",
                            "source": "PornPicturesHQ", "width": int(width or 0), "height": int(height or 0)})
    for page in listing:                                          # then every gallery cover
        for base in PPHQ_COVER.findall(page):
            image = base + "_1200x1200.jpg"
            if image in seen:
                continue
            seen.add(image)
            results.append({"thumbnail": base + "_300x_.jpg", "image": image, "title": f"{name} - PornPicturesHQ cover",
                            "source": "PornPicturesHQ", "width": 0, "height": 0})

    # Cover full-size URLs are guessed (_300x_ -> _1200x1200); for some covers that file does not exist and the
    # preview fell back to the 300px thumbnail. Keep only covers whose full image answers (also gives the real size).
    covers = [r for r in results if r["title"].endswith(" cover")][:PPHQ_MAX_COVER_CHECKS]
    if covers:
        sizes = _probe_sizes([r["image"] for r in covers], deadline)
        good = set()
        for r in covers:
            w, h = sizes.get(r["image"], (0, 0))
            if w and h:
                r["width"], r["height"] = w, h; good.add(r["image"])
        dropped = sum(1 for r in results if r["title"].endswith(" cover") and r["image"] not in good)
        results = [r for r in results if not r["title"].endswith(" cover") or r["image"] in good]
        if dropped:
            log.LogDebug(f"[PornPicturesHQ] Dropped {dropped} covers without a full-size image")

    if error and not results:
        raise error
    log.LogInfo(f"[PornPicturesHQ] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results], warnings, partial=bool(warnings))



# ============================================================================= gallery filters (kljw.2)
# Set per request from the UI (args minSize / singleOnly / layout, see _handle_request). Used by the gallery
# sources that know (or can measure) photo sizes: GlamFap, HotPornPhotos, BabeSource.
FILTERS = {"min_size": 0, "single_only": False, "portrait_only": False}
# Words in a gallery's title / tags / keywords that mean more than one person is in it
MULTI_PERSON = re.compile(
    r"\b(?:threesome|foursome|3some|threeway|orgy|group|gangbang|gang bang|bukkake|lesbians?|girl ?on ?girl|scissoring|"
    r"couple|boyfriend|husband|stepbro\w*|stepdad|step ?son|guy|guys|man|men|bbc|interracial|blowjobs?|bj|handjob|footjob|"
    r"titjob|tit fuck|fuck\w*|sex|hardcore|anal|cowgirl|doggy\w*|missionary|riding|rides|ride|cock\w*|dick|penis|cum\w*|"
    r"creampie|facial|double penetration|dp|69|strap-?on|kissing|pussy licking|eating pussy|ass licking|rimming|"
    r"compilation|pov fuck|joi|with (?:her|his) (?:friend|girlfriend|boyfriend|bf|gf))\b", re.I)


def _norm_name(s):
    return re.sub(r"[^a-z0-9]+", " ", unescape(s or "").lower()).strip()


def _gallery_is_single(name, models, text):
    """True when the gallery's models are only this performer and its title/tags don't mention a partner."""
    if not FILTERS["single_only"]:
        return True
    if models and any(_norm_name(m) != _norm_name(name) for m in models):
        return False
    return not MULTI_PERSON.search(unescape(text or ""))


def _photo_ok(width, height):
    """HD + portrait checks; unknown sizes (0) pass only when no filter needs them."""
    if not width or not height:
        return not (FILTERS["min_size"] or FILTERS["portrait_only"])
    if FILTERS["min_size"] and max(width, height) < FILTERS["min_size"]:
        return False
    if FILTERS["portrait_only"] and width / height >= 0.9:
        return False
    return True


def _jpeg_size(data):
    """(width, height) from the first bytes of a JPEG / PNG / WebP file, else (0, 0)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        if data[12:16] == b"VP8X" and len(data) >= 30:
            return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        if data[12:16] == b"VP8 " and len(data) >= 30:
            return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
        return 0, 0
    i = 2
    while i + 9 < len(data) and data[:2] == b"\xff\xd8":
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return 0, 0


def _probe_size(url, deadline):
    """Read the first 64 KB of an image (HTTP Range) and return its (width, height); (0, 0) if unknown."""
    try:
        return _jpeg_size(_fetch(url, deadline, headers={"Range": "bytes=0-65535", "Accept": "image/*"}, raw=True, max_bytes=65536))
    except SourceError:
        return 0, 0


def _probe_sizes(urls, deadline, workers=8):
    """{url: (width, height)} for urls, measured in parallel until the deadline."""
    out = {}
    if not urls:
        return out
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
    try:
        futs = {ex.submit(_probe_size, u, deadline): u for u in urls}
        concurrent.futures.wait(futs, timeout=max(0.0, deadline - _now()))
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    for f, u in futs.items():
        out[u] = f.result() if f.done() and not f.cancelled() and f.exception() is None else (0, 0)
    return out


# ----------------------------------------------------------------------------- GlamFap
# https://glamfap.com/pornstar/<name-with-dashes>/ (404 = unknown; more at /<n>/) links galleries /gallery/<slug>-<id>/.
# A gallery: <span class="gh__who">Name</span> in the h1, tag chips <a class="chip" href="/tag/...">, and per photo
# <a class="jg__item" style="--r:<width/height>;..." href="https://cdn.glamfap.com/pics/<id>/<key>-1280.webp">
# (1280 = the long side; the same file exists as -360.webp). Checked 2026-12-23.
GLAMFAP_GALLERY_LINK = re.compile(r"""href=["'](/gallery/[a-z0-9-]+-\d+/)["']""")
GLAMFAP_WHO = re.compile(r"""<span class="gh__who">(.*?)<span class="sr-only">""", re.S)
GLAMFAP_CHIP = re.compile(r"""<a class="chip" href="[^"]*">([^<]+)</a>""")
# Only the gallery's own tags: under the title (ul.gx__chips) and the tag list below the photos (ul.gtags__list).
# Every page also carries the site menu (ul.drawer__chips: Anal, Threesome, Lesbian, ...) - never read that.
GLAMFAP_TAG_BLOCK = re.compile(r"""<ul class="(?:gx__chips|gtags__list)"[^>]*>(.*?)</ul>""", re.S)
GLAMFAP_PHOTO = re.compile(r"""class="jg__item" style="--r:([\d.]+)[^"]*" href="(https://cdn\.glamfap\.com/pics/[^"]+?)-1280\.webp\"""")
GLAMFAP_TITLE = re.compile(r"""<h1[^>]*>(.*?)</h1>""", re.S)


def search_glamfap(name, max_results=200, max_galleries=20, max_pages=2, deadline=None):
    """Search GlamFap: the performer's galleries, then each gallery's photos (filtered: HD, portrait, single person)."""
    deadline = _default_deadline(deadline)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    base = f"https://glamfap.com/pornstar/{urllib.parse.quote(slug)}/"
    html = _fetch_performer_page("GlamFap", name, base, deadline)
    if html is None:
        return SourceResult()
    more = _fetch_all([f"{base}{n}/" for n in range(2, max_pages + 1)], deadline)
    listing = [html] + [p for p in more if not isinstance(p, SourceError)]
    gallery_urls = list(dict.fromkeys("https://glamfap.com" + g for page in listing for g in GLAMFAP_GALLERY_LINK.findall(page)))
    log.LogDebug(f"[GlamFap] Found {len(gallery_urls)} galleries for: {name}")
    pages, warnings, error = _gallery_pages("GlamFap", gallery_urls[:max_galleries], deadline)

    results, seen, skipped = [], set(), 0
    for page in pages:
        who = [w for w in re.split(r"\s*(?:,|&| and )\s*", unescape(re.sub(r"<[^>]+>", "", (GLAMFAP_WHO.search(page) or [None, ""])[1]))) if w]
        title = re.sub(r"<[^>]+>", " ", (GLAMFAP_TITLE.search(page) or [None, ""])[1])
        tags = [t for block in GLAMFAP_TAG_BLOCK.findall(page) for t in GLAMFAP_CHIP.findall(block)]
        if not _gallery_is_single(name, who, title + " " + " ".join(tags)):
            skipped += 1
            continue
        for ratio, stem in GLAMFAP_PHOTO.findall(page):
            r = float(ratio or 0)
            width, height = (round(1280 * r), 1280) if 0 < r < 1 else (1280, round(1280 / r) if r else 0)
            image = stem + "-1280.webp"
            if image in seen or not _photo_ok(width, height):
                continue
            seen.add(image)
            results.append({"thumbnail": stem + "-360.webp", "image": image, "title": f"{name} - GlamFap",
                            "source": "GlamFap", "width": width, "height": height})
    if skipped:
        log.LogDebug(f"[GlamFap] Skipped {skipped} galleries with more than one person")
    if error and not results:
        raise error
    log.LogInfo(f"[GlamFap] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results], warnings, partial=bool(warnings))


# ----------------------------------------------------------------------------- BabeSource
# https://babesource.com/search/<First-Last>/ links the performer page /pornstars/<slug>-<id>/, which links galleries
# /galleries/<slug>-<id>.html. A gallery's own model(s) are the links in <div class="aside-setting__chapter
# aside-setting__chapter--models">, tags are aside-setting__category-link / --models-link under Categories;
# photos are <a ... href="https://babesource.com/media/galleries/<id>/<file>.jpg"> with the thumbnail
# https://media.babesource.com/galleries/<id>/thumbs/<file>. No sizes in the page - measured from the
# first 64 KB of each photo when a size / portrait filter is on. Checked 2026-12-23.
BABESOURCE_GALLERY_LINK = re.compile(r"""href=["'](https://babesource\.com/galleries/[^"']+?-\d+\.html)["']""")
BABESOURCE_PHOTO = re.compile(r"""href="(https://babesource\.com/media/galleries/([^/"]+)/([^/"]+\.jpe?g))\"""", re.I)
BABESOURCE_MODELS_BLOCK = re.compile(r"""aside-setting__chapter--models">(.*?)</div>""", re.S)
BABESOURCE_MODEL = re.compile(r"""<strong>([^<]+)</strong>|class='aside-setting__models-link[^']*'[^>]*>([^<]+)<""")
BABESOURCE_TAGS = re.compile(r"""class=['"]aside-setting__(?:category|models)-link['"][^>]*>([^<]+)<""")


def search_babesource(name, max_results=150, max_galleries=12, max_probe=120, deadline=None):
    """Search BabeSource: find the performer page, then her galleries' photos (filtered: HD, portrait, single person)."""
    deadline = _default_deadline(deadline)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    words = "-".join(w.capitalize() for w in slug.split("-"))
    try:
        search = _fetch_performer_page("BabeSource", name, f"https://babesource.com/search/{urllib.parse.quote(words)}/", deadline)
    except SourceHTTPError as e:
        # 2026-12-23: babesource.com answers the Stash server with "410 Gone" for every page, while the same
        # search loads in a browser - the site refuses automated requests. Reported as blocked, not as an error.
        if e.status == 410:
            raise SourceBlocked("babesource.com refuses requests from this server (HTTP 410) - it only works in a browser") from None
        raise
    if search is None:
        return SourceResult()
    m = re.search(r"https://babesource\.com/pornstars/" + re.escape(slug) + r"-\d+/", search)
    if not m:
        log.LogDebug(f"[BabeSource] Performer not found: {name}")
        return SourceResult()
    html = _fetch_performer_page("BabeSource", name, m.group(0), deadline)
    if html is None:
        return SourceResult()
    gallery_urls = list(dict.fromkeys(BABESOURCE_GALLERY_LINK.findall(html)))
    gallery_urls = [g for g in gallery_urls if slug in g.rsplit("/", 1)[-1]] + [g for g in gallery_urls if slug not in g.rsplit("/", 1)[-1]]
    log.LogDebug(f"[BabeSource] Found {len(gallery_urls)} galleries for: {name}")
    pages, warnings, error = _gallery_pages("BabeSource", gallery_urls[:max_galleries], deadline)

    found, seen, skipped = [], set(), 0
    for page in pages:
        block = (BABESOURCE_MODELS_BLOCK.search(page) or [None, ""])[1]
        models = [a or b for a, b in BABESOURCE_MODEL.findall(block)]
        title = (re.search(r"<title>(.*?)</title>", page, re.S) or [None, ""])[1]
        if not models or not any(_norm_name(x) == _norm_name(name) for x in models):
            skipped += 1
            continue
        if not _gallery_is_single(name, models, title + " " + " ".join(BABESOURCE_TAGS.findall(page))):
            skipped += 1
            continue
        for image, gid, fname in BABESOURCE_PHOTO.findall(page):
            if image not in seen:
                seen.add(image)
                found.append((image, f"https://media.babesource.com/galleries/{gid}/thumbs/{fname}"))
    if skipped:
        log.LogDebug(f"[BabeSource] Skipped {skipped} galleries (other / more people)")
    sizes = _probe_sizes([i for i, _ in found[:max_probe]], deadline) if (FILTERS["min_size"] or FILTERS["portrait_only"]) else {}
    results = []
    for image, thumb in found[:max_probe] if sizes else found:
        width, height = sizes.get(image, (0, 0))
        if not _photo_ok(width, height):
            continue
        results.append({"thumbnail": thumb, "image": image, "title": f"{name} - BabeSource",
                        "source": "BabeSource", "width": width, "height": height})
    if error and not results:
        raise error
    log.LogInfo(f"[BabeSource] Found {len(results)} images for: {name}")
    return SourceResult(results[:max_results], warnings, partial=bool(warnings))


# ----------------------------------------------------------------------------- Pics-X
# https://www.pics-x.com/ answered every request (also a normal browser) with "Error 418 - Varnish cache server"
# on 2026-12-23, so there is nothing to read. The source is listed and reports "blocked" until that changes.
def search_picsx(name, max_results=100, deadline=None):
    deadline = _default_deadline(deadline)
    try:
        _fetch("https://www.pics-x.com/", deadline)
    except SourceHTTPError as e:
        if e.status == 418:
            raise SourceBlocked("pics-x.com refuses all visitors (HTTP 418) - nothing to search") from None
        raise
    return SourceResult([], ["pics-x.com answered, but its page layout isn't known yet - tell Claude so the reader can be written"])


# ----------------------------------------------------------------------------- StashDB / ThePornDB (kljw.9)
# Both are stash-boxes already set up in Stash (Settings > Metadata Providers): endpoint + API key are read from
# Stash's configuration. The performer's own StashDB / ThePornDB link (stash_ids) is used when it has one,
# otherwise the box is searched by name and only exact name / alias matches are kept.
STASH = {"conn": {}, "performer_id": ""}        # set per request by _handle_request
STASHBOX_SOURCES = {"stashdb": ("StashDB", "stashdb.org"), "theporndb": ("ThePornDB", "theporndb.net")}
STASHBOX_IMAGES = "images { url width height }"


def _stash_url():
    c = STASH["conn"] or {}
    host = c.get("Host") or "localhost"
    if host in ("0.0.0.0", "::"):
        host = "localhost"
    return f"{c.get('Scheme', 'http')}://{host}:{c.get('Port', 9999)}/graphql"


def _gql(url, query, variables, deadline, headers):
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    text = _fetch(url, deadline, headers={"Content-Type": "application/json", "Accept": "application/json", **headers}, data=body)
    out = json.loads(text)
    if out.get("errors"):
        raise SourceError("; ".join(e.get("message", "") for e in out["errors"])[:300])
    return out.get("data") or {}


def _stash_gql(query, variables, deadline):
    c = STASH["conn"] or {}
    h = {}
    if (c.get("SessionCookie") or {}).get("Value"):
        h["Cookie"] = f"session={c['SessionCookie']['Value']}"
    if c.get("ApiKey"):
        h["ApiKey"] = c["ApiKey"]
    return _gql(_stash_url(), query, variables, deadline, h)


def search_stashbox(source, name, deadline=None):
    """Performer images from StashDB or ThePornDB (source = "stashdb" / "theporndb")."""
    deadline = _default_deadline(deadline)
    label, match = STASHBOX_SOURCES[source]
    boxes = _stash_gql("query { configuration { general { stashBoxes { endpoint api_key } } } }", {}, deadline)
    box = next((b for b in boxes["configuration"]["general"]["stashBoxes"] if match in (b.get("endpoint") or "")), None)
    if not box:
        raise SourceError(f"{label} is not set up in Stash (Settings > Metadata Providers > Stash-box Endpoints)")
    head = {"ApiKey": box.get("api_key") or ""}
    linked = []
    if STASH["performer_id"]:
        p = _stash_gql("query($id: ID!) { findPerformer(id: $id) { stash_ids { endpoint stash_id } } }",
                       {"id": str(STASH["performer_id"])}, deadline).get("findPerformer") or {}
        linked = [x["stash_id"] for x in p.get("stash_ids") or [] if match in (x.get("endpoint") or "")]
    performers = []
    for sid in linked:
        d = _gql(box["endpoint"], "query($id: ID!) { findPerformer(id: $id) { id name %s } }" % STASHBOX_IMAGES,
                 {"id": sid}, deadline, head)
        if d.get("findPerformer"):
            performers.append(d["findPerformer"])
    if not performers:                                   # not linked: search by name, exact name / alias only
        d = _gql(box["endpoint"], "query($t: String!) { searchPerformer(term: $t) { id name aliases %s } }" % STASHBOX_IMAGES,
                 {"t": name}, deadline, head)
        want = _norm_name(name)
        performers = [p for p in d.get("searchPerformer") or []
                      if _norm_name(p.get("name")) == want or any(_norm_name(a) == want for a in p.get("aliases") or [])][:3]
        log.LogDebug(f"[{label}] {'not linked - ' if not linked else ''}name search: {len(performers)} exact match(es) for {name}")
    results, seen = [], set()
    for p in performers:
        for img in p.get("images") or []:
            url = img.get("url")
            if not url or url in seen:
                continue
            seen.add(url)
            w, h = int(img.get("width") or 0), int(img.get("height") or 0)
            if not _photo_ok(w, h):
                continue
            # StashDB resizes on request (?size=600 -> 400x600, ~27 KB instead of up to 6000 px); ThePornDB doesn't
            thumb = url + ("&" if "?" in url else "?") + "size=600" if source == "stashdb" else url
            results.append({"thumbnail": thumb, "image": url, "title": f"{p.get('name') or name} - {label}",
                            "source": label, "width": w, "height": h})
    log.LogInfo(f"[{label}] Found {len(results)} images for: {name}" + (" (linked)" if linked else ""))
    return SourceResult(results)


BOOBPEDIA_RELATED = re.compile(r'<a\b[^>]*\bclass="bp-rel-c[^"]*"[^>]*>.*?</a>', re.S)
BOOBPEDIA_ICON = re.compile(r'(?:_icon|_logo)\.(?:png|jpe?g|gif|svg)$', re.I)
BOOBPEDIA_FILMOGRAPHY = re.compile(r'<h2[^>]*>(?:(?!</h2>).)*filmography(?:(?!</h2>).)*</h2>.*?(?=<h2[\s>]|$)', re.S | re.I)
BOOBPEDIA_WIKITABLE = re.compile(r'<table[^>]*\bclass="[^"]*\bwikitable\b[^"]*"[^>]*>.*?</table>', re.S)


def search_boobpedia(name, max_results=50, deadline=None):
    """
    Search Boobpedia for performer images.
    Boobpedia is a MediaWiki-style site with performer photos.
    Thumbnails are relative paths: /wiki/images/thumb/X/XX/Filename.jpg/NNNpx-Filename.jpg
    Full size: /wiki/images/X/XX/Filename.jpg
    """
    deadline = _default_deadline(deadline)
    # Boobpedia uses underscores in URLs (wiki style)
    url_name = name.replace(" ", "_")
    base_url = f"https://www.boobpedia.com/boobs/{urllib.parse.quote(url_name)}"
    html = _fetch_performer_page("Boobpedia", name, base_url, deadline)
    if html is None:
        return SourceResult()

    results = []
    seen = set()

    # Extract thumbnail image links (relative paths)
    # Format: /wiki/images/thumb/X/XX/Filename.jpg/NNNpx-Filename.jpg
    # We want content images, not icons (which have small sizes like 16px, 18px)
    # kljw.7: drop the "If you like <name>, you may also like" blocks - photos of OTHER performers
    # (<a class="bp-rel-c" href="/boobs/Other_Name"><span class="bp-rel-i"><img ...></span>...</a>, two blocks a page)
    html = BOOBPEDIA_RELATED.sub("", html)
    # kljw.8: no filmography - the "(Partial / Selected) Filmography" section up to the next <h2>, and every
    # sortable film table (table.wikitable: 70px DVD covers)
    html = BOOBPEDIA_FILMOGRAPHY.sub("", html)
    html = BOOBPEDIA_WIKITABLE.sub("", html)
    pattern = r'src="(/wiki/images/thumb/[^"]+)"'
    matches = re.findall(pattern, html)
    log.LogDebug(f"[Boobpedia] Found {len(matches)} thumbnail matches")

    for thumb_path in matches:
        # Skip small icons (16px, 18px, 70px are usually icons or tiny thumbs)
        if re.search(r'/(?:16|18|20)px-', thumb_path):
            continue
        if BOOBPEDIA_ICON.search(thumb_path):                     # 48px site/social icons (Web_icon.png, OnlyFans_icon.png ...)
            continue

        if thumb_path in seen or len(results) >= max_results:
            continue
        seen.add(thumb_path)

        # Transform thumbnail to full-size
        # /wiki/images/thumb/X/XX/Filename.jpg/NNNpx-Filename.jpg -> /wiki/images/X/XX/Filename.jpg
        match = re.match(r'(/wiki/images/)thumb/([a-z0-9]/[a-z0-9]+/[^/]+\.(?:jpg|jpeg|png|gif))/\d+px-', thumb_path, re.IGNORECASE)
        if match:
            full_path = match.group(1) + match.group(2)
        else:
            # Fallback: just use thumbnail path
            full_path = thumb_path

        thumb_url = f"https://www.boobpedia.com{thumb_path}"
        image_url = f"https://www.boobpedia.com{full_path}"

        results.append({
            "thumbnail": thumb_url,
            "image": image_url,
            "title": f"{name} - Boobpedia",
            "source": "Boobpedia",
            "width": 0,
            "height": 0,
        })

    log.LogInfo(f"[Boobpedia] Found {len(results)} images for: {name}")
    return SourceResult(results)


# An ad on a JavDatabase page: a rel="sponsored" link, around a /vertical/ image
JAVDATABASE_SPONSORED_LINK = re.compile(r'<a\b[^>]*\srel="[^"]*\bsponsored\b[^"]*"[^>]*>.*?</a>', re.S)


def _javdatabase_idol_slug(html, fallback):
    """The idol a JavDatabase page is for, from its canonical link (the site may redirect)."""
    match = re.search(r'<link rel="canonical"\s+href="https://www\.javdatabase\.com/idols/([^/"]+)/"', html)
    return match.group(1) if match else fallback


def _parse_javdatabase_page(html, name, slug, seen, results, max_results):
    """Append the idol's own pictures and her movie covers on one JavDatabase page to results.

    Skipped: other idols' pictures (the "related idols" cards), and ads, which are
    rel="sponsored" links around /vertical/ images. Her own picture is kept even
    though the portrait links to a sponsor. Covers are returned as the page links
    them, the /covers/thumb/ file: there is no /covers/full/ copy.
    """
    # Her pictures: /idolimages/full/<slug>.webp, and the /thumb/ copy
    idol_pattern = rf'https://www\.javdatabase\.com/idolimages/(?:full|thumb)/{re.escape(slug)}\.webp'
    for img_url in re.findall(idol_pattern, html):
        image_url = img_url.replace("/idolimages/thumb/", "/idolimages/full/")
        if image_url in seen or len(results) >= max_results:
            continue
        seen.add(image_url)
        results.append({
            "thumbnail": image_url.replace("/idolimages/full/", "/idolimages/thumb/"),
            "image": image_url,
            "title": f"{name} - JavDatabase",
            "source": "JavDatabase",
            "width": 0,
            "height": 0,
        })

    # Her movies' covers, outside the ads: /covers/thumb/<prefix>/<code>ps.webp
    cover_pattern = r'(https://www\.javdatabase\.com/covers/thumb/[^"\'>\s]+\.webp)'
    cover_matches = re.findall(cover_pattern, JAVDATABASE_SPONSORED_LINK.sub("", html))
    log.LogDebug(f"[JavDatabase] Found {len(cover_matches)} cover matches")
    for img_url in cover_matches[:20]:  # Limit covers per page
        if img_url in seen or len(results) >= max_results:
            continue
        seen.add(img_url)
        results.append({
            "thumbnail": img_url,
            "image": img_url,
            "title": f"{name} - JavDatabase Cover",
            "source": "JavDatabase",
            "width": 0,
            "height": 0,
        })


def search_javdatabase(name, max_results=100, max_pages=5, deadline=None):
    """
    Search JavDatabase for JAV performer images.
    JavDatabase has idol profiles with photos and movie covers.
    URL format: https://www.javdatabase.com/idols/name-here/
    Image format: https://www.javdatabase.com/idolimages/full/name.webp

    Reads the profile page, then ?ipage=2..max_pages one at a time until a 404
    (the last page). A later page that fails is skipped.
    """
    deadline = _default_deadline(deadline)
    # JavDatabase uses lowercase hyphenated names
    url_name = name.lower().replace(" ", "-")
    base_url = f"https://www.javdatabase.com/idols/{urllib.parse.quote(url_name)}/"
    html = _fetch_performer_page("JavDatabase", name, base_url, deadline)
    if html is None:
        return SourceResult()

    results = []
    seen = set()
    pages = [html]
    slug = _javdatabase_idol_slug(html, urllib.parse.quote(url_name))
    _parse_javdatabase_page(html, name, slug, seen, results, max_results)

    for page_url in [f"{base_url}?ipage={i}" for i in range(2, max_pages + 1)]:
        if len(results) >= max_results:
            break
        log.LogDebug(f"[JavDatabase] Fetching: {page_url}")
        try:
            html = _fetch(page_url, deadline)
        except SourceNotFound:
            log.LogDebug(f"[JavDatabase] Page not found: {page_url}")
            break  # No more pages
        except SourceError as e:
            log.LogDebug(f"[JavDatabase] Skipped {page_url}: {e}")
            pages.append(e)
            continue
        pages.append(html)
        _parse_javdatabase_page(html, name, slug, seen, results, max_results)

    warnings, _ = _page_failures(pages, "pages")  # page 1 loaded, so never all failed
    for warning in warnings:
        log.LogWarning(f"[JavDatabase] {warning}")
    log.LogInfo(f"[JavDatabase] Found {len(results)} images for: {name}")
    return SourceResult(results, warnings, partial=bool(warnings))


DDG_RETRY_WAIT_SECONDS = 2
# The retry is skipped unless this much of the budget is left: the wait, and time for its requests
DDG_RETRY_MIN_SECONDS_LEFT = DDG_RETRY_WAIT_SECONDS + 3
DDG_RATE_LIMITED = "DuckDuckGo rate-limited this search; try again later"

# DDG wants these on top of the shared HEADERS to avoid 403
DDG_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Encoding": "identity",
    "DNT": "1",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

DDG_VQD_PATTERNS = (
    r'vqd="([^"]+)"',
    r"vqd='([^']+)'",
    r'vqd=([0-9a-zA-Z_-]+)',
    r'"vqd":"([^"]+)"',
)


def _duckduckgo_fetch(url, deadline, headers):
    """_fetch, with DDG's HTTP 202 (its rate-limit answer) raised as SourceBlocked."""
    try:
        return _fetch(url, deadline, headers)
    except SourceHTTPError as e:
        if e.status == 202:
            raise SourceBlocked("duckduckgo.com is rate-limiting (HTTP 202)") from None
        raise


def _duckduckgo_images_once(query, size, layout, deadline):
    """One attempt: get a vqd token, then the image API's results (a list of dicts).

    Raises SourceBlocked on a 202, 403 or 429, a page without a token or a reply that
    is not JSON; those are how DDG turns away a search it is rate-limiting. The JSON
    itself is never scanned for block pages: _fetch returns any 200 reply as it is.
    """
    search_params = urllib.parse.urlencode({
        "q": query,
        "t": "h_",
        "iar": "images",
        "iax": "images",
        "ia": "images",
    })
    search_url = f"https://duckduckgo.com/?{search_params}"

    log.LogDebug("[DuckDuckGo] Getting vqd token...")
    html = _duckduckgo_fetch(search_url, deadline, DDG_HEADERS)

    vqd = None
    for pattern in DDG_VQD_PATTERNS:
        match = re.search(pattern, html)
        if match:
            vqd = match.group(1)
            break
    if not vqd:
        raise SourceBlocked("DuckDuckGo did not return a search token")
    log.LogDebug(f"[DuckDuckGo] Got vqd token: {vqd[:20]}...")

    size_map = {"Large": "Large", "Medium": "Medium", "Small": "Small", "All": ""}
    layout_map = {"Portrait": "Tall", "Landscape": "Wide", "Square": "Square", "All": ""}
    filters = []
    if size_map.get(size):
        filters.append(f"size:{size_map[size]}")
    if layout_map.get(layout):
        filters.append(f"aspectratio:{layout_map[layout]}")

    image_params = {
        "l": "us-en",
        "o": "json",
        "q": query,
        "vqd": vqd,
        "f": ",".join(filters) + ",,,",
        "p": "-1",  # SafeSearch off (-1 = off, 1 = moderate)
        "s": "0",
    }
    api_url = "https://duckduckgo.com/i.js?" + urllib.parse.urlencode(image_params)
    api_headers = {
        **DDG_HEADERS,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Referer": search_url,
        "X-Requested-With": "XMLHttpRequest",
    }
    log.LogDebug("[DuckDuckGo] Fetching images from API...")
    data = _duckduckgo_fetch(api_url, deadline, api_headers)

    try:
        images = json.loads(data).get("results", [])
    except (json.JSONDecodeError, AttributeError):
        raise SourceBlocked("DuckDuckGo did not return image data") from None
    log.LogDebug(f"[DuckDuckGo] Got {len(images)} results from API")
    return images


def search_duckduckgo_images(query, size="Large", layout="All", max_results=50, deadline=None):
    """
    Search DuckDuckGo Images with safe search off.
    DDG requires a two-step process: get a vqd token, then query /i.js.
    A blocked attempt is retried once, with a fresh token, after
    DDG_RETRY_WAIT_SECONDS; a second one raises SourceBlocked. With less than
    DDG_RETRY_MIN_SECONDS_LEFT of the deadline left there is no retry: the
    first block raises SourceBlocked at once.
    """
    deadline = _default_deadline(deadline)
    log.LogDebug(f"[DuckDuckGo] Query: {query}, size: {size}, layout: {layout}")

    try:
        images = _duckduckgo_images_once(query, size, layout, deadline)
    except SourceBlocked as first:
        left = deadline - _now()
        if left < DDG_RETRY_MIN_SECONDS_LEFT:
            log.LogWarning(f"[DuckDuckGo] {first}; {max(left, 0):.1f}s left, too little to retry")
            raise SourceBlocked(DDG_RATE_LIMITED) from None
        log.LogWarning(f"[DuckDuckGo] {first}; retrying in {DDG_RETRY_WAIT_SECONDS}s")
        time.sleep(DDG_RETRY_WAIT_SECONDS)
        try:
            images = _duckduckgo_images_once(query, size, layout, deadline)
        except SourceBlocked:
            raise SourceBlocked(DDG_RATE_LIMITED) from None

    results = []
    for img in images[:max_results]:
        img_url = img.get("image", "")
        thumb_url = img.get("thumbnail", "")
        title = img.get("title", "")

        if not img_url:
            continue

        # Unescape URLs
        img_url = img_url.replace("\\u0026", "&").replace("\\/", "/").replace("\\u002F", "/")
        thumb_url = thumb_url.replace("\\u0026", "&").replace("\\/", "/").replace("\\u002F", "/")

        width = img.get("width", 0)
        height = img.get("height", 0)

        # Skip small images (< 300px on shorter dimension)
        if width > 0 and height > 0:
            if min(width, height) < 300:
                continue

        results.append({
            "thumbnail": thumb_url or img_url,
            "image": img_url,
            "title": unescape(title) if title else query,
            "source": "DuckDuckGo",
            "width": width,
            "height": height,
        })

    log.LogInfo(f"[DuckDuckGo] Found {len(results)} images for query: {query}")
    return SourceResult(results)


def _run_scraper(source, name, query, size_filter, layout_filter, deadline):
    """Call the scraper for source. Returns its SourceResult, or None for an unknown source."""
    if source == "babepedia":
        return search_babepedia(name, 50, deadline=deadline)
    if source == "pornpics":
        return search_pornpics(name, 200, 20, deadline=deadline)
    if source == "freeones":
        return search_freeones(name, 200, 20, deadline=deadline)
    if source == "elitebabes":
        return search_elitebabes(name, 100, 10, deadline=deadline)
    if source == "boobpedia":
        return search_boobpedia(name, 50, deadline=deadline)
    if source == "javdatabase":
        return search_javdatabase(name, 100, 5, deadline=deadline)
    if source == "hdpornpics":
        return search_hdpornpics(name, 200, 20, deadline=deadline)
    if source == "hotpornphotos":
        return search_hotpornphotos(name, 200, 20, deadline=deadline)
    if source == "pornpictureshq":
        return search_pornpictureshq(name, 150, 3, 6, deadline=deadline)
    if source == "glamfap":
        return search_glamfap(name, 200, 20, 2, deadline=deadline)
    if source == "babesource":
        return search_babesource(name, 150, 12, 120, deadline=deadline)
    if source in STASHBOX_SOURCES:
        return search_stashbox(source, name, deadline=deadline)
    if source == "picsx":
        return search_picsx(name, 100, deadline=deadline)
    if source == "duckduckgo":
        # Use the full query (with suffix) for DuckDuckGo
        return search_duckduckgo_images(query, size_filter, layout_filter, 50, deadline=deadline)
    return None


def search_single_source(source, name, query, size_filter="All", layout_filter="All"):
    """
    Search a single source for images, within SOURCE_BUDGET_SECONDS.
    Used for streaming results to the client one source at a time.

    Returns {"results": [...], "status": ..., "error": ..., "warnings": [...]}, where
    status is one of:
      ok       at least one result, and every page loaded (some results from
               unexpected hosts may have been dropped, see warnings)
      empty    no results, and nothing failed: the source has nothing for this performer
      partial  at least one result, but some pages failed (see warnings)
      error    the source failed; or it found no results and some pages failed; or
               every result came from an unexpected host (see error and warnings)
      blocked  the site refused the request (403, 429, or a Cloudflare challenge on 403 or 503)
      timeout  the site did not answer in time
    error is present only for error, blocked and timeout; warnings only when there are any.
    """
    performer_name = name.strip()

    log.LogInfo(f"[{source}] Starting search for: {performer_name}")
    log.LogDebug(f"[{source}] Full query: {query}")

    start_time = time.time()
    deadline = _now() + SOURCE_BUDGET_SECONDS

    try:
        found = _run_scraper(source, performer_name, query, size_filter, layout_filter, deadline)
    except SourceError as e:
        log.LogWarning(f"[{source}] Search failed ({e.result_status}): {e}")
        return {"results": [], "status": e.result_status, "error": str(e)}
    except Exception as e:
        log.LogError(f"[{source}] Search failed: {e}")
        log.LogDebug(f"[{source}] Traceback: {traceback.format_exc()}")
        return {"results": [], "status": "error", "error": f"Unexpected error: {e}"}

    if found is None:
        log.LogWarning(f"Unknown source: {source}")
        return {"results": [], "status": "error", "error": "Unknown source"}

    elapsed = time.time() - start_time
    log.LogDebug(f"[{source}] Search completed in {elapsed:.2f}s, found {len(found)} results")

    warnings = list(found.warnings)
    results, dropped = drop_disallowed_hosts(list(found), source)
    error = None
    if dropped and not results:
        error = ("The only result came from an unexpected host" if dropped == 1
                 else f"All {dropped} results came from unexpected hosts")
    elif dropped == 1:
        warnings.append("1 result from an unexpected host was dropped")
    elif dropped:
        warnings.append(f"{dropped} results from unexpected hosts were dropped")

    # Deduplicate within this source
    seen_urls = set()
    unique_results = []
    for result in results:
        img_url = result.get("image", "")
        if img_url and img_url not in seen_urls:
            seen_urls.add(img_url)
            unique_results.append(result)

    if len(unique_results) != len(results):
        log.LogDebug(f"[{source}] Removed {len(results) - len(unique_results)} duplicates within source")

    if unique_results:
        status = "partial" if found.partial else "ok"
    elif error:
        status = "error"
    elif found.partial:
        status, error = "error", "No images found, and some pages did not load"
    else:
        status = "empty"

    log.LogInfo(f"[{source}] Returning {len(unique_results)} unique images ({status})")
    outcome = {"results": unique_results, "status": status}
    if error:
        outcome["error"] = error
    if warnings:
        outcome["warnings"] = warnings
    return outcome


def _reply(payload):
    """Print the reply, flush, and end the process at once.

    os._exit skips the interpreter's exit wait for abandoned gallery threads (stuck
    in a socket read), so the reply is never held up past the source budget.
    """
    print(json.dumps(payload))
    sys.stdout.flush()
    os._exit(0)


def _handle_request(text):
    """The reply for the plugin's stdin text: {"output": {...}}, or {"error": ...} for bad input."""
    try:
        input_data = json.loads(text)
    except json.JSONDecodeError as e:
        return {"error": f"Failed to parse input: {e}"}
    if not isinstance(input_data, dict):
        return {"error": "Input must be a JSON object"}

    args = input_data.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return {"error": "args must be an object"}
    mode = args.get("mode", "search")

    log.LogDebug(f"Plugin called with mode: {mode}, args: {args}")

    if mode != "search":
        return {"error": f"Unknown mode: {mode}"}

    query = args.get("query", "")
    if not isinstance(query, str) or not query:
        return {"error": "No search query provided"}

    source = args.get("source")
    if not source:
        return {"error": "source is required"}

    # Use explicit performer name if provided, otherwise extract from query
    performer_name = args.get("performerName")
    performer_name = performer_name.strip() if isinstance(performer_name, str) else ""
    if not performer_name:
        # Fallback: try to extract from query by removing common suffixes
        performer_name = query
        for suffix in [" pornstar nude", " pornstar solo", " pornstar", " nude", " naked", " porn"]:
            if performer_name.lower().endswith(suffix):
                performer_name = performer_name[:-len(suffix)]
                break

    log.LogInfo(f"Searching for: {performer_name} (query={query}, source={source})")
    STASH["conn"] = input_data.get("server_connection") or {}     # kljw.9: StashDB / ThePornDB go through Stash's config
    STASH["performer_id"] = str(args.get("performerId") or "")

    # kljw.2: gallery filters chosen in the UI / plugin settings
    try:
        FILTERS["min_size"] = max(0, int(args.get("minSize") or 0))
    except (TypeError, ValueError):
        FILTERS["min_size"] = 0
    FILTERS["single_only"] = bool(args.get("singleOnly"))
    FILTERS["portrait_only"] = str(args.get("layout") or "").strip().lower() == "portrait"

    try:
        outcome = search_single_source(
            source=source,
            name=performer_name,
            query=query,
            size_filter=args.get("size", "All"),
            layout_filter=args.get("layout", "All"),
        )
        return {"output": {**outcome, "query": query, "source": source}}
    except Exception as e:
        log.LogError(f"Search failed: {e}")
        return {
            "output": {
                "results": [],
                "query": query,
                "source": source,
                "status": "error",
                "error": str(e),
            }
        }


def main():
    """Main entry point: reads the request from stdin and prints one JSON reply.

    Every path ends in _reply, so the UI always gets an answer, even for input
    that is not what it should be.
    """
    try:
        payload = _handle_request(sys.stdin.read())
    except Exception as e:
        payload = {"error": f"Unexpected error: {e}"}
        try:  # the reply must not depend on logging working
            log.LogError(f"Plugin failed: {e}")
            log.LogDebug(f"Traceback: {traceback.format_exc()}")
        except Exception:
            pass
    _reply(payload)


if __name__ == "__main__":
    main()
