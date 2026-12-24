// Whisparr Sync - "Delete & Block" (Stash UI plugin)
// Scene page: "Delete & Block" in the scene's "..." operations menu.
// Scene lists: a "Delete & Block (N)" button appears when scenes are selected.
// It removes each scene from Whisparr (with an import exclusion, or just adds the exclusion
// if Whisparr doesn't have it), then deletes the scene in Stash with its file and generated
// files. A scene that can't be blocked is NOT deleted. Respects the plugin's Dry run setting.
(function () {
  "use strict";
  const PLUGIN = "whisparr-sync";

  function gql(query, variables) {
    return fetch("/graphql", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, variables }),
    }).then((r) => r.json());
  }

  function sceneIdFromPath(p) { const m = /^\/scenes\/(\d+)(?:[/?#]|$)/.exec(p || ""); return m ? m[1] : null; }

  function selectedSceneIds() {
    const ids = [];
    document.querySelectorAll(".grid-card, .scene-card, tr").forEach((card) => {
      const cb = card.querySelector(".card-check, input[type=checkbox]");
      const a = card.querySelector('a[href*="/scenes/"]');
      if (!cb || !cb.checked || !a) return;
      const m = /\/scenes\/(\d+)/.exec(a.getAttribute("href"));
      if (m && !ids.includes(m[1])) ids.push(m[1]);
    });
    return ids;
  }

  // ---------- small modal (no browser alert/confirm) ----------
  function modal(title, html, buttons) {
    return new Promise((resolve) => {
      const wrap = document.createElement("div");
      wrap.className = "wdb-backdrop";
      wrap.innerHTML = `<div class="wdb-modal"><h5>${title}</h5><div class="wdb-body">${html}</div><div class="wdb-buttons"></div></div>`;
      const bar = wrap.querySelector(".wdb-buttons");
      buttons.forEach(([label, value, cls]) => {
        const b = document.createElement("button");
        b.className = "btn " + (cls || "btn-secondary");
        b.textContent = label;
        b.onclick = () => { wrap.remove(); resolve(value); };
        bar.appendChild(b);
      });
      document.body.appendChild(wrap);
    });
  }
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  async function deleteAndBlock(ids) {
    if (!ids.length) return;
    const ok = await modal("Delete & Block",
      `Delete <b>${ids.length}</b> scene${ids.length > 1 ? "s" : ""} <b>and their files</b> from Stash, and block ` +
      `${ids.length > 1 ? "them" : "it"} in Whisparr so ${ids.length > 1 ? "they are" : "it is"} never downloaded again?`,
      [["Cancel", false], ["Delete & Block", true, "btn-danger"]]);
    if (!ok) return;
    const busy = document.createElement("div");
    busy.className = "wdb-backdrop";
    busy.innerHTML = '<div class="wdb-modal"><h5>Delete & Block</h5><div class="wdb-body">Working...</div></div>';
    document.body.appendChild(busy);
    let out, err;
    try {
      const j = await gql('mutation($a: Map) { runPluginOperation(plugin_id: "' + PLUGIN + '", args: $a) }',
                          { a: { mode: "delete_block", scene_ids: ids } });
      out = j && j.data && j.data.runPluginOperation;
      if (!out && j && j.errors) err = j.errors.map((e) => e.message).join("; ");
    } catch (e) { err = String(e); }
    busy.remove();
    if (err || !out || out.error) {
      await modal("Delete & Block failed", esc(err || (out && out.error) || "no answer from the plugin"), [["OK", true]]);
      return;
    }
    const rows = (out.results || []).map((r) =>
      `<li class="${r.ok ? "" : "wdb-bad"}"><b>${esc(r.title || "scene " + r.id)}</b>: ${esc(r.msg)}</li>`).join("");
    await modal(out.dryRun ? "Delete & Block - DRY RUN (nothing changed)" : "Delete & Block", `<ul>${rows}</ul>`, [["OK", true]]);
    if (!out.dryRun) {
      const here = sceneIdFromPath(location.pathname);
      if (here && ids.includes(here)) { history.length > 1 ? history.back() : (location.href = "/scenes"); }
      else location.reload();
    }
  }

  // ---------- scene page: item in the "..." operations menu ----------
  function addMenuItem() {
    const id = sceneIdFromPath(location.pathname);
    if (!id) return;
    const menu = document.querySelector('.dropdown-menu[aria-labelledby="operation-menu"]');
    if (!menu || menu.querySelector(".wdb-item")) return;
    const item = document.createElement("button");
    item.type = "button";
    item.className = "dropdown-item bg-secondary text-white wdb-item";
    item.textContent = "Delete & Block in Whisparr...";
    item.onclick = (e) => { e.preventDefault(); document.body.click(); deleteAndBlock([id]); };
    menu.appendChild(item);
  }

  // ---------- lists: floating button when scenes are selected ----------
  let fab = null;
  function updateFab() {
    const ids = sceneIdFromPath(location.pathname) ? [] : selectedSceneIds();
    if (!ids.length) { if (fab) { fab.remove(); fab = null; } return; }
    if (!fab) {
      fab = document.createElement("button");
      fab.className = "btn btn-danger wdb-fab";
      fab.onclick = () => deleteAndBlock(selectedSceneIds());
      document.body.appendChild(fab);
    }
    fab.textContent = `Delete & Block (${ids.length})`;
  }

  let t = null;
  const run = () => { clearTimeout(t); t = setTimeout(() => { addMenuItem(); updateFab(); }, 150); };
  new MutationObserver(run).observe(document.body, { childList: true, subtree: true });
  document.addEventListener("change", run, true);
  document.addEventListener("click", run, true);
  run();
})();
