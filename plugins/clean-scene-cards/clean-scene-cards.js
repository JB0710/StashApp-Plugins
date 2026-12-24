// Clean Scene Cards v1.4.0
// - reads the plugin settings and sets body classes; the CSS does the hiding
// - puts the studio logo (from Stash's studio overlay on the picture) under the release date
// - puts quality (bottom left) and duration (bottom right) from the specs overlay at the bottom of the card
(function () {
  "use strict";
  const ID = "clean-scene-cards";
  const MAP = { showPath: "csc-show-path", showDescription: "csc-show-desc", showIcons: "csc-show-icons",
                hideOverlays: "csc-hide-overlays", noStudioBelowDate: "csc-no-studio", keepStudioOnPicture: "csc-keep-studio-pic",
                noSpecsRow: "csc-no-specs", keepSpecsOnPicture: "csc-keep-specs-pic" };
  let cfg = {};

  function apply(c) {
    cfg = c || {};
    for (const [k, cls] of Object.entries(MAP)) document.body.classList.toggle(cls, !!cfg[k]);
    schedule();
  }
  function load() {
    fetch((document.querySelector("base")?.getAttribute("href") || "/").replace(/\/?$/, "/") + "graphql",
          { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ query: "{ configuration { plugins } }" }) })
      .then(r => r.json())
      .then(d => apply((((d || {}).data || {}).configuration || {}).plugins?.[ID] || {}))
      .catch(() => apply({}));   // defaults stay
  }

  // ---- studio logo under the date
  // Stash's overlay shows the studio's own logo, or only its NAME when the studio has no image (or the
  // interface setting "show studio as text" is on). Sub-studios often have no logo of their own, so then
  // the logo of the parent studio / network is used (setting "Don't use the parent studio's logo").
  const BASE = (document.querySelector("base")?.getAttribute("href") || "/").replace(/\/?$/, "/");
  const realImg = src => src && !/default=true/.test(src);
  const logoCache = new Map();                       // studio id -> Promise<{src, from} | null>
  function studioLogo(id) {
    if (!logoCache.has(id)) logoCache.set(id, fetch(BASE + "graphql", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: "query($id: ID!) { findStudio(id: $id) { name image_path parent_studio { name image_path parent_studio { name image_path parent_studio { name image_path } } } } }",
                               variables: { id } }) })
      .then(r => r.json())
      .then(d => {
        let st = d && d.data && d.data.findStudio;
        for (let i = 0; st && i < 4; i++, st = st.parent_studio)
          if (realImg(st.image_path)) return { src: st.image_path, from: i ? st.name : "" };
        return null;
      }).catch(() => null));
    return logoCache.get(id);
  }
  // Studio of a scene straight from Stash, for cards where Stash rendered no studio overlay
  // (it leaves it out in some views / while selecting). Batched: one query for all cards on screen.
  const sceneStudio = new Map();                     // scene id -> Promise<{id, name, image_path} | null>
  let pending = new Map(), pendingTimer = null;
  function studioOfScene(id) {
    if (sceneStudio.has(id)) return sceneStudio.get(id);
    let res; const p = new Promise(r => { res = r; });
    sceneStudio.set(id, p); pending.set(id, res);
    if (!pendingTimer) pendingTimer = setTimeout(flushStudios, 50);
    return p;
  }
  async function flushStudios() {
    const batch = pending; pending = new Map(); pendingTimer = null;
    const ids = [...batch.keys()];
    const q = (arg, type) => fetch(BASE + "graphql", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: `query($ids: ${type}) { findScenes(${arg}: $ids, filter: {per_page: -1}) { scenes { id studio { id name image_path } } } }`,
                             variables: { ids: type === "[Int!]" ? ids.map(Number) : ids } }) }).then(r => r.json());
    let d = null;
    try { d = await q("ids", "[ID!]"); if (d.errors) d = await q("scene_ids", "[Int!]"); } catch (e) { d = null; }
    const found = new Map((((d || {}).data || {}).findScenes || {}).scenes ? d.data.findScenes.scenes.map(x => [String(x.id), x.studio]) : []);
    for (const [id, r] of batch) {
      r(found.get(id) || null);
      if (!d || d.errors) sceneStudio.delete(id);   // failed -> try again next time
    }
  }
  function decorate(card) {
    const old = card.querySelector(":scope .csc-studio");
    if (cfg.noStudioBelowDate) { if (old) old.remove(); return; }
    const link = card.querySelector(".studio-overlay a");
    if (!link) {                                     // no overlay from Stash -> ask Stash for the scene's studio
      const m = [...card.querySelectorAll("a[href]")].map(a => (a.getAttribute("href") || "").match(/\/scenes\/(\d+)/)).find(Boolean);
      if (!m) { if (old) old.remove(); return; }
      if (old && old.dataset.scene === m[1]) return;
      if (old) old.remove();
      studioOfScene(m[1]).then(st => {
        if (!st || !card.isConnected || card.querySelector(":scope .csc-studio") || card.querySelector(".studio-overlay a")) return;
        build(card, { href: BASE + "studios/" + st.id, name: st.name, img: realImg(st.image_path) ? st.image_path : "", key: "scene:" + m[1], scene: m[1] });
      });
      return;
    }
    const oimg = link.querySelector("img");
    const href = link.getAttribute("href") || "";
    const key = href + "|" + (oimg ? oimg.getAttribute("src") : "text");
    if (old && old.dataset.key === key && old.isConnected) return;       // already right (cards are reused on paging)
    if (old) old.remove();
    build(card, { href, name: (oimg ? oimg.getAttribute("alt") : link.textContent || "").trim(),
                  img: oimg && realImg(oimg.getAttribute("src")) ? oimg.getAttribute("src") : "", key });
  }
  function build(card, st) {
    const box = document.createElement("div");
    box.className = "csc-studio";
    box.dataset.key = st.key;
    if (st.scene) box.dataset.scene = st.scene;
    const a = document.createElement("a");
    a.href = st.href; a.title = st.name;
    a.addEventListener("click", e => {             // stay inside Stash's single-page app
      if (e.button || e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault(); e.stopPropagation();
      window.history.pushState({}, "", st.href); window.dispatchEvent(new PopStateEvent("popstate"));
    });
    const name = st.name;
    const asText = () => { a.textContent = name; a.classList.add("csc-studio-name"); };
    const setImg = (src, title) => {
      a.textContent = "";
      const img = document.createElement("img");
      img.className = "csc-studio-logo"; img.loading = "eager"; img.alt = name; img.src = src;   // v1.4.1: eager - a lazy img with no width yet never loads
      img.onerror = () => { img.remove(); asText(); };                   // broken / missing image file -> name
      if (title) a.title = title;
      a.classList.remove("csc-studio-name");
      a.appendChild(img);
    };
    if (st.img) setImg(st.img);
    else {
      asText();
      const m = st.href.match(/\/studios\/(\d+)/);
      if (m && !cfg.noParentLogo)
        studioLogo(m[1]).then(r => { if (r && box.isConnected && box.dataset.key === st.key) setImg(r.src, r.from ? `${name} (logo: ${r.from})` : name); });
    }
    box.appendChild(a);
    const date = card.querySelector(".scene-card__date");
    if (date) date.insertAdjacentElement("afterend", box);
    else (card.querySelector(".scene-card__details") || card.querySelector(".card-section") || card).appendChild(box);
  }
  // ---- quality + duration row at the bottom of the card
  function specs(card) {
    const old = card.querySelector(":scope .csc-specs");
    const ov = card.querySelector(".scene-specs-overlay");
    const res = (ov?.querySelector(".overlay-resolution")?.textContent || "").trim();
    const dur = (ov?.querySelector(".overlay-duration")?.textContent || "").trim();
    if (cfg.noSpecsRow || (!res && !dur)) { if (old) old.remove(); return; }
    const key = res + "|" + dur;
    const host = card.querySelector(".card-section") || card;
    if (old && old.dataset.key === key && old.parentElement === host && host.lastElementChild === old) return;
    if (old) old.remove();
    const row = document.createElement("div");
    row.className = "csc-specs";
    row.dataset.key = key;
    const l = document.createElement("span"); l.className = "csc-res"; l.textContent = res;
    const r = document.createElement("span"); r.className = "csc-dur"; r.textContent = dur;
    row.append(l, r);
    host.appendChild(row);
  }
  let queued = false;
  function schedule() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; document.querySelectorAll(".scene-card").forEach(c => { decorate(c); specs(c); }); });
  }
  function start() {
    load();
    new MutationObserver(muts => {
      for (const m of muts) {
        if (m.target.closest && m.target.closest(".csc-studio, .csc-specs")) continue;  // our own change
        if ([...m.addedNodes, ...m.removedNodes].every(n => n.classList && (n.classList.contains("csc-studio") || n.classList.contains("csc-specs")))
            && (m.addedNodes.length || m.removedNodes.length)) continue;
        schedule(); return;
      }
    }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["href", "src"], characterData: true });
  }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);

  // settings saved in Settings > Plugins -> re-read when coming back from the settings page
  let last = location.pathname;
  setInterval(() => { if (location.pathname !== last) { if (last.startsWith("/settings")) load(); last = location.pathname; } }, 1000);
})();
