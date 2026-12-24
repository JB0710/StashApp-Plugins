// Tag Images - "New image from library" button on tag pages (Stash UI plugin).
// Each click gives the tag the next picture from your library (animated marker preview or scene cover).
(function () {
  "use strict";
  const PLUGIN = "tag-images";
  let timer = null;

  function tagId() {
    const m = /^\/tags\/(\d+)(?:[/?#]|$)/.exec(location.pathname);
    return m ? m[1] : null;
  }

  function run(id, box) {
    const btn = box.querySelector("button");
    const msg = box.querySelector(".ti-msg");
    btn.disabled = true;
    msg.classList.remove("err");
    msg.textContent = "Looking in your library...";
    fetch("/graphql", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query: 'mutation($a: Map) { runPluginOperation(plugin_id: "' + PLUGIN + '", args: $a) }',
        variables: { a: { mode: "next_image", tag_id: id } },
      }),
    })
      .then((r) => r.json())
      .then((j) => {
        const out = j && j.data && j.data.runPluginOperation;
        if (!out) throw new Error((j && j.errors && j.errors.map((e) => e.message).join("; ")) || "no answer");
        msg.textContent = out.msg || "";
        msg.classList.toggle("err", !out.ok);
        if (out.ok && !out.dryRun) {
          const t = Date.now();
          document.querySelectorAll('img[src*="/tag/' + id + '/image"]').forEach((img) => {
            const u = new URL(img.src, location.href);
            u.searchParams.set("t", t);
            img.src = u.toString();
          });
        }
      })
      .catch((e) => { msg.textContent = String(e.message || e); msg.classList.add("err"); })
      .finally(() => { btn.disabled = false; });
  }

  function decorate() {
    const id = tagId();
    let box = document.querySelector(".ti-box");
    if (!id) { if (box) box.remove(); return; }
    if (box && box.dataset.tag === id) return;
    if (box) box.remove();
    const head = document.querySelector(".detail-header h2, #tag-page h2, .tag-details h2, h2");
    if (!head) return;
    box = document.createElement("div");
    box.className = "ti-box";
    box.dataset.tag = id;
    box.innerHTML = '<button type="button" class="btn btn-sm btn-secondary">New image from library</button><span class="ti-msg"></span>';
    box.querySelector("button").addEventListener("click", () => run(id, box));
    const after = document.querySelector(".whisparr-tagx") || head;   // below Whisparr Sync's exclusion row if present
    after.insertAdjacentElement("afterend", box);
  }

  new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(decorate, 200); })
    .observe(document.body, { childList: true, subtree: true });
  window.addEventListener("popstate", decorate);
  decorate();
})();
