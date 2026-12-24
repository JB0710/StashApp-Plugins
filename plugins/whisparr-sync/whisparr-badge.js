// Whisparr Sync - "Monitored" banner (Stash UI plugin)
// Performer cards: a green "MONITORED" corner banner placed directly under Stash's
// "RATING:" banner (same font, angle and size; in the rating's place when unrated).
// Performer page: a green "MONITORED" label next to the name. Click opens Whisparr.
// Studios without a StashDB ID (v1.11): yellow "UNMATCHED" strip on the card + "No StashDB ID" label on the page.
// Studios (v1.9): a straight green strip on studio cards - at the BOTTOM edge since v1.12 (was the top)
// and a label on the studio page, for studios
// monitored in Whisparr (matched by StashDB studio ID; grey "IN WHISPARR" with the unmonitored setting).
// Grey "IN WHISPARR" for unmonitored performers if enabled in the plugin settings.
// Yellow "NO STASHDB ID" band directly ABOVE the rating banner (the rating moves down one band; in its place when unrated) for performers
// without a StashDB link (+ a yellow label on the performer page). Off: setting "Hide the No StashDB ID banner".
// Data: runPluginOperation "whisparr_performers" (Python side matches by StashDB ID; answers from its
// cache at once and refreshes in the background). Kept in localStorage so banners show immediately on
// every page load; reloaded every 2 min, retried on errors, re-applied whenever Stash re-renders cards.
(function () {
  "use strict";
  const PLUGIN = "whisparr-sync";
  const REFRESH_MS = 2 * 60 * 1000;
  const STORE = "whisparr-sync-banner";
  let data = null, loadedAt = 0, loading = null, retryIn = 3000, followUp = null, retryTimer = null;
  try {
    const s = JSON.parse(localStorage.getItem(STORE) || "null");
    if (s && s.performers) data = s;                    // instant banners; refreshed below
  } catch (e) { /* storage blocked */ }

  async function load(force) {
    if (!force && data && Date.now() - loadedAt < REFRESH_MS) return data;
    if (loading) return loading;
    loading = fetch("/graphql", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query: 'mutation($a: Map) { runPluginOperation(plugin_id: "' + PLUGIN + '", args: $a) }',
        variables: { a: { mode: "whisparr_performers" } },
      }),
    })
      .then((r) => r.json())
      .then((j) => {
        const out = j && j.data && j.data.runPluginOperation;
        if (!out || !out.performers) throw new Error((j && j.errors && j.errors.map((e) => e.message).join("; ")) || "no data");
        data = out; loadedAt = Date.now(); retryIn = 3000;
        try { localStorage.setItem(STORE, JSON.stringify(out)); } catch (e) { /* full / blocked */ }
        if (out.stale && !followUp) {                     // server is refreshing in the background
          followUp = setTimeout(() => { followUp = null; load(true).then(decorate); }, 20000);
        }
        return data;
      })
      .catch((e) => {
        console.warn("[Whisparr banner]", e);
        const wait = retryIn; retryIn = Math.min(retryIn * 3, 60000);
        if (!retryTimer) retryTimer = setTimeout(() => { retryTimer = null; load(true).then(decorate); }, wait);   // 3 s, 9 s, 27 s, 60 s ...
        return data;
      })
      .finally(() => { loading = null; });
    return loading;
  }

  function link(el, info, kind) {
    el.title = info.m ? "Monitored in Whisparr - open in Whisparr" : "In Whisparr, not monitored - open in Whisparr";
    if (data.publicUrl) {
      el.href = data.publicUrl + "/" + (kind || "performer") + "/" + encodeURIComponent(info.f);
      el.target = "_blank";
      el.rel = "noopener";
    }
    el.addEventListener("click", (e) => { e.stopPropagation(); if (!data.publicUrl) e.preventDefault(); });
  }

  // Place the card banner directly below the rating banner, along the same angle. Unrated cards:
  // a hidden stand-in rating banner is measured and our band goes in the rating's place.
  function position(banner, rating, above) {
    banner.style.left = banner.style.top = banner.style.width = "";
    let ref = rating, probe = null, below = true;
    if (!ref || !ref.isConnected) {
      probe = document.createElement("div");
      probe.className = "rating-banner rating-100-0";
      probe.textContent = "Rating: 5";
      probe.style.visibility = "hidden";
      banner.insertAdjacentElement("beforebegin", probe);
      ref = probe; below = false;
    }
    const m = /matrix\(([^,]+),\s*([^,]+)/.exec(getComputedStyle(ref).transform || "");
    const angle = m ? Math.atan2(parseFloat(m[2]), parseFloat(m[1])) : (-36 * Math.PI) / 180;
    // centre-to-centre distance = half the rating band + half our (thinner) band, so they touch
    // unrated: half a rating band further out than the rating's centre line, so the longer
    // word "MONITORED" fits between the card edges
    // above (No StashDB ID): the corner is too small for a band above the rating, so ours takes the
    // rating's spot and the rating slides out by one band (CSS translate, which
    // offsetTop/Left ignore - so the maths below keeps using the rating's original place)
    let d;
    if (above) {
      d = 0;                                            // centred on the rating's (original) line
      if (below) {
        const s = (ref.offsetHeight + banner.offsetHeight) / 2;
        rating.style.translate = (-Math.sin(angle) * s).toFixed(1) + "px " + (Math.cos(angle) * s).toFixed(1) + "px";
        rating.dataset.wsShift = String(s);
      }
    } else {
      d = below ? (ref.offsetHeight + banner.offsetHeight) / 2 + (parseFloat(rating.dataset.wsShift) || 0) : ref.offsetHeight / 2;
    }
    const t = above ? 10 : 0;                           // nudge along the band, away from the card's left edge
    const cx = ref.offsetLeft + ref.offsetWidth / 2 - Math.sin(angle) * d + Math.cos(angle) * t;
    const cy = ref.offsetTop + ref.offsetHeight / 2 + Math.cos(angle) * d + Math.sin(angle) * t;
    const w = ref.offsetWidth + 4 * ref.offsetHeight;     // longer band - ends are clipped by the card
    if (probe) probe.remove();
    banner.style.width = w + "px";
    banner.style.left = cx - banner.offsetWidth / 2 + "px";   // offsetWidth includes Stash's padding
    banner.style.top = cy - banner.offsetHeight / 2 + "px";
  }

  function idFromHref(href, seg) {
    const m = new RegExp("/" + (seg || "performers") + "/(\\d+)(?:[/?#]|$)").exec(href || "");
    return m ? m[1] : null;
  }

  // one band per kind on a card; rebuilt only when performer, state or size changed
  function band(card, kind, spec, rating, host) {
    let b = card.querySelector(":scope ." + kind);
    if (!spec) {
      if (b) b.remove();
      if (kind === "whisparr-noid" && rating && rating.dataset.wsShift) {   // ID added: rating back in place
        rating.style.translate = ""; delete rating.dataset.wsShift;
      }
      return;
    }
    const state = spec.state + (rating ? "r" + rating.offsetWidth + "s" + (rating.dataset.wsShift || 0) : "") + "w" + card.offsetWidth;
    if (b && b.parentElement === host && b.dataset.state === state) return;
    if (b) b.remove();
    b = document.createElement("a");
    b.className = "rating-banner whisparr-band " + kind + (spec.cls ? " " + spec.cls : "");
    b.textContent = spec.text;
    b.dataset.state = state;
    spec.setup(b);
    host.classList.add("whisparr-banner-host");
    if (rating) rating.insertAdjacentElement(spec.above ? "beforebegin" : "afterend", b); else host.appendChild(b);
    position(b, rating, spec.above);
  }

  function noIdTitle(el) {
    el.title = "No StashDB ID - link it on its page (Edit > Scrape with StashDB) or with the Performer / Studio Tagger";
  }

  // performer cards (+ yellow Unmatched band) and studio cards (Monitored only)
  const KINDS = [
    { card: ".performer-card", seg: "performers", wkind: "performer", key: "performers", nkey: "noId" },
    { card: ".studio-card", seg: "studios", wkind: "studio", key: "studios", nkey: "noIdStudios", straight: true },
  ];
  const HEADS = {
    performers: "#performer-page .performer-head h2, #performer-page .detail-header h2, .detail-header .performer-name, .performer-head h2, .detail-header h2",
    studios: "#studio-page .studio-head h2, #studio-page .detail-header h2, .detail-header .studio-name, .studio-head h2, .detail-header h2",
  };

  function decorateCards(K, M, N) {
    document.querySelectorAll(K.card).forEach((card) => {
      const a = card.querySelector('a[href*="/' + K.seg + '/"]');
      const id = a && idFromHref(a.getAttribute("href"), K.seg);
      const info = id && M[id];
      const noId = !!id && N.has(id);
      if (!info && !noId) {
        card.querySelectorAll(":scope .whisparr-band").forEach((b) => b.remove());
        card.querySelectorAll(":scope [data-ws-shift]").forEach((r) => { r.style.translate = ""; delete r.dataset.wsShift; });
        return;
      }
      if (K.straight) { topStrip(card, id, info, noId); return; }
      const rating = card.querySelector(":scope .rating-banner:not(.whisparr-band)");
      const host = rating ? rating.parentElement : card.querySelector(".thumbnail-section") || card;
      if (!card.offsetWidth || (rating && !rating.offsetWidth)) { relayout(); return; }   // not laid out yet
      band(card, "whisparr-noid", noId && {
        state: id + "n", text: "Unmatched", above: true, setup: noIdTitle,
      }, rating, host);
      band(card, "whisparr-banner", info && {
        state: id + (info.m ? "m" : "u"), text: info.m ? "Monitored" : "In Whisparr",
        cls: info.m ? "" : "unmonitored", setup: (b) => link(b, info, K.wkind),
      }, rating, host);
    });
  }

  // studio cards: straight strips across the top edge of the card, clear of the logo
  // (green MONITORED / grey IN WHISPARR, yellow UNMATCHED below it when the studio has no StashDB ID)
  function strip(card, cls, spec, after) {
    let b = card.querySelector(":scope > ." + cls);
    if (!spec) { if (b) b.remove(); return null; }
    if (!b || b.dataset.state !== spec.state) {
      if (b) b.remove();
      b = document.createElement("a");
      b.className = "whisparr-band whisparr-top " + cls + (spec.cls ? " " + spec.cls : "");
      b.textContent = spec.text;
      b.dataset.state = spec.state;
      spec.setup(b);
      card.classList.add("whisparr-top-host");
      if (after) after.insertAdjacentElement("afterend", b); else card.prepend(b);
    }
    b.style.top = "auto";
    b.style.bottom = after ? after.offsetHeight + "px" : "0px";   // v1.12: strips sit on the bottom edge
    return b;
  }

  function topStrip(card, id, info, noId) {
    const g = strip(card, "whisparr-top-w", info && {
      state: id + (info.m ? "m" : "u") + "v2", text: info.m ? "\u2713 Monitored in Whisparr" : "In Whisparr \u00b7 not monitored",
      cls: info.m ? "" : "unmonitored", setup: (b) => link(b, info, "studio"),
    }, null);
    strip(card, "whisparr-top-n", noId && {
      state: id + "n" + (g ? "g" : ""), text: "Unmatched - no StashDB ID", cls: "noid", setup: noIdTitle,
    }, g);
    card.classList.toggle("whisparr-strips-2", !!(g && noId));
  }

  // label next to the name on a performer / studio page
  function decorateHead(seg, M, N, wkind) {
    const pid = idFromHref(location.pathname, seg);
    const key = seg + ":" + pid;
    const oldN = document.querySelector(".whisparr-noid-label");
    const wantN = !!pid && !!N && N.has(pid);
    if (oldN && oldN.dataset.key.startsWith(seg + ":") && (!wantN || oldN.dataset.key !== key)) oldN.remove();
    if (wantN && !document.querySelector(".whisparr-noid-label")) {
      const h = document.querySelector(HEADS[seg]);
      if (h) {
        const l = document.createElement("span");
        l.className = "whisparr-noid-label";
        l.textContent = "No StashDB ID";
        l.dataset.key = key;
        noIdTitle(l);
        h.appendChild(l);
      }
    }
    const old = document.querySelector(".whisparr-label");
    const info = pid && M[pid];
    if (old && old.dataset.key.startsWith(seg + ":") && (!info || old.dataset.key !== key || old.dataset.m !== String(info.m))) old.remove();
    if (!info || document.querySelector(".whisparr-label")) return;
    const head = document.querySelector(HEADS[seg]);
    if (head) {
      const l = document.createElement("a");
      l.className = "whisparr-label" + (info.m ? "" : " unmonitored");
      l.textContent = info.m ? "Monitored" : "In Whisparr";
      l.dataset.key = key;
      l.dataset.m = String(info.m);
      link(l, info, wkind);
      head.appendChild(l);
    }
  }

  function decorate() {
    if (!data) return;
    const N = new Set(data.noId || []);
    const NS = new Set(data.noIdStudios || []);
    KINDS.forEach((K) => decorateCards(K, data[K.key] || {}, new Set(data[K.nkey] || [])));
    // a label belongs to one page type: drop it when the URL is neither (e.g. back on a list page)
    document.querySelectorAll(".whisparr-label, .whisparr-noid-label").forEach((l) => {
      const seg = (l.dataset.key || "").split(":")[0];
      if (!seg || !idFromHref(location.pathname, seg)) l.remove();
    });
    decorateHead("performers", data.performers || {}, N, "performer");
    decorateHead("studios", data.studios || {}, NS, "studio");
  }

  let timer = null, layoutTries = 0, layoutTimer = null;
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(async () => { if (data) decorate(); await load(false); decorate(); }, 150);
  }
  // cards rendered but not measured yet (hidden tab, lazy layout): try again shortly
  function relayout() {
    if (layoutTimer || layoutTries > 20) return;
    layoutTries++;
    layoutTimer = setTimeout(() => { layoutTimer = null; decorate(); }, 400);
  }
  const ours = (n) => n.classList && ["whisparr-band", "whisparr-label", "whisparr-noid-label"].some((c) => n.classList.contains(c));
  new MutationObserver((muts) => {
    // only our own banners being added -> nothing to do; anything else (incl. Stash removing a banner
    // or re-using a card for another performer = href change) -> decorate again
    if (muts.every((m) => m.type === "childList" && !m.removedNodes.length && [...m.addedNodes].every(ours))) return;
    layoutTries = 0;
    schedule();
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["href"] });
  document.addEventListener("load", (e) => {           // card images change the layout when they arrive
    if (e.target && e.target.tagName === "IMG" && e.target.closest && e.target.closest(".performer-card")) schedule();
  }, true);
  window.addEventListener("popstate", schedule);
  window.addEventListener("resize", schedule);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(true).then(decorate); });
  setInterval(() => load(true).then(decorate), REFRESH_MS);
  schedule();
})();
