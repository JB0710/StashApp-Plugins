// Whisparr Sync - Stash tags on Whisparr's tag exclusion list (Stash UI plugin)
// Tag cards (/tags, tag lists): red "EXCLUDED IN WHISPARR" label when Whisparr excludes the tag.
// Tag page (/tags/<id>): label + "Exclude in Whisparr" / "Remove from Whisparr exclusions" button.
// Tag list: select tags -> floating "Exclude in Whisparr (N)" / "Remove exclusion (N)" buttons (bulk).
// Scene page: the scene's excluded tags get a red outline; "Whisparr tag exclusions" button next to
// the tags (and in the "..." menu) opens a list of the scene's tags to exclude / un-exclude in one go.
// Data: runPluginOperation "tag_exclusions" (reads Whisparr's current tag exclusions; cached 5 min),
// button: "toggle_tag_exclusion". Whisparr matches tags by StashDB tag ID - the Python side looks the
// ID up on StashDB if the Stash tag has none.
(function () {
  "use strict";
  const PLUGIN = "whisparr-sync";
  const REFRESH_MS = 5 * 60 * 1000;
  let data = null, loadedAt = 0, loading = null, timer = null;

  function op(args) {
    return fetch("/graphql", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query: 'mutation($a: Map) { runPluginOperation(plugin_id: "' + PLUGIN + '", args: $a) }',
        variables: { a: args },
      }),
    }).then((r) => r.json()).then((j) => {
      if (j && j.errors) throw new Error(j.errors.map((e) => e.message).join("; "));
      return j && j.data && j.data.runPluginOperation;
    });
  }

  function load(force) {
    if (!force && data && Date.now() - loadedAt < REFRESH_MS) return Promise.resolve(data);
    if (loading) return loading;
    loading = op({ mode: "tag_exclusions" })
      .then((out) => {
        if (out && out.tags) { data = out; loadedAt = Date.now(); }
        else if (out && out.error) console.warn("[Whisparr tag exclusions]", out.error);
        return data;
      })
      .catch((e) => { console.warn("[Whisparr tag exclusions]", e); return data; })
      .finally(() => { loading = null; });
    return loading;
  }

  function tagIdFrom(href) {
    const m = /\/tags\/(\d+)(?:[/?#]|$)/.exec(href || "");
    return m ? m[1] : null;
  }

  function setText(el, v) { if (el.textContent !== v) el.textContent = v; }   // no needless DOM mutations

  // ---------- small modal (same look as Delete & Block; no browser dialogs) ----------
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  function modal(title, html, buttons, onOpen) {
    return new Promise((resolve) => {
      const wrap = document.createElement("div");
      wrap.className = "wdb-backdrop";
      wrap.innerHTML = `<div class="wdb-modal"><h5>${esc(title)}</h5><div class="wdb-body">${html}</div><div class="wdb-buttons"></div></div>`;
      const bar = wrap.querySelector(".wdb-buttons");
      buttons.forEach(([label, value, cls]) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "btn " + (cls || "btn-secondary");
        b.textContent = label;
        b.onclick = () => { const v = typeof value === "function" ? value(wrap) : value; wrap.remove(); resolve(v); };
        bar.appendChild(b);
      });
      document.body.appendChild(wrap);
      if (onOpen) onOpen(wrap);
    });
  }

  async function bulk(ids, exclude, title) {
    if (!ids.length) return;
    const busy = document.createElement("div");
    busy.className = "wdb-backdrop";
    busy.innerHTML = `<div class="wdb-modal"><h5>${esc(title)}</h5><div class="wdb-body">Working on ${ids.length} tag(s)...</div></div>`;
    document.body.appendChild(busy);
    let out, err;
    try { out = await op({ mode: "bulk_tag_exclusion", tag_ids: ids, exclude: exclude }); }
    catch (e) { err = String(e.message || e); }
    busy.remove();
    if (err || !out || out.error) {
      await modal(title + " failed", esc(err || (out && out.error) || "no answer from the plugin"), [["OK", true]]);
      return;
    }
    if (out.state && out.state.tags) { data = out.state; loadedAt = Date.now(); }
    const rows = (out.results || []).map((r) => `<li class="${r.ok ? "" : "wdb-bad"}">${esc(r.msg)}</li>`).join("");
    await modal(out.dryRun ? title + " - DRY RUN (nothing changed)" : title, `<ul>${rows}</ul>`, [["OK", true]]);
    render();
  }

  // ---------- tag list: bulk buttons for the selected tags ----------
  function selectedTagIds() {
    const ids = [];
    document.querySelectorAll(".tag-card, tr").forEach((card) => {
      const cb = card.querySelector(".card-check, input[type=checkbox]");
      const a = card.querySelector('a[href*="/tags/"]');
      const id = a && tagIdFrom(a.getAttribute("href"));
      if (cb && cb.checked && id && !ids.includes(id)) ids.push(id);
    });
    return ids;
  }

  let fab = null;
  function updateFab() {
    const onList = /^\/tags\/?$/.test(location.pathname) || (/^\/tags\/\d+/.test(location.pathname) && document.querySelector(".tag-card .card-check:checked"));
    const ids = onList ? selectedTagIds() : [];
    if (!ids.length) { if (fab) { fab.remove(); fab = null; } return; }
    if (!fab) {
      fab = document.createElement("div");
      fab.className = "wtx-fab";
      fab.innerHTML = '<button type="button" class="btn btn-danger wtx-add"></button>' +
                      '<button type="button" class="btn btn-secondary wtx-del"></button>';
      fab.querySelector(".wtx-add").onclick = () => {
        const ids2 = selectedTagIds();
        modal("Exclude in Whisparr", `Add <b>${ids2.length}</b> tag(s) to Whisparr's exclusion list? Scenes with any of them are never added or downloaded. Tags without a StashDB ID are looked up on StashDB.`,
          [["Cancel", false], ["Exclude", true, "btn-danger"]]).then((ok) => ok && bulk(ids2, true, "Exclude in Whisparr"));
      };
      fab.querySelector(".wtx-del").onclick = () => {
        const ids2 = selectedTagIds();
        modal("Remove Whisparr exclusions", `Remove <b>${ids2.length}</b> tag(s) from Whisparr's exclusion list?`,
          [["Cancel", false], ["Remove", true, "btn-primary"]]).then((ok) => ok && bulk(ids2, false, "Remove Whisparr exclusions"));
      };
      document.body.appendChild(fab);
    }
    setText(fab.querySelector(".wtx-add"), `Exclude in Whisparr (${ids.length})`);
    setText(fab.querySelector(".wtx-del"), `Remove exclusion (${ids.length})`);
  }

  // ---------- scene page: mark excluded tags + "Whisparr tag exclusions" dialog ----------
  function sceneIdFrom(p) { const m = /^\/scenes\/(\d+)(?:[/?#]|$)/.exec(p || ""); return m ? m[1] : null; }

  async function sceneTagsDialog(sceneId) {
    let tags = [];
    try {
      const r = await fetch("/graphql", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: "query($id: ID!) { findScene(id: $id) { tags { id name } } }", variables: { id: sceneId } }) });
      tags = ((((await r.json()) || {}).data || {}).findScene || {}).tags || [];
    } catch (e) { /* shown below */ }
    await load(false);
    if (!tags.length) { await modal("Whisparr tag exclusions", "This scene has no tags.", [["OK", true]]); return; }
    tags.sort((a, b) => a.name.localeCompare(b.name));
    const rows = tags.map((t) => {
      const st = (data && data.tags[t.id]) || {};
      return `<label class="wtx-row"><input type="checkbox" value="${esc(t.id)}"${st.x ? " checked" : ""} data-was="${st.x ? 1 : 0}"> ` +
             `<span>${esc(t.name)}</span>${st.x ? ' <small class="wtx-on">excluded</small>' : ""}` +
             `${st.f ? "" : ' <small class="wtx-noid">no StashDB ID - looked up on save</small>'}</label>`;
    }).join("");
    const html = `<p>Ticked = on Whisparr's exclusion list (scenes with that tag are never added or downloaded).</p>` +
                 `<div class="wtx-tools"><a href="#" data-all="1">Tick all</a> | <a href="#" data-all="0">Untick all</a></div>` +
                 `<div class="wtx-list">${rows}</div>`;
    const choice = await modal("Whisparr tag exclusions", html,
      [["Cancel", null], ["Save", (wrap) => [...wrap.querySelectorAll(".wtx-list input")].map((i) => ({ id: i.value, on: i.checked, was: i.dataset.was === "1" })), "btn-danger"]],
      (wrap) => wrap.querySelectorAll(".wtx-tools a").forEach((a) => a.addEventListener("click", (e) => {
        e.preventDefault(); wrap.querySelectorAll(".wtx-list input").forEach((i) => { i.checked = a.dataset.all === "1"; });
      })));
    if (!choice) return;
    const add = choice.filter((c) => c.on && !c.was).map((c) => c.id);
    const del = choice.filter((c) => !c.on && c.was).map((c) => c.id);
    if (!add.length && !del.length) return;
    if (add.length) await bulk(add, true, "Exclude in Whisparr");
    if (del.length) await bulk(del, false, "Remove Whisparr exclusions");
  }

  function decorateScene() {
    const sid = sceneIdFrom(location.pathname);
    if (!sid) return;
    // red outline on the scene's excluded tags
    document.querySelectorAll('.tag-item a[href*="/tags/"], a.tag-item[href*="/tags/"]').forEach((a) => {
      const id = tagIdFrom(a.getAttribute("href"));
      const pill = a.closest(".tag-item") || a;
      const on = !!(id && data.tags[id] && data.tags[id].x);
      pill.classList.toggle("wtx-pill", on);
      if (on) pill.title = "Excluded in Whisparr";
    });
    // "..." operations menu item
    const menu = document.querySelector('.dropdown-menu[aria-labelledby="operation-menu"]');
    if (menu && !menu.querySelector(".wtx-item")) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "dropdown-item bg-secondary text-white wtx-item";
      item.textContent = "Whisparr tag exclusions...";
      item.onclick = (e) => { e.preventDefault(); document.body.click(); sceneTagsDialog(sid); };
      menu.appendChild(item);
    }
    // button after the scene's tag list
    const first = document.querySelector('.tag-item a[href*="/tags/"], a.tag-item[href*="/tags/"]');
    const holder = first && (first.closest(".tag-item") || first).parentElement;
    if (holder && !holder.querySelector(".wtx-scene-btn")) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn btn-sm btn-outline-danger wtx-scene-btn";
      b.textContent = "Whisparr tag exclusions";
      b.onclick = () => sceneTagsDialog(sid);
      holder.appendChild(b);
    }
  }

  function decorateCards() {
    document.querySelectorAll(".tag-card").forEach((card) => {
      const a = card.querySelector('a[href*="/tags/"]');
      const id = a && tagIdFrom(a.getAttribute("href"));
      if (!id) return;
      const info = data.tags[id];
      let lab = card.querySelector(".whisparr-tagx-card");
      if (info && info.x) {
        if (!lab) {
          lab = document.createElement("div");
          lab.className = "whisparr-tagx-card";
          lab.textContent = "Excluded in Whisparr";
          lab.title = "On Whisparr's exclusion list - scenes with this tag are never added or downloaded";
          if (getComputedStyle(card).position === "static") card.style.position = "relative";
          card.appendChild(lab);
        }
      } else if (lab) {
        lab.remove();
      }
    });
  }

  function decoratePage() {
    const id = tagIdFrom(location.pathname);
    if (!id || !/^\/tags\/\d+/.test(location.pathname)) return;
    const head = document.querySelector(".detail-header h2, #tag-page h2, .tag-details h2, h2");
    if (!head) return;
    let box = document.querySelector(".whisparr-tagx");
    if (box && box.dataset.tag !== id) { box.remove(); box = null; }
    if (!box) {
      box = document.createElement("div");
      box.className = "whisparr-tagx";
      box.dataset.tag = id;
      box.innerHTML = '<span class="whisparr-tagx-state"></span>' +
        '<button type="button" class="btn btn-sm whisparr-tagx-btn"></button>' +
        '<span class="whisparr-tagx-msg"></span>';
      head.insertAdjacentElement("afterend", box);
      box.querySelector("button").addEventListener("click", () => toggle(id, box));
    }
    const info = data.tags[id] || { x: false };
    const st = box.querySelector(".whisparr-tagx-state");
    const btn = box.querySelector("button");
    setText(st, info.x ? "Excluded in Whisparr" : "Not excluded in Whisparr");
    st.classList.toggle("on", !!info.x);
    setText(btn, info.x ? "Remove from Whisparr exclusions" : "Exclude in Whisparr");
    btn.classList.toggle("btn-danger", !info.x);
    btn.classList.toggle("btn-secondary", !!info.x);
  }

  function toggle(id, box) {
    const info = (data && data.tags[id]) || { x: false };
    const btn = box.querySelector("button");
    const msg = box.querySelector(".whisparr-tagx-msg");
    btn.disabled = true;
    msg.textContent = info.x ? "Removing..." : "Adding to Whisparr's exclusions...";
    op({ mode: "toggle_tag_exclusion", tag_id: id, exclude: !info.x })
      .then((out) => {
        if (out && out.state && out.state.tags) { data = out.state; loadedAt = Date.now(); }
        msg.textContent = (out && out.msg) || "";
        msg.classList.toggle("err", !(out && out.ok));
        render();
      })
      .catch((e) => { msg.textContent = String(e.message || e); msg.classList.add("err"); })
      .finally(() => { btn.disabled = false; });
  }

  function render() {
    updateFab();
    if (!data || !data.tags) return;
    decorateCards();
    decoratePage();
    decorateScene();
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const onTags = /\/tags(\/|$|\?)/.test(location.pathname) || document.querySelector(".tag-card") || sceneIdFrom(location.pathname);
      if (!onTags) { updateFab(); return; }
      load(false).then(render);
    }, 300);
  }

  new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
  window.addEventListener("popstate", schedule);
  document.addEventListener("change", schedule, true);     // card checkboxes
  schedule();
})();
