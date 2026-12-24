// Similar Performers v1.0.0 - "Similar Performers" from BabeWiki on the right of a performer's page header.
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

  function card(p) {
    const l = p.local;
    const img = l && l.image_path && !/default=true/.test(l.image_path) ? l.image_path : p.image;
    const href = l ? "/performers/" + l.id : p.url;
    const ext = l ? "" : ' target="_blank" rel="noopener noreferrer"';
    return `<a class="sp-card${l ? " sp-local" : ""}" href="${esc(href)}"${ext} title="${esc(l ? `${l.name} - in Stash (${l.scenes} scenes)` : `${p.name} - open on BabeWiki`)}">
      <span class="sp-img"><img src="${esc(img)}" alt="" loading="lazy" referrerpolicy="no-referrer">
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
    if (busy !== pid || lastId !== pid) load(box, pid, false);
    lastId = pid;
  }

  new MutationObserver(() => { clearTimeout(tick.t); tick.t = setTimeout(tick, 150); })
    .observe(document.documentElement, { childList: true, subtree: true });
  tick();
})();
