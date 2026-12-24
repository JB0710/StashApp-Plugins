// Similar Performers v1.1.0 - "Similar Performers" from BabeWiki on the right of a performer's page header.
// The backend (similar_performers.py) reads https://babewiki.com/performer/<name> and marks who is in Stash.
(function () {
  "use strict";
  const ID = "similar-performers", KEY_ONLY = "sp-only-local";
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const memo = new Map();                      // performerId -> answer (this browser session)
  let busy = "", lastId = "";

  async function ask(pid, refresh) {
    const r = await fetch("/graphql", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: "mutation($a: Map) { runPluginOperation(plugin_id: \"" + ID + "\", args: $a) }",
                             variables: { a: { mode: "similar", performerId: pid, refresh: !!refresh } } })
    });
    const j = await r.json();
    if (j.errors) throw new Error(j.errors.map(e => e.message).join("; "));
    const o = j.data && j.data.runPluginOperation;
    if (!o || o.error) throw new Error((o && o.error) || "no answer");
    return o;
  }

  function onlyLocal() { try { return localStorage.getItem(KEY_ONLY) === "1"; } catch (e) { return false; } }

  // image_path comes back as http://localhost:9999/... (the backend talks to Stash on localhost) - keep only the path
  const rel = u => String(u || "").replace(/^https?:\/\/[^/]+/i, "");

  function card(p) {
    const l = p.local;
    const own = l && l.image_path && !/default=true/.test(l.image_path) ? rel(l.image_path) : "";
    const img = own || p.image;
    const href = l ? "/performers/" + l.id : p.url;
    const ext = l ? "" : ' target="_blank" rel="noopener noreferrer"';
    return `<a class="sp-card${l ? " sp-local" : ""}" href="${esc(href)}"${ext} title="${esc(l ? `${l.name} - in Stash (${l.scenes} scenes)` : `${p.name} - open on BabeWiki`)}">
      <span class="sp-img"><img src="${esc(img)}" data-alt="${esc(own && p.image ? p.image : "")}" alt="" loading="lazy" referrerpolicy="no-referrer">
        ${l ? `<span class="sp-badge">${l.favorite ? "&#9829; " : ""}${l.scenes}</span>` : `<span class="sp-badge sp-ext">BW</span>`}</span>
      <span class="sp-name">${esc(l ? l.name : p.name)}</span>
      ${p.country ? `<span class="sp-country">${esc(p.country)}</span>` : ""}</a>`;
  }

  function render(box, o, pid) {
    const list = (o.similar || []).filter(p => !onlyLocal() || p.local);
    const n = (o.similar || []).length, inStash = (o.similar || []).filter(p => p.local).length;
    const head = `<div class="sp-head"><span class="sp-title">Similar Performers</span>
      ${o.found ? `<a class="sp-src" href="${esc(o.url)}" target="_blank" rel="noopener noreferrer" title="Open on BabeWiki">BabeWiki</a>` : ""}
      <button class="sp-btn sp-refresh" title="Read BabeWiki again">&#8635;</button></div>`;
    if (!o.found) {
      box.classList.add("sp-empty");
      box.innerHTML = head + `<div class="sp-msg">Not on BabeWiki (tried ${esc((o.tried || []).join(", ") || "-")}).</div>`;
    } else {
      box.classList.remove("sp-empty");
      box.innerHTML = head + `<div class="sp-tools"><span>${n} similar &middot; ${inStash} in Stash</span>
        <label><input type="checkbox" class="sp-only"${onlyLocal() ? " checked" : ""}> only in Stash</label></div>
        <div class="sp-grid">${list.map(card).join("") || `<div class="sp-msg">None of them are in Stash.</div>`}</div>`;
      const cb = box.querySelector(".sp-only");
      cb.addEventListener("change", () => { try { localStorage.setItem(KEY_ONLY, cb.checked ? "1" : "0"); } catch (e) { /* */ } render(box, o, pid); });
    }
    box.querySelector(".sp-refresh").addEventListener("click", () => load(box, pid, true));
    // a picture that can't be shown: try BabeWiki's picture, else hide the performer
    box.querySelectorAll(".sp-img img").forEach(im => {
      const bad = () => {
        if (im.dataset.alt) { const a = im.dataset.alt; im.dataset.alt = ""; im.src = a; return; }
        const c = im.closest(".sp-card"); if (c) c.remove();
      };
      im.addEventListener("error", bad);
      if (im.complete && im.src && !im.naturalWidth) bad();
    });
    fit(box);
    box.querySelectorAll("a.sp-local").forEach(a => a.addEventListener("click", e => {   // stay in the app (no reload)
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
      e.preventDefault();
      history.pushState({}, "", a.getAttribute("href"));
      window.dispatchEvent(new PopStateEvent("popstate"));
    }));
  }

  async function load(box, pid, refresh) {
    if (!refresh && memo.has(pid)) return render(box, memo.get(pid), pid);
    box.innerHTML = `<div class="sp-head"><span class="sp-title">Similar Performers</span></div><div class="sp-msg">Looking on BabeWiki&hellip;</div>`;
    busy = pid;
    try {
      const o = await ask(pid, refresh);
      memo.set(pid, o);
      if (box.isConnected) render(box, o, pid);
    } catch (e) {
      box.innerHTML = `<div class="sp-head"><span class="sp-title">Similar Performers</span><button class="sp-btn sp-refresh">&#8635;</button></div>
        <div class="sp-msg">Couldn't load: ${esc(e.message)}</div>`;
      box.querySelector(".sp-refresh").addEventListener("click", () => load(box, pid, true));
    } finally { busy = ""; }
  }

  // the panel reaches down to the tabs (Scenes / Galleries ...): as tall as the picture or the details, whichever is taller
  function fit(box) {
    const cont = box.parentElement;
    if (!cont || window.innerWidth <= 1200) { box.style.height = ""; return; }
    const kids = [...cont.children].filter(k => k !== box);
    const bottom = Math.max(0, ...kids.map(k => k.getBoundingClientRect().bottom));
    const top = box.getBoundingClientRect().top;
    const h = Math.max(320, Math.round(bottom - top));
    if (box.style.height !== h + "px") box.style.height = h + "px";
  }
  let ro = null;
  function watch(box) {
    if (ro) ro.disconnect();
    ro = new ResizeObserver(() => fit(box));
    [...box.parentElement.children].filter(k => k !== box).forEach(k => ro.observe(k));
    fit(box);
  }
  window.addEventListener("resize", () => { const b = document.getElementById("sp-panel"); if (b) fit(b); });

  function tick() {
    const m = location.pathname.match(/^\/performers\/(\d+)(?:\/|$)/);
    const old = document.getElementById("sp-panel");
    if (!m) { if (old) old.remove(); lastId = ""; return; }
    const pid = m[1];
    const cont = document.querySelector("#performer-page .detail-header .detail-container");
    if (!cont || document.querySelector("#performer-page .performer-head form, #performer-page .edit-performer")) {  // edit mode: hide
      if (old && !cont) old.remove();
      return;
    }
    if (old && old.dataset.pid === pid && old.parentNode === cont) return;
    if (old) old.remove();
    const box = document.createElement("aside");
    box.id = "sp-panel"; box.dataset.pid = pid;
    const img = cont.querySelector(":scope > .detail-header-image");
    cont.insertBefore(box, img ? img.nextSibling : cont.firstChild);   // floats right, next to the details
    watch(box);
    if (busy !== pid || lastId !== pid) load(box, pid, false);
    lastId = pid;
  }

  new MutationObserver(() => { clearTimeout(tick.t); tick.t = setTimeout(tick, 150); })
    .observe(document.documentElement, { childList: true, subtree: true });
  tick();
})();
