// XXX Tube v2.15.1 - a YouTube-style page for Stash scenes (/plugins/xxx-tube)
// Sidebar: search, navigation (Home, Performers, Studios, sort shortcuts), featured Performers, Studios and Categories.
// Featured = performers / tags with the custom field "Sidebar" = true (optional "SidebarAlias" = display name;
// the same alias on several items groups them into one entry, "SidebarOrder" = position).
// Pickers on the Tags, Performers and Studios pages set these fields. Plain JS (no build step), ASCII only.
(function () {
  "use strict";
  const api = window.PluginApi;
  if (!api || !api.React) return;
  const React = api.React;
  const { useState, useEffect, useRef, useCallback } = React;
  const h = React.createElement;
  const RRD = (api.libraries && api.libraries.ReactRouterDOM) || {};
  const Link = RRD.Link || ((p) => h("a", Object.assign({}, p, { href: p.to, to: undefined })));
  const PLUGIN = "xxx-tube";
  // "/plugins/..." (plural): Stash's server mounts "/plugin" itself, so a page reload of /plugin/xxx-tube
  // never reaches the UI (404). Unknown extensionless paths like /plugins/xxx-tube get index.html.
  const ROUTE = "/plugins/xxx-tube";
  const OLD_ROUTE = "/plugin/xxx-tube";
  const DOT = " \u2022 ";

  // ------------------------------------------------------------------ GraphQL + settings
  const BASE = (document.querySelector("base")?.getAttribute("href") || "/").replace(/\/?$/, "/");
  async function gql(query, variables) {
    const r = await fetch(BASE + "graphql", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query, variables }) });
    const d = await r.json();
    if (d.errors) throw new Error(d.errors.map(e => e.message).join("; "));
    return d.data;
  }
  let cfgPromise = null;
  function settings() {
    cfgPromise = cfgPromise || gql("{ configuration { plugins } }")
      .then(d => (d.configuration.plugins || {})[PLUGIN] || {}).catch(() => ({}));
    return cfgPromise;
  }
  const fieldName = cfg => ((cfg && cfg.sidebarField) || "Sidebar").trim() || "Sidebar";
  const truthy = v => v === true || v === 1 || /^(true|yes|1|on)$/i.test(String(v ?? "").trim());
  const realImg = p => (p && !/default=true/.test(p)) ? p : null;
  const cfKey = (cf, name) => Object.keys(cf || {}).find(k => k.toLowerCase() === name.toLowerCase());
  const cfGet = (cf, name) => { const k = cfKey(cf, name); return k ? cf[k] : undefined; };

  // Whisparr tag exclusions via the Whisparr Sync plugin -> Set of excluded tag ids, or null
  let exclPromise = null;
  function whisparrExcluded() {
    exclPromise = exclPromise || gql('mutation($a: Map) { runPluginOperation(plugin_id: "whisparr-sync", args: $a) }',
                                     { a: { mode: "tag_exclusions" } })
      .then(d => { const o = d && d.runPluginOperation; return o && o.tags
        ? new Set(Object.entries(o.tags).filter(([, v]) => v && v.x).map(([k]) => String(k))) : null; })
      .catch(() => null);
    return exclPromise;
  }

  // ------------------------------------------------------------------ the two kinds of sidebar items
  const KINDS = {
    tag: {
      title: "Categories", one: "tag", page: /\/tags\/?$/, button: "XXX Tube categories",
      fetch: `findTags(filter: {per_page: -1, sort: "name", direction: ASC}) { items: tags {
                id name image_path scene_count(depth: -1) custom_fields stash_ids { endpoint stash_id } } }`,
      mutation: "tagUpdate", input: "TagUpdateInput", sceneFilter: ids => ({ tags: { value: ids, modifier: "INCLUDES", depth: -1 } }),
      stashLink: id => `/tags/${id}`,
    },
    performer: {
      title: "Performers", one: "performer", page: /\/performers\/?$/, button: "XXX Tube performers",
      fetch: `findPerformers(filter: {per_page: -1, sort: "name", direction: ASC}) { items: performers {
                id name image_path scene_count gender favorite custom_fields stash_ids { endpoint stash_id } } }`,
      mutation: "performerUpdate", input: "PerformerUpdateInput", sceneFilter: ids => ({ performers: { value: ids, modifier: "INCLUDES" } }),
      stashLink: id => `/performers/${id}`,
    },
    studio: {
      title: "Studios", one: "studio", page: /\/studios\/?$/, button: "XXX Tube studios",
      fetch: `findStudios(filter: {per_page: -1, sort: "name", direction: ASC}) { items: studios {
                id name image_path scene_count(depth: -1) custom_fields stash_ids { endpoint stash_id } } }`,
      mutation: "studioUpdate", input: "StudioUpdateInput", sceneFilter: ids => ({ studios: { value: ids, modifier: "INCLUDES", depth: -1 } }),
      stashLink: id => `/studios/${id}`,
    },
  };
  async function fetchItems(kind) {
    return (await gql(`{ list: ${KINDS[kind].fetch} }`)).list.items;
  }

  // featured entries for the sidebar: [{key, ids, label, image, count, group}]
  async function loadFeatured(kind, cfg) {
    const field = fieldName(cfg), showAll = !!cfg.showAllCategories;
    const items = await fetchItems(kind);
    const excl = kind === "tag" && !showAll ? await whisparrExcluded() : null;
    const picked = [];
    for (const t of items) {
      const cf = t.custom_fields || {};
      if (!truthy(cfGet(cf, field))) continue;
      if (!showAll && (!t.scene_count || (excl && excl.has(String(t.id))))) continue;   // empty / blocked in Whisparr
      const order = Number(cfGet(cf, field + "Order"));
      const alias = String(cfGet(cf, field + "Alias") ?? "").trim();
      picked.push({ t, alias, order: isNaN(order) ? 1e9 : order });
    }
    const groups = new Map();
    for (const p of picked) {
      const g = p.alias ? "a:" + p.alias.toLowerCase() : "i:" + p.t.id;
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(p);
    }
    const out = [];
    for (const list of groups.values()) {
      const ids = list.map(p => p.t.id).sort((a, b) => a - b);
      const first = list.find(p => realImg(p.t.image_path)) || list[0];
      out.push({ key: ids.join(","), ids, label: list[0].alias || list[0].t.name,
                 image: realImg(first.t.image_path), order: Math.min(...list.map(p => p.order)),
                 count: list.length === 1 ? list[0].t.scene_count : null,
                 group: list.length > 1 ? list.map(p => p.t.name) : null });
    }
    await Promise.all(out.filter(e => e.group).map(async e => {           // real counts for groups
      try {
        const d = await gql("query($sf: SceneFilterType) { findScenes(scene_filter: $sf, filter: {per_page: 0}) { count } }",
                            { sf: KINDS[kind].sceneFilter(e.ids) });
        e.count = d.findScenes.count;
      } catch (err) { /* no count */ }
    }));
    out.sort((a, b) => a.order - b.order || a.label.localeCompare(b.label));
    return out;
  }

  // performer categories = Stash's SAVED performer filters named "<prefix><Name>" (default "sidebar-")
  const pcatPrefix = cfg => ((cfg && cfg.performerFilterPrefix) || "sidebar-");
  let pfTypes = null;
  async function performerFilterTypes() {           // field -> input type name of PerformerFilterType
    if (pfTypes) return pfTypes;
    const d = await gql(`{ __type(name: "PerformerFilterType") { inputFields { name type { kind name ofType { kind name ofType { kind name } } } } } }`);
    pfTypes = {};
    for (const f of (d.__type || {}).inputFields || []) {
      let t = f.type; while (t && !t.name && t.ofType) t = t.ofType;
      pfTypes[f.name] = t ? t.name : "";
    }
    return pfTypes;
  }
  // saved filter object_filter (UI criterion format) -> PerformerFilterType
  function normalizeSaved(obj) {
    if (typeof obj === "string") { try { obj = JSON.parse(obj); } catch (e) { return {}; } }
    if (obj && Array.isArray(obj.c)) {                              // legacy format: {"c": ["{\"type\":...}", ...]}
      const m = {};
      for (const x of obj.c) { try { const c = typeof x === "string" ? JSON.parse(x) : x; if (c && c.type) m[c.type] = c; } catch (e) { /* skip */ } }
      return m;
    }
    return obj || {};
  }
  function convertFilter(obj, types) {
    obj = normalizeSaved(obj);
    const out = {};
    for (const [k, c] of Object.entries(obj || {})) {
      const t = types[k];
      if (!t || c == null) continue;
      const raw = (typeof c === "object" && !Array.isArray(c) && "value" in c) ? c.value : c;
      if (t === "Boolean") { out[k] = raw === true || raw === "true"; continue; }
      if (t === "String" || t === "ID" || t === "Int") { out[k] = raw; continue; }
      if (typeof c !== "object") continue;
      if (/FilterType$/.test(t)) { out[k] = convertFilter(c, types); continue; }   // AND / OR / NOT
      const crit = {};
      if (c.modifier) crit.modifier = c.modifier;
      const v = c.value;
      if (v && typeof v === "object" && !Array.isArray(v)) {
        if (Array.isArray(v.items)) {
          crit.value = v.items.map(x => (x && typeof x === "object") ? x.id : x);
          if (Array.isArray(v.excluded) && v.excluded.length) crit.excludes = v.excluded.map(x => (x && typeof x === "object") ? x.id : x);
          if (v.depth !== undefined && /Hierarchical/.test(t)) crit.depth = v.depth;
        } else if (/StashID/.test(t)) {                            // {endpoint, stashID} -> StashIDCriterionInput
          if (v.endpoint) crit.endpoint = v.endpoint;
          if (v.stashID || v.stash_id) crit.stash_id = v.stashID || v.stash_id;
        } else {
          if ("value" in v) crit.value = v.value;
          if (v.value2 !== undefined && v.value2 !== null) crit.value2 = v.value2;
        }
      } else if (Array.isArray(v)) {
        if (/Gender/.test(t)) crit.value_list = v; else crit.value = v;
      } else if (v !== undefined) crit.value = v;
      if (Array.isArray(c.excludes) && !crit.excludes) crit.excludes = c.excludes;
      if (c.depth !== undefined && crit.depth === undefined && /Hierarchical/.test(t)) crit.depth = c.depth;
      if (c.value2 !== undefined && crit.value2 === undefined) crit.value2 = c.value2;
      // enum criteria: the UI saves labels ("Female", "Transgender Female", "Non-Binary", "Uncut") -> FEMALE, ...
      if (/Gender|Circumcis/.test(t)) {
        const en = x => typeof x === "string" ? x.trim().toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_|_$/g, "") : x;
        if (/Circumcis/.test(t)) {                                 // CircumcisionCriterionInput: value = [enum]
          const v = crit.value_list || crit.value;
          if (v !== undefined) crit.value = (Array.isArray(v) ? v : [v]).map(en);
          delete crit.value_list;
        } else {                                                    // GenderCriterionInput: value (one) / value_list
          if (Array.isArray(crit.value)) { crit.value_list = crit.value.map(en); delete crit.value; }
          else if (crit.value !== undefined) crit.value = en(crit.value);
          if (Array.isArray(crit.value_list)) crit.value_list = crit.value_list.map(en);
        }
      }
      out[k] = crit;
    }
    return out;
  }
  async function loadPerformerCats(cfg) {
    const pre = pcatPrefix(cfg), low = pre.toLowerCase();
    const d = await gql(`{ findSavedFilters(mode: PERFORMERS) { id name find_filter { q sort direction } object_filter } }`);
    const types = await performerFilterTypes();
    const list = (d.findSavedFilters || [])
      .filter(f => f.name.toLowerCase().startsWith(low) && f.name.length > pre.length)
      .map(f => ({ key: String(f.id), ids: [String(f.id)], label: f.name.slice(pre.length).replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim(),
                   image: null, count: null, group: null, pf: convertFilter(f.object_filter, types), find: f.find_filter || {} }));
    await Promise.all(list.map(async e => {
      try {
        const r = await gql("query($f: FindFilterType, $pf: PerformerFilterType) { findPerformers(filter: $f, performer_filter: $pf) { count performers { image_path } } }",
                            { f: Object.assign({ per_page: 1, sort: e.find.sort || "scenes_count", direction: e.find.direction || "DESC" }, e.find.q ? { q: e.find.q } : {}), pf: e.pf });
        e.count = r.findPerformers.count;
        e.image = realImg(((r.findPerformers.performers || [])[0] || {}).image_path);        // top performer's photo
      } catch (err) { e.err = err.message; console.warn("[XXX Tube] saved filter", e.label, err.message); }
    }));
    console.info("[XXX Tube] performer categories:", list.map(e => `${e.label}: ${e.err ? "ERROR " + e.err : e.count}`).join(" | ") || "none found",
                 "- saved performer filters:", (d.findSavedFilters || []).map(f => f.name));
    return list.filter(e => cfg.showAllCategories || e.err || e.count !== 0).sort((a, b) => a.label.localeCompare(b.label));
  }
  // performer ids of a saved filter (fallback for servers without scene_filter.performers_filter)
  async function performerIds(pc) {
    const r = await gql("query($f: FindFilterType, $pf: PerformerFilterType) { findPerformers(filter: $f, performer_filter: $pf) { performers { id } } }",
                        { f: Object.assign({ per_page: 1000 }, pc.find.q ? { q: pc.find.q } : {}), pf: pc.pf });
    return r.findPerformers.performers.map(p => p.id);
  }

  // ------------------------------------------------------------------ scenes
  const SORTS = {
    latest: { label: "Latest",         sort: "date",       icon: "clock" },
    added:  { label: "Recently added", sort: "created_at", icon: "sparkle" },
    views:  { label: "Most viewed",    sort: "play_count", icon: "fire" },
    rating: { label: "Top rated",      sort: "rating",     icon: "star" },
    random: { label: "Random",         sort: "random",     icon: "shuffle" },
  };
  const SCENE_FIELDS = `id title date created_at play_count rating100
    files { basename duration height width }
    paths { screenshot preview }
    studio { id name image_path }
    performers { id name image_path }`;
  // VR scenes: files under the VR folders (setting vrPaths) or tagged vrTag. mode "only" = the VR tab, "hide" = left out.
  let vrPromise = null;
  function vrSpec(cfg) {
    vrPromise = vrPromise || (async () => {
      const raw = cfg.vrPaths != null && String(cfg.vrPaths).trim() !== "" ? String(cfg.vrPaths) : "/data/media/vr,/data2/media/whisparr/vr";
      const paths = raw.split(",").map(x => x.trim()).filter(Boolean).map(x => x.replace(/\/?$/, "/"));
      const name = cfg.vrTag == null ? "Virtual Reality" : String(cfg.vrTag).trim();
      let tagId = null;
      if (name) {
        try {
          const d = await gql("query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}, filter: {per_page: 1}) { tags { id } } }", { n: name });
          tagId = d.findTags.tags.length ? d.findTags.tags[0].id : null;
        } catch (e) { tagId = null; }
      }
      return { paths, tagId };
    })();
    return vrPromise;
  }
  function vrMode(st, cfg, favTab) {
    if (st.view === "vr") return "only";
    if (st.view === "shorts") return "hide";
    if (truthy(cfg && cfg.vrHideEverywhere)) return "hide";
    const own = st.q || st.perf || st.studio || st.view === "favorites" || st.view === "favstudios" || st.view === "movies" || st.view === "pcat";   // search + people/studio pages show VR too
    return own ? "" : "hide";
  }
  function vrFilter(spec, mode) {
    const crit = spec.paths.map(p => ({ path: { value: p, modifier: mode === "only" ? "INCLUDES" : "EXCLUDES" } }));
    if (spec.tagId) crit.push({ tags: { value: [spec.tagId], modifier: mode === "only" ? "INCLUDES" : "EXCLUDES", depth: -1 } });
    if (!crit.length) return null;
    const link = mode === "only" ? "OR" : "AND";
    return crit.reduceRight((rest, c) => rest ? Object.assign({}, c, { [link]: rest }) : c, null);
  }
  // tag for the Movies view (setting movieTag, default "Movie"; name or alias, case-insensitive), cached
  let movieTagPromise = null;
  function movieTagId(cfg) {
    const name = String((cfg && cfg.movieTag) || "Movie").trim();
    movieTagPromise = movieTagPromise || gql(`query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS},
        OR: {aliases: {value: $n, modifier: EQUALS}}}, filter: {per_page: 1}) { tags { id } } }`, { n: name })
      .then(d => (d.findTags.tags[0] || {}).id || null).catch(() => null);
    return movieTagPromise;
  }
  async function loadScenes(args) {
    const { q, tag, perf, studio, favFeed, favStudios, movies, pcat, sort, page, perPage, exact, seed, vr, cfg } = args;
    const s = SORTS[sort] || SORTS.latest;
    const filter = { page, per_page: perPage, sort: s.sort === "random" ? `random_${seed}` : s.sort, direction: "DESC" };
    if (q) filter.q = q;
    const sf = {};
    if (tag) sf.tags = { value: String(tag).split(","), modifier: "INCLUDES", depth: exact ? 0 : -1 };
    if (perf) sf.performers = { value: String(perf).split(","), modifier: "INCLUDES" };
    if (favFeed) sf.performer_favorite = true;
    if (pcat) {
      if (pcat.ids_ && pcat.ids_.length) sf.performers = { value: pcat.ids_, modifier: "INCLUDES" };
      else sf.performers_filter = pcat.pf;
    }
    if (studio) sf.studios = { value: String(studio).split(","), modifier: "INCLUDES", depth: -1 };   // incl. sub-studios
    if (movies) {
      const mid = await movieTagId(cfg);
      if (!mid) return { count: 0, scenes: [], noMovieTag: true };
      sf.tags = { value: [mid], modifier: "INCLUDES", depth: -1 };
    }
    if (favStudios) {
      const ids = await favoriteStudioIds();
      if (!ids.length) return { count: 0, scenes: [] };
      sf.studios = { value: ids, modifier: "INCLUDES", depth: -1 };
    }
    if (vr && cfg) {
      const vf = vrFilter(await vrSpec(cfg), vr);
      if (vf) sf.AND = vf;
      else if (vr === "only") return { count: 0, scenes: [] };
    }
    let d;
    try {
      d = await gql(`query($f: FindFilterType, $sf: SceneFilterType) {
          findScenes(filter: $f, scene_filter: $sf) { count scenes { ${SCENE_FIELDS} } } }`, { f: filter, sf });
    } catch (e) {
      if (!pcat || pcat.ids_ || !/performers_filter/.test(e.message)) throw e;
      pcat.ids_ = (await performerIds(pcat)) || [];                 // older Stash: no performers_filter -> ids
      return loadScenes(args);
    }
    return d.findScenes;
  }
  async function loadPerformers({ q, page, perPage, allGenders, favorites, pcat }) {
    const pf = { scene_count: { value: 0, modifier: "GREATER_THAN" } };
    if (!allGenders && !favorites) pf.gender = { value: "FEMALE", modifier: "EQUALS" };
    if (favorites) { pf.filter_favorites = true; delete pf.scene_count; }
    if (pcat) {                                                     // saved filter: its own criteria, sort and search
      const d = await gql(`query($f: FindFilterType, $pf: PerformerFilterType) { findPerformers(filter: $f, performer_filter: $pf) {
          count performers { id name image_path scene_count } } }`,
        { f: { page, per_page: perPage, q: q || pcat.find.q || undefined, sort: pcat.find.sort || "scenes_count", direction: pcat.find.direction || "DESC" }, pf: pcat.pf });
      return d.findPerformers;
    }
    const d = await gql(`query($f: FindFilterType, $pf: PerformerFilterType) { findPerformers(filter: $f, performer_filter: $pf) {
        count performers { id name image_path scene_count } } }`,
      { f: Object.assign({ page, per_page: perPage, sort: favorites ? "name" : "scenes_count", direction: favorites ? "ASC" : "DESC" }, q ? { q } : {}), pf });
    return d.findPerformers;
  }
  let randSeed = Math.floor(Math.random() * 1e8);
  // studio sort options: key -> [server sort, direction, label]
  const STUDIO_SORTS = {
    videos: ["scenes_count", "DESC", "Most videos"], fewest: ["scenes_count", "ASC", "Fewest videos"],
    az: ["name", "ASC", "Name A\u2013Z"], za: ["name", "DESC", "Name Z\u2013A"],
    added: ["created_at", "DESC", "Recently added"], updated: ["updated_at", "DESC", "Recently updated"],
    rating: ["rating", "DESC", "Top rated"], random: ["random", "DESC", "Random"],
  };
  async function loadStudios({ q, page, perPage, sort, favorites }) {
    const [sk, dir] = STUDIO_SORTS[sort] || STUDIO_SORTS.videos;
    const d = await gql(`query($f: FindFilterType, $sf: StudioFilterType) { findStudios(filter: $f, studio_filter: $sf) {
        count studios { id name image_path scene_count(depth: -1) } } }`,
      { f: Object.assign({ page, per_page: perPage, sort: sk === "random" ? `random_${randSeed}` : sk, direction: dir }, q ? { q } : {}),
        sf: favorites ? { favorite: true } : { scene_count: { value: 0, modifier: "GREATER_THAN" } } });
    return { count: d.findStudios.count, items: d.findStudios.studios };
  }
  // ids of Stash's favorite studios (for the "Latest videos" tab), cached 2 min
  let favStudioCache = null;
  async function favoriteStudioIds() {
    if (favStudioCache && Date.now() - favStudioCache.t < 120000) return favStudioCache.ids;
    const d = await gql("{ findStudios(studio_filter: {favorite: true}, filter: {per_page: -1}) { studios { id } } }");
    favStudioCache = { t: Date.now(), ids: d.findStudios.studios.map(x => x.id) };
    return favStudioCache.ids;
  }

  // ------------------------------------------------------------------ helpers
  function fmtDur(sec) {
    if (!sec && sec !== 0) return "";
    sec = Math.round(sec);
    const hh = Math.floor(sec / 3600), mm = Math.floor((sec % 3600) / 60), ss = sec % 60;
    return (hh ? hh + ":" + String(mm).padStart(2, "0") : mm) + ":" + String(ss).padStart(2, "0");
  }
  function quality(f) {
    if (!f || !f.height) return "";
    const p = Math.min(f.height, f.width || f.height);
    return p >= 2100 ? "4K" : p >= 1400 ? "1440p" : p >= 1000 ? "1080p" : p >= 700 ? "720p" : p >= 470 ? "480p" : "SD";
  }
  function ago(dateStr) {
    if (!dateStr) return "";
    const d = new Date(dateStr.length === 10 ? dateStr + "T00:00:00" : dateStr);
    const s = (Date.now() - d.getTime()) / 1000;
    if (isNaN(s)) return "";
    for (const [n, v] of [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600]])
      if (s >= v) { const k = Math.floor(s / v); return `${k} ${n}${k > 1 ? "s" : ""} ago`; }
    return s < 0 ? d.toLocaleDateString() : "today";
  }
  const views = n => (n || 0) === 1 ? "1 view" : `${(n || 0).toLocaleString()} views`;
  const titleOf = s => s.title || (s.files && s.files[0] && s.files[0].basename) || `Scene ${s.id}`;
  const initials = n => String(n || "?").split(/\s+/).slice(0, 2).map(w => w[0] || "").join("").toUpperCase();
  function readUrl() {
    const p = new URLSearchParams(window.location.search);
    return { q: p.get("q") || "", tag: p.get("tag") || "", perf: p.get("perf") || "", studio: p.get("studio") || "", pcat: p.get("pcat") || "",
             view: ["performers", "studios", "favorites", "favstudios", "pcat", "vr", "movies", "shorts"].includes(p.get("view")) ? p.get("view") : "", sort: SORTS[p.get("sort")] ? p.get("sort") : "latest" };
  }
  function writeUrl(st) {
    const p = new URLSearchParams();
    for (const k of ["view", "q", "tag", "perf", "studio", "pcat"]) if (st[k]) p.set(k, st[k]);
    if (st.sort && st.sort !== "latest") p.set("sort", st.sort);
    const url = window.location.pathname + (p.toString() ? "?" + p : "");
    if (url === window.location.pathname + window.location.search) return false;
    window.history.pushState(window.history.state, "", url);       // every page in the tube is a history step
    return true;
  }

  // small inline SVG icon set (24x24, stroke)
  const ICONS = {
    home: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
    users: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
    clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18M12 7v5l3 3",
    heart: "M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21.2l8.8-8.8a5.5 5.5 0 0 0 0-7.8",
    sparkle: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
    fire: "M12 22c4 0 7-3 7-7 0-3-2-6-4-8 0 3-2 4-3 4 0-3-1-6-4-9 0 4-3 6-3 11 0 5 3 9 7 9",
    star: "M12 3l2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9z",
    shuffle: "M16 3h5v5M4 20L21 3M21 16v5h-5M15 15l6 6M4 4l5 5",
    search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16M21 21l-4.3-4.3",
    film: "M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4",
    vr: "M3 8a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v8a2 2 0 0 1-2 2h-4l-2-3h-2l-2 3H5a2 2 0 0 1-2-2zM8 13a1.5 1.5 0 1 0 0-.01M16 13a1.5 1.5 0 1 0 0-.01",
    tag: "M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8M7.5 7.5h.01",
    menu: "M3 6h18M3 12h18M3 18h18",
    x: "M18 6L6 18M6 6l12 12",
    chev: "M6 9l6 6 6-6",
    sort: "M3 6h13M3 12h9M3 18h5M17 8v12M14 17l3 3 3-3",
    back: "M19 12H5M12 19l-7-7 7-7",
    shorts: "M7 3h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM10 9l5 3-5 3z",
    mute: "M11 5L6 9H2v6h4l5 4zM23 9l-6 6M17 9l6 6",
    sound: "M11 5L6 9H2v6h4l5 4zM15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14",
    up: "M18 15l-6-6-6 6",
    down: "M6 9l6 6 6-6",
    building: "M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M16 9h3a1 1 0 0 1 1 1v11M2 21h20M8 7h4M8 11h4M8 15h4",
  };
  const Icon = ({ n, size }) => h("svg", { className: "xt-svg", width: size || 20, height: size || 20, viewBox: "0 0 24 24",
    fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true },
    h("path", { d: ICONS[n] || ICONS.tag }));

  // ------------------------------------------------------------------ components
  function Avatar({ img, name, round, logo, cls }) {
    return h("span", { className: "xt-av" + (round ? " xt-round" : "") + (logo ? " xt-av-logo" : "") + (cls ? " " + cls : ""), title: name },
      img ? h("img", { src: img, alt: "", loading: "lazy" }) : h("span", { className: "xt-av-txt" }, initials(name)));
  }

  // Touch preview (iPad / phone): a light tap plays the preview, a second tap opens the scene.
  // Only one card previews at a time; a tap anywhere else or scrolling it off screen stops it.
  let stopActivePreview = null;
  function VideoCard({ s, onPerf, onStudio }) {
    const vid = useRef(null);
    const card = useRef(null);
    const touch = useRef(null);          // where the finger went down (to tell a tap from a scroll)
    const [hover, setHover] = useState(false);
    const [touchOn, setTouchOn] = useState(false);
    const f = (s.files || [])[0];
    const q = quality(f);
    const lead = (s.performers || []).find(p => realImg(p.image_path)) || (s.performers || [])[0];
    const on = hover || touchOn;
    useEffect(() => {
      const v = vid.current;
      if (!v) return;
      if (on && s.paths.preview) { v.src = s.paths.preview; v.muted = true; v.play().catch(() => {}); }
      else { v.pause(); v.removeAttribute("src"); v.load(); }
    }, [on]);
    useEffect(() => {                     // touch preview: stop on a tap elsewhere / when scrolled away
      if (!touchOn) return;
      const stop = () => setTouchOn(false);
      if (stopActivePreview && stopActivePreview !== stop) stopActivePreview();
      stopActivePreview = stop;
      const outside = e => { if (card.current && !card.current.contains(e.target)) stop(); };
      document.addEventListener("pointerdown", outside, true);
      let io = null;
      if (window.IntersectionObserver && card.current) {
        io = new IntersectionObserver(es => { if (es[0] && es[0].intersectionRatio < 0.3) stop(); }, { threshold: [0, 0.3] });
        io.observe(card.current);
      }
      return () => {
        document.removeEventListener("pointerdown", outside, true);
        if (io) io.disconnect();
        if (stopActivePreview === stop) stopActivePreview = null;
      };
    }, [touchOn]);
    const isMouse = e => !e.pointerType || e.pointerType === "mouse";
    const thumbEvents = {
      onPointerEnter: e => { if (isMouse(e)) setHover(true); },
      onPointerLeave: e => { if (isMouse(e)) setHover(false); },
      onPointerDown: e => { if (!isMouse(e)) touch.current = { x: e.clientX, y: e.clientY, t: Date.now() }; },
      onPointerUp: e => {
        const t = touch.current; touch.current = null;
        if (!t || isMouse(e)) return;
        if (Math.abs(e.clientX - t.x) > 10 || Math.abs(e.clientY - t.y) > 10) return;   // that was a scroll
        if (!touchOn && s.paths.preview) { e.preventDefault(); touch.current = { armed: true }; setTouchOn(true); }
      },
      onClick: e => {                     // the click that follows the first tap must not open the scene
        if (touch.current && touch.current.armed) { e.preventDefault(); touch.current = null; }
      },
      onContextMenu: e => { if (touchOn) e.preventDefault(); },
    };
    return h("article", { className: "xt-card", ref: card },
      h(Link, Object.assign({ to: `/scenes/${s.id}`, className: "xt-thumb" + (touchOn ? " xt-touching" : "") }, thumbEvents),
        h("img", { src: s.paths.screenshot, loading: "lazy", alt: "" }),
        h("video", { ref: vid, muted: true, loop: true, playsInline: true, preload: "none", disablePictureInPicture: true, className: on ? "xt-on" : "" }),
        touchOn ? h("span", { className: "xt-tapopen" }, "\u25B6 Tap again to watch") : null,
        q ? h("span", { className: "xt-badge xt-q" + (q === "4K" ? " xt-4k" : "") }, q) : null,
        f && f.duration ? h("span", { className: "xt-badge xt-dur" }, fmtDur(f.duration)) : null,
        s.rating100 ? h("span", { className: "xt-badge xt-rate" }, "\u2605 " + +(s.rating100 / 20).toFixed(1)) : null),
      h("div", { className: "xt-info" },
        lead ? h("button", { className: "xt-ch", title: lead.name, onClick: () => onPerf(lead.id) },
                 h(Avatar, { img: realImg(lead.image_path), name: lead.name, round: true }))
             : h("span", { className: "xt-ch" }, h(Avatar, { name: s.studio ? s.studio.name : "?", round: true })),
        h("div", { className: "xt-text" },
          h(Link, { to: `/scenes/${s.id}`, className: "xt-title", title: titleOf(s) }, titleOf(s)),
          s.performers && s.performers.length
            ? h("div", { className: "xt-perf" }, s.performers.slice(0, 3).map((p, i) =>
                h(React.Fragment, { key: p.id }, i ? ", " : "", h("button", { className: "xt-plink", onClick: () => onPerf(p.id) }, p.name))),
                s.performers.length > 3 ? ` +${s.performers.length - 3}` : "")
            : null,
          s.studio ? h("button", { className: "xt-studio", title: s.studio.name, onClick: () => onStudio(s.studio.id) },
              realImg(s.studio.image_path) ? h("span", { className: "xt-logo" }, h("img", { src: s.studio.image_path, alt: s.studio.name, loading: "eager" })) : null,
              h("span", { className: "xt-studio-name" }, s.studio.name)) : null,
          h("div", { className: "xt-meta", title: s.date || "" }, [views(s.play_count), ago(s.date || s.created_at)].filter(Boolean).join(DOT)))));
  }

  function SideList({ title, icon, entries, err, activeKey, onPick, round, logo, limit, emptyHint }) {
    const [open, setOpen] = useState(false);
    const shownList = entries && !open && limit && entries.length > limit ? entries.slice(0, limit) : entries;
    return h("section", { className: "xt-section" },
      h("div", { className: "xt-head" }, h(Icon, { n: icon, size: 16 }), title),
      err ? h("div", { className: "xt-note" }, "Couldn't load: " + err) :
      entries === null ? h("div", { className: "xt-note" }, "Loading\u2026") :
      !entries.length ? h("div", { className: "xt-note" }, emptyHint) :
      h(React.Fragment, null, shownList.map(e => h("button", { key: e.key, className: "xt-item" + (activeKey === e.key ? " xt-active" : ""),
                                        onClick: () => onPick(e.key), title: e.group ? e.label + ": " + e.group.join(", ") : e.label },
         h(Avatar, { img: e.image, name: e.label, round, logo }),
         h("span", { className: "xt-label" }, e.label),
         e.err ? h("span", { className: "xt-count xt-warn", title: e.err }, "!") :
         e.count != null ? h("span", { className: "xt-count" }, e.count.toLocaleString()) : null)),
       limit && entries.length > limit ? h("button", { key: "more", className: "xt-item xt-more", onClick: () => setOpen(o => !o) },
         h("span", { className: "xt-more-ic" + (open ? " xt-up" : "") }, h(Icon, { n: "chev", size: 16 })),
         h("span", { className: "xt-label" }, open ? "Show less" : `Show ${entries.length - limit} more`)) : null));
  }

  function Sidebar({ st, set, cats, catErr, perfs, perfErr, pcats, pcatErr, studs, studErr, open, onClose }) {
    const [text, setText] = useState(st.q);
    useEffect(() => setText(st.q), [st.q]);
    const plain = !st.q && !st.tag && !st.perf && !st.studio && !st.view;
    const clear = { q: "", tag: "", perf: "", studio: "", pcat: "", view: "" };
    const nav = (key, label, icon, active, onClick) =>
      h("button", { key, className: "xt-nav" + (active ? " xt-active" : ""), onClick }, h(Icon, { n: icon }), h("span", null, label));
    return h(React.Fragment, null,
      open ? h("div", { className: "xt-scrim", onClick: onClose }) : null,
      h("aside", { className: "xt-side" + (open ? " xt-open" : "") },
        h("div", { className: "xt-brand" }, h("span", { className: "xt-logo-img xt-brand-img", role: "img", "aria-label": "XXX Tube" }),
          h("button", { className: "xt-close", onClick: onClose, title: "Close" }, h(Icon, { n: "x" }))),
        h("form", { className: "xt-search", onSubmit: e => { e.preventDefault(); set(Object.assign({}, clear, { q: text.trim() })); } },
          h(Icon, { n: "search", size: 18 }),
          h("input", { type: "search", placeholder: "Search videos", value: text, onChange: e => setText(e.target.value),
                       onKeyDown: e => { if (e.key === "Escape") { setText(""); set({ q: "" }); } } })),
        h("nav", { className: "xt-navs" },
          nav("home", "Home", "home", plain && st.sort === "latest", () => set(Object.assign({}, clear, { sort: "latest" }))),
          nav("shorts", "Shorts", "shorts", st.view === "shorts", () => set(Object.assign({}, clear, { view: "shorts" }))),
          nav("vr", "VR", "vr", st.view === "vr", () => set(Object.assign({}, clear, { view: "vr" }))),
          nav("movies", "Movies", "film", st.view === "movies", () => set(Object.assign({}, clear, { view: "movies" }))),
          nav("perfs", "Performers", "users", st.view === "performers", () => set(Object.assign({}, clear, { view: "performers" }))),
          nav("favs", "Favorite Performers", "heart", st.view === "favorites", () => set(Object.assign({}, clear, { view: "favorites" }))),
          nav("studs", "Studios", "building", st.view === "studios", () => set(Object.assign({}, clear, { view: "studios" }))),
          nav("favstuds", "Favorite Studios", "heart", st.view === "favstudios", () => set(Object.assign({}, clear, { view: "favstudios" }))),
          h("div", { key: "sep", className: "xt-navsep" }),
          Object.entries(SORTS).filter(([k]) => k !== "latest").map(([k, v]) =>
            nav("s-" + k, v.label, v.icon, plain && st.sort === k, () => set(Object.assign({}, clear, { sort: k }))))),
        perfs && !perfs.length ? null : h(SideList, { title: "Performers", icon: "users", entries: perfs, err: perfErr, activeKey: st.perf, round: true, limit: 8,
                      onPick: k => set(Object.assign({}, clear, { perf: k })),
                      emptyHint: "" }),
        pcats && !pcats.length ? null : h(SideList, { title: "Performer categories", icon: "users", entries: pcats, err: pcatErr,
                      activeKey: st.view === "pcat" ? st.pcat : "", round: false, limit: 10,
                      onPick: k => set(Object.assign({}, clear, { view: "pcat", pcat: k })), emptyHint: "" }),
        studs && !studs.length ? null : h(SideList, { title: "Studios", icon: "building", entries: studs, err: studErr, activeKey: st.studio, logo: true, limit: 8,
                      onPick: k => set(Object.assign({}, clear, { studio: k })),
                      emptyHint: "" }),
        h(SideList, { title: "Categories", icon: "tag", entries: cats, err: catErr, activeKey: st.tag, round: false, limit: 0,
                      onPick: k => set(Object.assign({}, clear, { tag: k })),
                      emptyHint: "Pick categories on Stash's Tags page (button \"XXX Tube categories\")." })));
  }

  // ------------------------------------------------------------------ v2.12.0: Back returns to the same spot
  // Per tube address (location.search): how far down the page was and how many items were loaded (sessionStorage,
  // this browser tab only). Browser Back / Forward or the tube's Back button -> the same number of items is loaded in
  // one go and the page scrolls back there. Clicking around inside the tube still starts at the top.
  const SCROLL_KEY = "xt-scroll-v1";
  let lastPop = 0;                       // time of the last browser Back / Forward (also when the tube isn't mounted yet)
  let pending = null;                    // {y, n, tab, seed} waiting to be restored
  let shown = 0;                         // items in the list on screen right now (feed or performer / studio list)
  let lastBack = null;                   // {key, back, t}: the list can load twice on opening (settings, then categories)
  function takeBack() {                  // the spot to restore for this load, if any
    if (pending) { lastBack = { key: window.location.search, back: pending, t: Date.now() }; const b = pending; pending = null; return b; }
    if (lastBack && lastBack.key === window.location.search && Date.now() - lastBack.t < 8000) return lastBack.back;
    return null;
  }
  window.addEventListener("popstate", () => { lastPop = Date.now(); });
  const memAll = () => { try { return JSON.parse(sessionStorage.getItem(SCROLL_KEY) || "{}"); } catch (e) { return {}; } };
  const memGet = () => memAll()[window.location.search || "?"] || null;
  function memSave(extra) {
    if (!/\/plugins?\/xxx-tube/.test(window.location.pathname)) return;
    const all = memAll(), k = window.location.search || "?";
    all[k] = Object.assign({}, all[k], { y: Math.round(window.scrollY), n: shown, t: Date.now() }, extra || {});
    const keys = Object.keys(all);
    if (keys.length > 60) keys.sort((a, b) => (all[a].t || 0) - (all[b].t || 0)).slice(0, keys.length - 60).forEach(x => delete all[x]);
    try { sessionStorage.setItem(SCROLL_KEY, JSON.stringify(all)); } catch (e) { /* storage full or off */ }
  }
  function scrollBack(y) {                // after the list is drawn; again a little later for late layout
    if (!y) return;
    const go = () => window.scrollTo(0, y);
    requestAnimationFrame(go); setTimeout(go, 120); setTimeout(go, 450);
  }
  // items to load in one go so the remembered spot exists again (a whole number of pages)
  const pagesFor = (n, per) => Math.max(1, Math.ceil((n || 0) / per));

  // endless scrolling helper
  function useSentinel(more) {
    const ref = useRef(null);
    useEffect(() => {
      const el = ref.current;
      if (!el || !("IntersectionObserver" in window)) return;
      const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) more(); }, { rootMargin: "800px" });
      io.observe(el);
      return () => io.disconnect();
    }, [more]);
    return ref;
  }

  // the same choices for the Featured tab (sorted here; rating / dates aren't loaded for featured entries)
  const featuredSort = k => {
    const byName = (a, b) => a.name.localeCompare(b.name), byCount = (a, b) => (b.count || 0) - (a.count || 0);
    if (k === "az") return byName;
    if (k === "za") return (a, b) => -byName(a, b);
    if (k === "videos") return (a, b) => byCount(a, b) || byName(a, b);
    if (k === "fewest") return (a, b) => -byCount(a, b) || byName(a, b);
    if (k === "random") { const r = new Map(); return (a, b) => { for (const x of [a, b]) if (!r.has(x.key)) r.set(x.key, Math.random()); return r.get(a.key) - r.get(b.key); }; }
    return () => 0;                                                // your own order (SidebarOrder, then A-Z)
  };
  function EntityView({ kind, cfg, featured, onPick, favorites, pcat }) {
    const fixedList = favorites || !!pcat;
    const isStudio = kind === "studio";
    const [tabSel, setTab] = useState(null);
    const tab = fixedList ? "all" : tabSel || (featured === null || (featured && featured.length) ? "featured" : "all");
    const [q, setQ] = useState("");
    const [list, setList] = useState([]);
    const [count, setCount] = useState(0);
    const [page, setPage] = useState(1);
    const [loading, setLoading] = useState(false);
    const req = useRef(0);
    const per = 60, allGenders = !!cfg.performersAllGenders;
    const [sortSel, setSortSel] = useState(() => { try { return localStorage.getItem("xt-studio-sort") || "videos"; } catch (e) { return "videos"; } });
    const changeSort = v => { setSortSel(v); if (v === "random") randSeed = Math.floor(Math.random() * 1e8); try { localStorage.setItem("xt-studio-sort", v); } catch (e) { /* ignore */ } };
    const load = pg => isStudio ? loadStudios({ q, page: pg, perPage: per, sort: sortSel, favorites })
      : loadPerformers({ q, page: pg, perPage: per, allGenders, favorites, pcat }).then(r => ({ count: r.count, items: r.performers }));
    useEffect(() => {
      if (tab !== "all") return;
      const id = ++req.current;
      const back = q ? null : takeBack();                             // v2.12.0: coming back -> load what was shown
      const k = back ? pagesFor(back.n, per) : 1;
      const t = setTimeout(() => {
        setLoading(true);
        (k > 1 ? (isStudio ? loadStudios({ q, page: 1, perPage: per * k, sort: sortSel, favorites })
                  : loadPerformers({ q, page: 1, perPage: per * k, allGenders, favorites, pcat }).then(r => ({ count: r.count, items: r.performers })))
               : load(1))
          .then(r => { if (id === req.current) { setList(r.items); setCount(r.count); setPage(k); if (back) scrollBack(back.y); } })
          .catch(() => {}).finally(() => id === req.current && setLoading(false));
      }, q ? 300 : 0);
      return () => clearTimeout(t);
    }, [tab, q, kind, favorites, pcat && pcat.key, sortSel]);
    const more = useCallback(() => {
      if (tab !== "all" || loading || list.length >= count) return;
      const id = req.current, next = page + 1;
      setLoading(true);
      load(next)
        .then(r => { if (id === req.current) { setList(l => l.concat(r.items)); setPage(next); } })
        .catch(() => {}).finally(() => id === req.current && setLoading(false));
    }, [tab, loading, list.length, count, page, q, sortSel]);
    const sentinel = useSentinel(more);
    useEffect(() => { if (tab === "all") shown = list.length; }, [tab, list.length]);
    useEffect(() => {                                                  // featured tab: nothing to load, just scroll back
      if (tab === "featured" && pending) { const b = takeBack(); if (b) scrollBack(b.y); }
    }, [tab]);
    const fq = q.trim().toLowerCase();
    const cards = tab === "featured"
      ? (featured || []).filter(e => !fq || e.label.toLowerCase().includes(fq) || (e.group || []).some(n => n.toLowerCase().includes(fq)))
          .map(e => ({ key: e.key, name: e.label, img: e.image, count: e.count, sub: e.group ? e.group.join(", ") : "", order: e.order }))
          .sort(isStudio ? featuredSort(sortSel) : () => 0)
      : list.map(p => ({ key: p.id, name: p.name, img: realImg(p.image_path), count: p.scene_count, sub: "" }));
    // switching between Performers and Studios: start over
    useEffect(() => { setTab(null); setQ(""); setList([]); setCount(0); }, [kind, favorites, pcat && pcat.key]);
    return h("div", { className: "xt-pview" },
      h("div", { className: "xt-toolbar" },
        fixedList ? null : h("div", { className: "xt-seg" },
          h("button", { className: tab === "featured" ? "xt-active" : "", onClick: () => setTab("featured") }, "Featured", featured ? ` (${featured.length})` : ""),
          h("button", { className: tab === "all" ? "xt-active" : "", onClick: () => setTab("all") }, isStudio ? "All studios" : "All performers")),
        h("label", { className: "xt-filter" }, h(Icon, { n: "search", size: 16 }),
          h("input", { type: "search", placeholder: isStudio ? "Filter studios" : "Filter performers", value: q, onChange: e => setQ(e.target.value) })),
        isStudio ? h("label", { className: "xt-sort", title: "Sort studios" }, h(Icon, { n: "sort", size: 16 }),
          h("select", { value: sortSel, onChange: e => changeSort(e.target.value) },
            Object.entries(STUDIO_SORTS).map(([k, v]) => h("option", { key: k, value: k }, v[2])))) : null),
      pcat && pcat.err ? h("div", { className: "xt-error" }, `Saved filter couldn't be used: ${pcat.err}`) : null,
      pcat && !pcat.err && !loading && !list.length ? h("div", { className: "xt-empty" }, "No performers match this saved filter.") : null,
      favorites && isStudio && !loading && !list.length ? h("div", { className: "xt-empty" },
        "No favorite studios yet. Mark one with the heart on its page in Stash.") : null,
      favorites && !isStudio && !loading && !list.length ? h("div", { className: "xt-empty" },
        "No favorite performers yet. Use \u2665 in the \"XXX Tube performers\" picker on Stash's Performers page, or the heart on a performer's page.") : null,
      tab === "featured" && featured && !featured.length ? h("div", { className: "xt-empty" },
        `No featured ${KINDS[kind].title.toLowerCase()} yet. On Stash's ${KINDS[kind].title} page, use the button "${KINDS[kind].button}".`) : null,
      h("div", { className: "xt-pgrid" + (isStudio ? " xt-sgrid" : "") }, cards.map(c =>
        h("button", { key: c.key, className: "xt-pcard" + (isStudio ? " xt-scard" : ""), onClick: () => onPick(c.key), title: c.sub || c.name },
          h("span", { className: isStudio ? "xt-splate" : "xt-pphoto" }, c.img ? h("img", { src: c.img, alt: "", loading: "lazy" }) : h("span", null, isStudio ? c.name : initials(c.name))),
          h("span", { className: "xt-pname" }, c.name),
          h("span", { className: "xt-psub" }, c.count != null ? `${c.count.toLocaleString()} video${c.count === 1 ? "" : "s"}` : "", c.sub ? DOT + c.sub : "")))),
      tab === "all" ? h("div", { ref: sentinel, className: "xt-sentinel" }, loading ? "Loading\u2026" : "") : null);
  }

  // ------------------------------------------------------------------ v2.15.0: Shorts (TikTok-style)
  // Random scenes of 10 minutes or less (setting "Shorts - max minutes"), one per screen. Swipe up / down (touch),
  // mouse wheel, arrow keys or the buttons move one scene; the visible one plays (looping), the rest are paused and
  // only the neighbours keep their video loaded. Starts muted (browsers block sound until you interact) - tap the
  // speaker to turn sound on, it stays on. Tap the video = pause / play. VR scenes are left out.
  let shortsMuted = true;
  function Shorts({ cfg, onPerf, onStudio }) {
    const maxMin = Math.max(1, Number(cfg.shortsMaxMinutes) || 15);
    const [items, setItems] = useState([]);
    const [count, setCount] = useState(0);
    const [cur, setCur] = useState(0);
    const [muted, setMuted] = useState(shortsMuted);
    const [paused, setPaused] = useState(false);
    const [err, setErr] = useState("");
    const box = useRef(null), seed = useRef(Math.floor(Math.random() * 1e8)), page = useRef(0), busy = useRef(false);
    const vids = useRef({}), lock = useRef(0);
    const loadMore = useCallback(async () => {
      if (busy.current) return;
      busy.current = true;
      try {
        const sf = { duration: { value: 15, value2: maxMin * 60, modifier: "BETWEEN" } };   // 15 s .. max minutes
        const vf = vrFilter(await vrSpec(cfg), "hide");
        if (vf) sf.AND = vf;
        page.current += 1;
        const d = await gql(`query($f: FindFilterType, $sf: SceneFilterType) { findScenes(filter: $f, scene_filter: $sf) {
            count scenes { ${SCENE_FIELDS} paths { stream } } } }`,
          { f: { page: page.current, per_page: 12, sort: `random_${seed.current}` }, sf });
        setCount(d.findScenes.count);
        setItems(old => old.concat(d.findScenes.scenes.filter(x => !old.some(o => o.id === x.id))));
      } catch (e) { setErr(e.message); }
      busy.current = false;
    }, [cfg, maxMin]);
    useEffect(() => { loadMore(); }, [loadMore]);
    // fill the space under the top bar
    useEffect(() => {
      const fit = () => { const b = box.current; if (!b) return;
        const top = b.getBoundingClientRect().top + window.scrollY;
        b.style.height = Math.max(320, window.innerHeight - top - 8) + "px"; };
      fit(); window.addEventListener("resize", fit);
      return () => window.removeEventListener("resize", fit);
    }, [items.length > 0]);
    // which one is on screen
    useEffect(() => {
      const b = box.current; if (!b) return;
      const io = new IntersectionObserver(es => es.forEach(e => {
        if (e.isIntersecting && e.intersectionRatio > 0.6) setCur(Number(e.target.dataset.i));
      }), { root: b, threshold: [0.6] });
      b.querySelectorAll(".xt-short").forEach(el => io.observe(el));
      return () => io.disconnect();
    }, [items.length]);
    useEffect(() => { if (items.length && cur >= items.length - 4 && items.length < count) loadMore(); }, [cur, items.length, count]);
    // play the visible one, pause the others
    useEffect(() => {
      setPaused(false);
      Object.entries(vids.current).forEach(([i, v]) => {
        if (!v) return;
        if (Number(i) === cur) { v.muted = shortsMuted; const p = v.play(); if (p) p.catch(() => {}); }
        else { v.pause(); }
      });
    }, [cur, items.length]);
    const go = useCallback(d => {
      const b = box.current; if (!b) return;
      const n = Math.max(0, Math.min(items.length - 1, cur + d));
      const el = b.querySelector(`.xt-short[data-i="${n}"]`);
      if (el) b.scrollTo({ top: el.offsetTop, behavior: "smooth" });
    }, [cur, items.length]);
    // mouse wheel / keys: one scene per gesture
    useEffect(() => {
      const b = box.current; if (!b) return;
      const onWheel = e => { e.preventDefault(); const t = Date.now(); if (t - lock.current < 650 || Math.abs(e.deltaY) < 8) return; lock.current = t; go(e.deltaY > 0 ? 1 : -1); };
      const onKey = e => {
        if (/INPUT|TEXTAREA|SELECT/.test((e.target && e.target.tagName) || "")) return;
        if (e.key === "ArrowDown" || e.key === "j" || e.key === "PageDown") { e.preventDefault(); go(1); }
        else if (e.key === "ArrowUp" || e.key === "k" || e.key === "PageUp") { e.preventDefault(); go(-1); }
        else if (e.key === " ") { e.preventDefault(); toggle(); }
        else if (e.key === "m") toggleMute();
      };
      b.addEventListener("wheel", onWheel, { passive: false });
      window.addEventListener("keydown", onKey);
      return () => { b.removeEventListener("wheel", onWheel); window.removeEventListener("keydown", onKey); };
    });
    const toggle = () => { const v = vids.current[cur]; if (!v) return; if (v.paused) { v.play().catch(() => {}); setPaused(false); } else { v.pause(); setPaused(true); } };
    const toggleMute = () => { shortsMuted = !shortsMuted; setMuted(shortsMuted); const v = vids.current[cur]; if (v) { v.muted = shortsMuted; if (!shortsMuted) v.play().catch(() => {}); } };
    if (err) return h("div", { className: "xt-error" }, err);
    if (!items.length) return h("div", { className: "xt-empty" }, busy.current || !count ? "Loading shorts\u2026" : `No scenes of ${maxMin} minutes or less.`);
    return h("div", { className: "xt-shorts-wrap" },
      h("div", { className: "xt-shorts", ref: box },
        items.map((s, i) => {
          const near = Math.abs(i - cur) <= 1, f = (s.files || [])[0] || {};
          const src = s.paths.stream;
          return h("section", { key: s.id, className: "xt-short", "data-i": i },
            near ? h("video", { ref: v => { vids.current[i] = v; }, className: "xt-short-video", src, poster: s.paths.screenshot,
                                playsInline: true, loop: true, muted: muted, preload: i === cur ? "auto" : "metadata",
                                onClick: toggle,
                                onError: e => { const v = e.target; if (!v.dataset.tried) { v.dataset.tried = "1"; v.src = src.replace(/\/stream(\?|$)/, "/stream.mp4$1"); } },
                                onTimeUpdate: e => { const v = e.target, bar = v.parentNode && v.parentNode.querySelector(".xt-short-bar i");
                                  if (bar && v.duration) bar.style.width = (100 * v.currentTime / v.duration) + "%"; } })
                 : h("img", { className: "xt-short-video", src: s.paths.screenshot, alt: "", loading: "lazy" }),
            i === cur && paused ? h("div", { className: "xt-short-paused", onClick: toggle }, "\u25B6") : null,
            h("div", { className: "xt-short-info" },
              s.studio ? h("button", { className: "xt-short-studio", onClick: () => onStudio(s.studio.id) }, s.studio.name) : null,
              h(Link, { to: `/scenes/${s.id}`, className: "xt-short-title" }, titleOf(s)),
              (s.performers || []).length ? h("div", { className: "xt-short-perfs" },
                s.performers.map(p => h("button", { key: p.id, onClick: () => onPerf(p.id) }, p.name))) : null,
              h("div", { className: "xt-short-meta" }, [fmtDur(f.duration), quality(f)].filter(Boolean).join(DOT))),
            h("div", { className: "xt-short-bar" }, h("i")));
        })),
      h("div", { className: "xt-short-side" },
        h("button", { title: muted ? "Sound on (m)" : "Mute (m)", onClick: toggleMute }, h(Icon, { n: muted ? "mute" : "sound", size: 22 })),
        h("button", { title: "Previous (\u2191)", onClick: () => go(-1), disabled: cur === 0 }, h(Icon, { n: "up", size: 22 })),
        h("button", { title: "Next (\u2193)", onClick: () => go(1) }, h(Icon, { n: "down", size: 22 })),
        h("span", { className: "xt-short-count" }, `${cur + 1} / ${count.toLocaleString()}`)));
  }

  function XxxTube() {
    const [st, setSt] = useState(readUrl);
    const [cfg, setCfg] = useState(null);
    const [cats, setCats] = useState(null), [catErr, setCatErr] = useState("");
    const [perfs, setPerfs] = useState(null), [perfErr, setPerfErr] = useState("");
    const [studs, setStuds] = useState(null), [studErr, setStudErr] = useState("");
    const [pcats, setPcats] = useState(null), [pcatErr, setPcatErr] = useState("");
    const [perfInfo, setPerfInfo] = useState(null), [studInfo, setStudInfo] = useState(null);
    const [scenes, setScenes] = useState([]);
    const [count, setCount] = useState(0);
    const [page, setPage] = useState(1);
    const [loading, setLoading] = useState(false);
    const [err, setErr] = useState("");
    const [sideOpen, setSideOpen] = useState(false);
    // v2.12.0: opened by browser Back (e.g. from a scene) -> come back to the remembered spot
    if (pending === null && Date.now() - lastPop < 2500 && memGet()) { pending = memGet(); lastPop = 0; }
    const [favTab, setFavTab] = useState(() => (pending && pending.tab) || "performers");
    const tabbed = st.view === "favorites" || st.view === "favstudios" || st.view === "pcat";
    const firstView = useRef(true);
    useEffect(() => {                                                  // a new view starts on its first tab - unless coming back
      if (firstView.current) { firstView.current = false; return; }
      setFavTab((pending && pending.tab) || "performers");
    }, [st.view, st.pcat]);
    const favTabRef = useRef(favTab);
    favTabRef.current = favTab;
    const feed = !st.view || st.view === "vr" || st.view === "movies" || (tabbed && favTab === "videos");
    const seed = useRef((pending && pending.seed) || Math.floor(Math.random() * 1e8));
    useEffect(() => {                                                  // remember the spot while scrolling (and on leaving)
      let t = 0;
      const save = () => memSave({ tab: favTabRef.current, seed: seed.current });
      const onScroll = () => { if (!t) t = setTimeout(() => { t = 0; save(); }, 200); };
      window.addEventListener("scroll", onScroll, { passive: true });
      return () => { window.removeEventListener("scroll", onScroll); clearTimeout(t); save(); };
    }, []);
    const reqId = useRef(0);

    useEffect(() => { document.title = "XXX Tube"; settings().then(setCfg); }, []);
    useEffect(() => {
      if (!cfg) return;
      loadFeatured("tag", cfg).then(setCats).catch(e => setCatErr(e.message));
      loadFeatured("performer", cfg).then(setPerfs).catch(e => setPerfErr(e.message));
      loadFeatured("studio", cfg).then(setStuds).catch(e => setStudErr(e.message));
      loadPerformerCats(cfg).then(setPcats).catch(e => setPcatErr(e.message));
    }, [cfg]);

    const depth = useRef(0);                                         // steps taken inside the tube
    const stRef = useRef(st);
    stRef.current = st;
    const set = useCallback(patch => {
      const n = Object.assign({}, stRef.current, patch);             // history push outside the state updater
      memSave({ tab: favTabRef.current, seed: seed.current });       // v2.12.0: remember the spot on the page we leave
      pending = null; lastBack = null;                               // ... and the next page starts at the top
      if (writeUrl(n)) depth.current++;
      stRef.current = n;
      setSt(n);
      setSideOpen(false);
      if (patch.sort === "random") seed.current = Math.floor(Math.random() * 1e8);
      window.scrollTo({ top: 0 });
    }, []);
    const onPerf = useCallback(id => set({ perf: String(id), studio: "", tag: "", q: "", view: "" }), [set]);
    const onStudio = useCallback(id => set({ studio: String(id), perf: "", tag: "", q: "", view: "" }), [set]);

    // browser Back / Forward (and the Back button) -> state from the address
    useEffect(() => {
      const onPop = () => {
        if (!/\/plugins?\/xxx-tube/.test(window.location.pathname)) return;
        depth.current = Math.max(0, depth.current - 1);
        pending = memGet(); lastPop = 0; lastBack = null;              // v2.12.0: back to the remembered spot
        if (pending && pending.seed) seed.current = pending.seed;
        setSt(readUrl()); setSideOpen(false);
      };
      window.addEventListener("popstate", onPop);
      return () => window.removeEventListener("popstate", onPop);
    }, []);
    const isHome = !st.q && !st.tag && !st.perf && !st.studio && !st.pcat && !st.view && st.sort === "latest";
    const goBack = () => {
      if (depth.current > 0) window.history.back();
      else set({ q: "", tag: "", perf: "", studio: "", pcat: "", view: "", sort: "latest" });   // opened directly: Back = Home
    };

    // header data for a performer that isn't a featured entry
    useEffect(() => {
      setPerfInfo(null);
      if (!st.perf || st.perf.includes(",")) return;
      gql("query($id: ID!) { findPerformer(id: $id) { id name image_path scene_count } }", { id: st.perf })
        .then(d => setPerfInfo(d.findPerformer)).catch(() => {});
    }, [st.perf]);
    useEffect(() => {
      setStudInfo(null);
      if (!st.studio || st.studio.includes(",")) return;
      gql("query($id: ID!) { findStudio(id: $id) { id name image_path } }", { id: st.studio })
        .then(d => setStudInfo(d.findStudio)).catch(() => {});
    }, [st.studio]);

    useEffect(() => {
      if (!cfg || !feed) return;
      const id = ++reqId.current;
      setLoading(true); setErr(""); setScenes([]); setPage(1); setCount(0);
      const back = takeBack();                                         // v2.12.0: coming back -> load what was shown
      const per = Number(cfg.perPage) || 40, k = back ? pagesFor(back.n, per) : 1;
      loadScenes(Object.assign({}, st, { favFeed: st.view === "favorites", favStudios: st.view === "favstudios", movies: st.view === "movies", pcat: st.view === "pcat" && pcats ? pcats.find(e => e.key === st.pcat) || null : null, page: 1, perPage: per * k, exact: !!cfg.exactTagOnly, seed: seed.current, vr: vrMode(st, cfg, favTab), cfg }))
        .then(r => { if (id === reqId.current) { setScenes(r.scenes); setCount(r.count); setPage(k); if (back) scrollBack(back.y);
          setErr(r.noMovieTag ? `No tag named "${(cfg && cfg.movieTag) || "Movie"}" in Stash - create it (or set 'Movies tag' in the plugin settings) and tag your movies with it.` : ""); } })
        .catch(e => id === reqId.current && setErr(e.message))
        .finally(() => id === reqId.current && setLoading(false));
    }, [cfg, st.q, st.tag, st.perf, st.studio, st.pcat, st.sort, st.view, favTab, pcats]);

    const more = useCallback(() => {
      if (loading || !cfg || !feed || scenes.length >= count) return;
      const id = reqId.current, next = page + 1;
      setLoading(true);
      loadScenes(Object.assign({}, st, { favFeed: st.view === "favorites", favStudios: st.view === "favstudios", movies: st.view === "movies", pcat: st.view === "pcat" && pcats ? pcats.find(e => e.key === st.pcat) || null : null, page: next, perPage: Number(cfg.perPage) || 40, exact: !!cfg.exactTagOnly, seed: seed.current, vr: vrMode(st, cfg, favTab), cfg }))
        .then(r => { if (id === reqId.current) { setScenes(prev => prev.concat(r.scenes)); setPage(next); } })
        .catch(e => id === reqId.current && setErr(e.message))
        .finally(() => id === reqId.current && setLoading(false));
    }, [loading, cfg, scenes.length, count, page, st]);
    const sentinel = useSentinel(more);
    useEffect(() => { if (feed) shown = scenes.length; }, [feed, scenes.length]);

    const cat = cats && cats.find(e => e.key === st.tag);
    const fperf = perfs && perfs.find(e => e.key === st.perf);
    const fstud = studs && studs.find(e => e.key === st.studio);
    const sHead = fstud ? { name: fstud.label, img: fstud.image, sub: fstud.group ? fstud.group.join(", ") : "", link: fstud.ids.length === 1 ? KINDS.studio.stashLink(fstud.ids[0]) : null }
                : studInfo ? { name: studInfo.name, img: realImg(studInfo.image_path), sub: "", link: KINDS.studio.stashLink(studInfo.id) } : null;
    const pHead = fperf ? { name: fperf.label, img: fperf.image, sub: fperf.group ? fperf.group.join(", ") : "", link: fperf.ids.length === 1 ? KINDS.performer.stashLink(fperf.ids[0]) : null }
                : perfInfo ? { name: perfInfo.name, img: realImg(perfInfo.image_path), sub: "", link: KINDS.performer.stashLink(perfInfo.id) } : null;
    const pc = st.view === "pcat" && pcats ? pcats.find(e => e.key === st.pcat) : null;
    const heading = st.view === "performers" ? "Performers" : st.view === "favorites" ? "Favorite Performers" : st.view === "favstudios" ? "Favorite Studios" : st.view === "pcat" ? (pc ? pc.label : "Performers") : st.view === "studios" ? "Studios" : st.view === "vr" ? "VR" : st.view === "movies" ? "Movies" : st.view === "shorts" ? "Shorts" : st.q ? `Results for \u201c${st.q}\u201d` : st.perf ? (pHead ? pHead.name : "Performer")
                  : cat ? cat.label : st.sort === "latest" ? "Home" : SORTS[st.sort].label;
    const chips = Object.entries(SORTS).map(([k, v]) =>
      h("button", { key: k, className: "xt-chip" + (st.sort === k ? " xt-active" : ""), onClick: () => set({ sort: k }) }, h(Icon, { n: v.icon, size: 15 }), v.label));

    return h("div", { className: "xt-root" },
      h(Sidebar, { st, set, cats, catErr, perfs, perfErr, pcats, pcatErr, studs, studErr, open: sideOpen, onClose: () => setSideOpen(false) }),
      h("main", { className: "xt-main" },
        h("header", { className: "xt-top" },
          h("button", { className: "xt-burger", onClick: () => setSideOpen(o => !o), title: "Menu" }, h(Icon, { n: "menu" })),
          isHome ? null : h("button", { className: "xt-back", onClick: goBack, title: "Back" }, h(Icon, { n: "back", size: 20 })),
          st.perf && pHead ? h("div", { className: "xt-hero" },
              h("span", { className: "xt-hero-photo" }, pHead.img ? h("img", { src: pHead.img, alt: "" }) : h("span", null, initials(pHead.name))),
              h("div", null, h("h2", null, pHead.name),
                h("div", { className: "xt-hero-sub" }, `${count.toLocaleString()} video${count === 1 ? "" : "s"}`, pHead.sub ? DOT + pHead.sub : "",
                  pHead.link ? h(React.Fragment, null, DOT, h(Link, { to: pHead.link }, "Open in Stash")) : null)))
            : st.studio && sHead ? h("div", { className: "xt-hero" },
              h("span", { className: "xt-hero-photo xt-hero-logo" }, sHead.img ? h("img", { src: sHead.img, alt: "" }) : h(Icon, { n: "building", size: 28 })),
              h("div", null, h("h2", null, sHead.name),
                h("div", { className: "xt-hero-sub" }, `${count.toLocaleString()} video${count === 1 ? "" : "s"}`, sHead.sub ? DOT + sHead.sub : "",
                  sHead.link ? h(React.Fragment, null, DOT, h(Link, { to: sHead.link }, "Open in Stash")) : null)))
            : pc ? h("div", { className: "xt-hero" },
              h("span", { className: "xt-hero-photo xt-sq" }, pc.image ? h("img", { src: pc.image, alt: "" }) : h(Icon, { n: "users", size: 28 })),
              h("div", null, h("h2", null, pc.label),
                h("div", { className: "xt-hero-sub" }, `${(pc.count || 0).toLocaleString()} performer${pc.count === 1 ? "" : "s"}`,
                  favTab === "videos" ? DOT + `${count.toLocaleString()} video${count === 1 ? "" : "s"}` : "")))
            : cat ? h("div", { className: "xt-hero" },
              h("span", { className: "xt-hero-photo xt-sq" }, cat.image ? h("img", { src: cat.image, alt: "" }) : h(Icon, { n: "tag", size: 28 })),
              h("div", null, h("h2", null, cat.label),
                h("div", { className: "xt-hero-sub" }, `${count.toLocaleString()} video${count === 1 ? "" : "s"}`, cat.group ? DOT + cat.group.join(", ") : "")))
            : h(React.Fragment, null, h("h2", null, heading),
                !feed ? null : h("span", { className: "xt-total" }, loading && !scenes.length ? "" : `${count.toLocaleString()} video${count === 1 ? "" : "s"}`))),
        tabbed ? h("div", { className: "xt-toolbar" },
          h("div", { className: "xt-seg" },
            h("button", { className: favTab === "performers" ? "xt-active" : "", onClick: () => setFavTab("performers") }, st.view === "favstudios" ? "Studios" : "Performers"),
            h("button", { className: favTab === "videos" ? "xt-active" : "", onClick: () => setFavTab("videos") }, "Latest videos"))) : null,
        st.view === "shorts"
          ? (cfg ? h(Shorts, { cfg, onPerf, onStudio }) : null)
          : !feed
          ? (cfg ? h(EntityView, { kind: st.view === "studios" || st.view === "favstudios" ? "studio" : "performer", cfg,
                                   favorites: st.view === "favorites" || st.view === "favstudios", pcat: st.view === "pcat" ? pc : null,
                                   featured: st.view === "studios" || st.view === "favstudios" ? studs : perfs,
                                   onPick: st.view === "studios" || st.view === "favstudios" ? onStudio : onPerf }) : null)
          : h(React.Fragment, null,
              h("div", { className: "xt-chips" }, chips),
              err ? h("div", { className: "xt-error" }, err) : null,
              h("div", { className: "xt-grid" }, scenes.map(s => h(VideoCard, { key: s.id, s, onPerf, onStudio }))),
              !loading && !err && !scenes.length ? h("div", { className: "xt-empty" }, "No videos found.") : null,
              h("div", { ref: sentinel, className: "xt-sentinel" }, loading ? "Loading\u2026" :
                scenes.length && scenes.length < count ? h("button", { className: "xt-chip", onClick: more }, "Load more") : ""))));
  }

  // ------------------------------------------------------------------ pickers on the Tags / Performers pages
  let cfInput = null;
  async function customFieldsInput() {
    if (cfInput) return cfInput;
    try {
      const d = await gql('{ __type(name: "CustomFieldsInput") { inputFields { name } } }');
      cfInput = new Set(((d.__type || {}).inputFields || []).map(f => f.name));
    } catch (e) { cfInput = new Set(["partial"]); }
    return cfInput;
  }
  // on: featured yes/no; alias: undefined = unchanged, "" = remove, text = set
  // fav: undefined = unchanged, true/false = Stash's own performer "favorite" flag
  async function saveItem(kind, item, field, on, alias, fav) {
    const fields = await customFieldsInput();
    const cur = Object.assign({}, item.custom_fields || {});
    const key = cfKey(cur, field) || field, akey = cfKey(cur, field + "Alias") || field + "Alias";
    const set = {}, del = [];
    if (on) set[key] = true; else if (key in cur) del.push(key);
    if (alias !== undefined) { if (alias) set[akey] = alias; else if (akey in cur) del.push(akey); }
    let cf;
    if (fields.has("partial") && (!del.length || fields.has("remove"))) {
      cf = {};
      if (Object.keys(set).length) cf.partial = set;
      if (del.length) cf.remove = del;
    } else if (fields.has("partial")) {
      cf = { partial: Object.assign({}, set, ...del.map(k => ({ [k]: k === key ? false : "" }))) };
    } else {
      for (const k of del) delete cur[k];
      cf = { full: Object.assign(cur, set) };
    }
    const hasCf = !!(cf.partial || cf.remove || cf.full);
    if (!hasCf && fav === undefined) return { custom_fields: item.custom_fields, favorite: item.favorite };
    const K = KINDS[kind];
    const m = `mutation($i: ${K.input}!) { r: ${K.mutation}(input: $i) { id custom_fields${kind === "performer" ? " favorite" : ""} } }`;
    const input = c => Object.assign({ id: item.id }, hasCf ? { custom_fields: c } : {}, fav !== undefined ? { favorite: fav } : {});
    try {
      return (await gql(m, { i: input(cf) })).r;
    } catch (e) {
      if (on && cf.partial && cf.partial[key] === true) { cf.partial[key] = "True"; return (await gql(m, { i: input(cf) })).r; }
      throw e;
    }
  }
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
    }
    for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : document.createTextNode(String(k)));
    return e;
  }
  const MAX_ROWS = 400;

  async function openPicker(kind) {
    if (document.querySelector(".xt-modal-back")) return;
    const K = KINDS[kind];
    const field = fieldName(await settings());
    const cfgAll = await settings();
    const status = el("span", { class: "xt-m-status" }, "Loading\u2026");
    const list = el("div", { class: "xt-m-list" });
    const search = el("input", { type: "search", placeholder: `Filter ${K.title.toLowerCase()}`, class: "xt-m-filter" });
    const onlyChecked = el("input", { type: "checkbox" });
    const showEmpty = el("input", { type: "checkbox" });
    const showBlocked = el("input", { type: "checkbox" });
    const showOther = el("input", { type: "checkbox" });
    const onlyFav = el("input", { type: "checkbox" });
    const onlyDb = el("input", { type: "checkbox" });                  // v2.16.0: tags - StashDB-linked only
    if (cfgAll.performersAllGenders) showOther.checked = true;
    const save = el("button", { class: "btn btn-primary", disabled: true }, "Save");
    const close = () => { back.remove(); document.removeEventListener("keydown", esc); };
    const esc = e => { if (e.key === "Escape" && !e.target.closest?.(".xt-m-alias")) close(); };
    const back = el("div", { class: "xt-modal-back xt-m-" + kind, onclick: e => { if (e.target === back) close(); } },
      el("div", { class: "xt-modal", role: "dialog" },
        el("div", { class: "xt-m-head" },
          el("h4", null, el("span", { class: "xt-logo-img xt-m-logoimg" }), ` ${K.title.toLowerCase()}`),
          el("button", { class: "xt-m-x", title: "Close", onclick: close }, "\u00d7")),
        el("p", { class: "xt-m-help" }, kind === "tag" ? "Every scene tag, with or without a StashDB ID (\"local\" = not on StashDB). Checked ones" : `${K.title} with a StashDB ID. Checked ones get the custom field `, el("b", null, field),
          " = ", el("b", null, "true"), ` and show in the XXX Tube sidebar; unchecking removes it. An alias (`, el("b", null, field + "Alias"),
          ") is shown instead of the name; ", el("b", null, "the same alias groups"), " several into one entry.",
          kind === "performer" ? " \u2665 = Stash favorite (shown under Favorite Performers in XXX Tube)." : ""),
        el("div", { class: "xt-m-tools" }, search,
          el("label", { class: "xt-m-only" }, onlyChecked, " checked only"),
          el("label", { class: "xt-m-only", title: "Without scenes" }, showEmpty, " show empty"),
          kind === "tag" ? el("label", { class: "xt-m-only", title: "On Whisparr's tag exclusion list (Whisparr Sync)" }, showBlocked, " show blocked") : null,
          kind === "tag" ? el("label", { class: "xt-m-only", title: "Hide tags that aren't linked to StashDB" }, onlyDb, " StashDB only") : null,
          kind === "performer" ? el("label", { class: "xt-m-only", title: "Male and other genders" }, showOther, " show male / other") : null,
          kind === "performer" ? el("label", { class: "xt-m-only", title: "Only Stash favorites" }, onlyFav, " favorites only") : null,
          el("button", { class: "btn btn-secondary btn-sm", onclick: () => setAll(true) }, "Check shown"),
          el("button", { class: "btn btn-secondary btn-sm", onclick: () => setAll(false) }, "Uncheck shown")),
        list,
        el("div", { class: "xt-m-foot" }, status, el("button", { class: "btn btn-secondary", onclick: close }, "Cancel"), save)));
    document.body.append(back);
    document.addEventListener("keydown", esc);
    search.focus();

    let items = [], exclOk = kind !== "tag";
    const want = new Map(), had = new Map(), alias = new Map(), aliasHad = new Map(), fav = new Map(), favHad = new Map();
    try {
      // v2.16.0: every tag (local tags too); performers / studios still need a StashDB ID
      items = (await fetchItems(kind)).filter(t => kind === "tag" || (t.stash_ids || []).length);
      if (kind === "tag") { const ex = await whisparrExcluded(); exclOk = !!ex; for (const t of items) t.blocked = !!(ex && ex.has(String(t.id))); }
      for (const t of items) {
        t.empty = !t.scene_count; t.local = !(t.stash_ids || []).length;
        t.other = kind === "performer" && !!t.gender && t.gender !== "FEMALE";
        const on = truthy(cfGet(t.custom_fields, field)), a = String(cfGet(t.custom_fields, field + "Alias") ?? "").trim();
        had.set(t.id, on); want.set(t.id, on); aliasHad.set(t.id, a); alias.set(t.id, a);
        favHad.set(t.id, !!t.favorite); fav.set(t.id, !!t.favorite);
      }
    } catch (e) { status.textContent = "Couldn't load: " + e.message; return; }
    const aliasChanged = t => (alias.get(t.id) || "").trim() !== aliasHad.get(t.id);
    const favChanged = t => fav.get(t.id) !== favHad.get(t.id);
    const changed = t => want.get(t.id) !== had.get(t.id) || aliasChanged(t) || favChanged(t);
    const changes = () => items.filter(changed);
    const hidden = t => !had.get(t.id) && !favHad.get(t.id) && ((t.empty && !showEmpty.checked) || (t.blocked && !showBlocked.checked) || (t.other && !showOther.checked));
    const dl = el("datalist", { id: "xt-m-aliases" });
    back.append(dl);
    const aliasList = () => {
      const s = new Set(); for (const t of items) { const a = (alias.get(t.id) || "").trim(); if (a) s.add(a); }
      dl.replaceChildren(...[...s].sort().map(a => el("option", { value: a })));
    };
    aliasList();
    const refresh = () => {
      const n = changes().length, on = [...want.values()].filter(Boolean).length, hid = items.filter(hidden).length;
      status.textContent = `${(items.length - hid).toLocaleString()} shown${DOT}${on} checked` + (n ? `${DOT}${n} change${n > 1 ? "s" : ""}` : "")
        + (hid ? `${DOT}${hid.toLocaleString()} hidden` : "") + (exclOk ? "" : `${DOT}Whisparr exclusions unavailable`);
      save.disabled = !n; save.textContent = n ? `Save ${n}` : "Save";
    };
    const shown = () => {
      const q = search.value.trim().toLowerCase();
      return items.filter(t => !hidden(t) && (!q || t.name.toLowerCase().includes(q) || (alias.get(t.id) || "").toLowerCase().includes(q))
                               && (!onlyChecked.checked || want.get(t.id)) && (!onlyFav.checked || fav.get(t.id)) && (!onlyDb.checked || !t.local));
    };
    const groupSize = t => { const a = (alias.get(t.id) || "").trim().toLowerCase();
      return a ? items.filter(x => want.get(x.id) && (alias.get(x.id) || "").trim().toLowerCase() === a).length : 0; };
    const draw = () => {
      const all = shown(), rows = all.slice(0, MAX_ROWS);
      list.replaceChildren(...rows.map(t => {
        const mark = () => row.classList.toggle("xt-m-changed", changed(t));
        const cb = el("input", { type: "checkbox", onchange: () => { want.set(t.id, cb.checked); ai.disabled = !cb.checked; mark(); refresh(); } });
        cb.checked = want.get(t.id);
        const ai = el("input", { type: "text", class: "xt-m-alias", placeholder: "Alias / group (optional)", maxlength: "60", list: "xt-m-aliases",
                                 title: "Shown in the XXX Tube sidebar instead of the name; the same alias groups entries",
                                 oninput: () => { alias.set(t.id, ai.value); mark(); refresh(); }, onchange: () => { aliasList(); draw(); } });
        ai.value = alias.get(t.id) || ""; ai.disabled = !cb.checked;
        const g = groupSize(t);
        const row = el("div", { class: "xt-m-row" + (changed(t) ? " xt-m-changed" : "") },
          el("label", { class: "xt-m-pick" }, cb,
            realImg(t.image_path) ? el("img", { src: t.image_path, loading: "lazy", alt: "", class: kind === "performer" ? "xt-m-face" : kind === "studio" ? "xt-m-logo" : "" })
                                  : el("span", { class: "xt-m-noimg" }, kind === "tag" ? "#" : initials(t.name)),
            el("span", { class: "xt-m-name", title: t.name }, t.name),
            t.blocked ? el("span", { class: "xt-m-flag", title: "Excluded in Whisparr" }, "blocked") : null,
            kind === "tag" && t.local ? el("span", { class: "xt-m-flag xt-m-local", title: "Not linked to StashDB - a Stash-only tag" }, "local") : null),
          kind === "performer" ? (() => {
            const star = el("button", { type: "button", class: "xt-m-fav" + (fav.get(t.id) ? " xt-on" : ""), title: "Favorite (Stash's own favorite flag)",
              onclick: () => { fav.set(t.id, !fav.get(t.id)); star.classList.toggle("xt-on", fav.get(t.id)); star.textContent = fav.get(t.id) ? "\u2665" : "\u2661"; mark(); refresh(); } },
              fav.get(t.id) ? "\u2665" : "\u2661");
            return star; })() : null,
          g > 1 ? el("span", { class: "xt-m-group", title: `${g} checked share this alias - one entry` }, `group of ${g}`) : null,
          ai,
          el("span", { class: "xt-m-count" }, (t.scene_count || 0).toLocaleString()));
        return row;
      }));
      if (!rows.length) list.append(el("div", { class: "xt-note" }, "Nothing matches."));
      if (all.length > MAX_ROWS) list.append(el("div", { class: "xt-note" }, `${(all.length - MAX_ROWS).toLocaleString()} more - type in the filter to find them.`));
    };
    function setAll(v) { for (const t of shown()) want.set(t.id, v); draw(); refresh(); }
    let ft = null;
    search.addEventListener("input", () => { clearTimeout(ft); ft = setTimeout(draw, 150); });
    for (const b of [onlyChecked, showEmpty, showBlocked, showOther, onlyFav, onlyDb]) b.addEventListener("change", () => { draw(); refresh(); });
    draw(); refresh();

    save.addEventListener("click", async () => {
      const todo = changes(); let done = 0; const failed = [];
      save.disabled = true;
      for (let i = 0; i < todo.length; i += 4) {
        await Promise.all(todo.slice(i, i + 4).map(async t => {
          try {
            const a = (alias.get(t.id) || "").trim();
            const r = await saveItem(kind, t, field, want.get(t.id), aliasChanged(t) ? a : undefined, favChanged(t) ? fav.get(t.id) : undefined);
            t.custom_fields = r.custom_fields; had.set(t.id, want.get(t.id)); aliasHad.set(t.id, a); alias.set(t.id, a);
            if (favChanged(t)) { t.favorite = fav.get(t.id); favHad.set(t.id, t.favorite); }
          } catch (e) { failed.push(`${t.name}: ${e.message}`); }
          status.textContent = `Saving ${++done}/${todo.length}\u2026`;
        }));
      }
      if (failed.length) { status.textContent = `${failed.length} failed - ${failed[0]}`; console.warn("[XXX Tube]", failed); draw(); refresh(); }
      else { status.textContent = `Saved ${done}`; draw(); setTimeout(refresh, 1500); }
    });
  }

  // ------------------------------------------------------------------ v2.14.0: suggested category groups (Tags page)
  // tag_groups.py (same plugin) suggests groups of similar tags - shared words and StashDB categories, tags with
  // N+ scenes. Here the user ticks / unticks tags, renames the group and saves: Sidebar = true + SidebarAlias = name
  // (the same fields as the categories picker; the same alias = one entry in the tube's Categories).
  async function openGroupSuggest() {
    if (document.querySelector(".xt-modal-back")) return;
    const cfg = await settings(), field = fieldName(cfg);
    let minScenes = Number(cfg.groupMinScenes) || 10;
    const status = el("span", { class: "xt-m-status" }, "Working out groups\u2026 (the first time also reads StashDB's categories)");
    const list = el("div", { class: "xt-m-list xt-g-list" });
    const search = el("input", { type: "search", placeholder: "Filter groups or tags", class: "xt-m-filter" });
    const source = el("select", { class: "xt-m-filter xt-g-source" },
      el("option", { value: "" }, "All suggestions"), el("option", { value: "words" }, "Shared words"),
      el("option", { value: "stashdb" }, "StashDB categories"));
    const hideDone = el("input", { type: "checkbox", checked: true });
    const minBox = el("input", { type: "number", min: 1, value: minScenes, class: "xt-m-filter xt-g-min", title: "Only tags used in at least this many scenes" });
    const close = () => { back.remove(); document.removeEventListener("keydown", esc); };
    const esc = e => { if (e.key === "Escape" && !/INPUT|SELECT/.test(e.target.tagName)) close(); };
    const back = el("div", { class: "xt-modal-back xt-m-groups", onclick: e => { if (e.target === back) close(); } },
      el("div", { class: "xt-modal xt-g", role: "dialog" },
        el("div", { class: "xt-m-head" },
          el("h4", null, el("span", { class: "xt-logo-img xt-m-logoimg" }), " suggested category groups"),
          el("button", { class: "xt-m-x", title: "Close", onclick: close }, "\u00d7")),
        el("p", { class: "xt-m-help" }, "Similar tags, grouped by ", el("b", null, "shared words"), " (Blowjob, Blowjob - POV, Sloppy Blowjob) and by ",
          el("b", null, "StashDB categories"), " (Hair Color, Breasts ...). Untick tags that don't belong, rename the group if you like and click ",
          el("b", null, "Save group"), `: the ticked tags get ${field} = true and ${field}Alias = the group name, so they show as one entry in the tube's Categories. `,
          "Unticking a tag that is already in this group takes it out. Nothing changes until you save."),
        el("div", { class: "xt-m-tools" }, search, source,
          el("label", { class: "xt-m-only", title: "Only tags used in at least this many scenes" }, "min scenes ", minBox),
          el("label", { class: "xt-m-only" }, hideDone, " hide groups already set up"),
          el("button", { class: "btn btn-secondary btn-sm", onclick: () => load(true) }, "Refresh")),
        list,
        el("div", { class: "xt-m-foot" }, status, el("button", { class: "btn btn-secondary", onclick: close }, "Close"))));
    document.body.append(back);
    document.addEventListener("keydown", esc);

    let groups = [], limit = 40;
    async function load(refresh) {
      minScenes = Math.max(1, Number(minBox.value) || 10);
      status.textContent = "Working out groups\u2026";
      list.replaceChildren();
      try {
        const d = await gql('mutation($a: Map) { runPluginOperation(plugin_id: "xxx-tube", args: $a) }',
                            { a: { mode: "suggest_groups", minScenes, refresh: !!refresh } });
        const o = d && d.runPluginOperation;
        if (!o || !o.groups) throw new Error((o && o.error) || "no answer from tag_groups.py");
        groups = o.groups.map(g => Object.assign(g, { name: g.label, pick: new Map(g.members.map(m => [m.id, !m.alias || m.alias === g.label])) }));
        status.textContent = `${groups.length} suggestions from ${o.tags.toLocaleString()} tags with ${o.minScenes}+ scenes`
          + (o.stashdb ? "" : `${DOT}StashDB not set up - word groups only`);
        limit = 40; draw();
      } catch (e) { status.textContent = "Couldn't work out groups: " + e.message; }
    }
    const visible = () => {
      const q = search.value.trim().toLowerCase();
      return groups.filter(g => (!source.value || g.source === source.value) && (!hideDone.checked || !g.done)
        && (!q || g.name.toLowerCase().includes(q) || g.members.some(m => m.name.toLowerCase().includes(q))));
    };
    function card(g) {
      const name = el("input", { type: "text", class: "xt-g-name", value: g.name, title: "Group name (shown in the tube)" });
      const info = el("span", { class: "xt-g-info" });
      const msg = el("span", { class: "xt-g-msg" });
      const save = el("button", { class: "btn btn-primary btn-sm" }, "Save group");
      const tags = el("div", { class: "xt-g-tags" });
      const upd = () => {
        const n = g.members.filter(m => g.pick.get(m.id)).length;
        info.textContent = `${n} of ${g.members.length} tags${DOT}${g.scenes.toLocaleString()} scenes`;
        save.disabled = !n && !g.members.some(m => m.alias === name.value.trim());
      };
      for (const m of g.members) {
        const cb = el("input", { type: "checkbox", checked: g.pick.get(m.id), onchange: () => { g.pick.set(m.id, cb.checked); upd(); } });
        tags.append(el("label", { class: "xt-g-tag" + (m.alias && m.alias !== g.name ? " xt-g-other" : ""),
                                  title: m.alias ? `Now in the group "${m.alias}"` : (m.featured ? "Already a category on its own" : "") },
          cb, " ", m.name, el("span", { class: "xt-g-count" }, m.scenes.toLocaleString()),
          m.alias ? el("span", { class: "xt-m-group" }, m.alias === g.name ? "\u2713 in this group" : "in " + m.alias) : null));
      }
      name.addEventListener("input", () => { g.name = name.value; upd(); });
      save.addEventListener("click", async () => {
        const label = name.value.trim();
        if (!label) { msg.textContent = "Give the group a name"; return; }
        save.disabled = true; msg.textContent = "Saving\u2026";
        let done = 0, fail = 0;
        for (const m of g.members) {
          const want = g.pick.get(m.id), inThis = m.alias === label;
          if (want && inThis && m.featured) continue;                  // nothing to change
          if (!want && !inThis) continue;
          try {
            const r = await saveItem("tag", m, field, want, want ? label : "");
            m.custom_fields = (r && r.custom_fields) || m.custom_fields;
            m.alias = want ? label : ""; m.featured = want; done++;
          } catch (e) { fail++; }
        }
        g.label = label; g.done = g.members.every(m => !g.pick.get(m.id) || (m.alias === label && m.featured));
        msg.textContent = fail ? `${done} saved, ${fail} failed` : `Saved (${done} tag${done === 1 ? "" : "s"} changed)`;
        upd(); cats.dirty = true;
      });
      upd();
      return el("div", { class: "xt-g-card" + (g.done ? " xt-g-done" : "") },
        el("div", { class: "xt-g-head" }, name,
          el("span", { class: "xt-g-src xt-g-src-" + g.source }, g.source === "words" ? "shared word" : "StashDB"),
          info, msg, save),
        tags);
    }
    const cats = { dirty: false };
    function draw() {
      const v = visible();
      list.replaceChildren(...v.slice(0, limit).map(card));
      if (v.length > limit) list.append(el("button", { class: "btn btn-secondary xt-g-more", onclick: () => { limit += 40; draw(); } },
                                           `Show more (${v.length - limit} left)`));
      if (!v.length) list.append(el("p", { class: "xt-m-help" }, groups.length ? "No group matches." : ""));
    }
    let ft = 0;
    search.addEventListener("input", () => { clearTimeout(ft); ft = setTimeout(() => { limit = 40; draw(); }, 200); });
    source.addEventListener("change", () => { limit = 40; draw(); });
    hideDone.addEventListener("change", () => { limit = 40; draw(); });
    minBox.addEventListener("change", () => load(false));
    load(false);
  }

  function pageButtons() {
    for (const kind of Object.keys(KINDS)) {
      const K = KINDS[kind], cls = "xt-pick-btn-" + kind;
      const on = K.page.test(window.location.pathname), btn = document.querySelector("." + cls);
      if (!on) { if (btn) btn.remove(); continue; }
      if (btn && btn.isConnected) continue;
      const b = el("button", { class: `btn btn-secondary xt-pick-btn ${cls}`, title: `Choose which ${K.title.toLowerCase()} show in the XXX Tube sidebar`,
                               onclick: () => openPicker(kind) }, el("span", { class: "xt-logo-img xt-btn-logo" }), " " + K.button.replace(/^XXX Tube /, ""));
      const bar = document.querySelector(".filtered-list-toolbar") || document.querySelector(".list-filter-toolbar") || document.querySelector(".filter-container");
      if (bar) { b.classList.add("ml-2"); bar.append(b); } else { b.classList.add("xt-floating"); document.body.append(b); }
    }
    // v2.14.0: "Suggest groups" next to the categories picker on the Tags page
    const onTags = KINDS.tag.page.test(window.location.pathname), gb = document.querySelector(".xt-pick-btn-groups");
    if (!onTags) { if (gb) gb.remove(); }
    else if (!(gb && gb.isConnected)) {
      const b = el("button", { class: "btn btn-secondary xt-pick-btn xt-pick-btn-groups", title: "Group similar tags into tube categories",
                               onclick: () => openGroupSuggest() }, el("span", { class: "xt-logo-img xt-btn-logo" }), " Suggest groups");
      const pick = document.querySelector(".xt-pick-btn-tag");
      if (pick && pick.parentNode) { b.classList.add("ml-2"); pick.after(b); } else { b.classList.add("xt-floating"); document.body.append(b); }
    }
  }
  let pq = false;
  new MutationObserver(() => { if (pq) return; pq = true; requestAnimationFrame(() => { pq = false; pageButtons(); }); })
    .observe(document.documentElement, { childList: true, subtree: true });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", pageButtons); else pageButtons();
  window.addEventListener("popstate", pageButtons);
  if (api.Event && api.Event.addEventListener) api.Event.addEventListener("stash:location", () => setTimeout(pageButtons, 50));

  api.register.route(ROUTE, XxxTube);
  api.register.route(OLD_ROUTE, function OldRoute() {          // old links/bookmarks inside the app -> new address
    useEffect(() => { window.history.replaceState(window.history.state, "", ROUTE + window.location.search); }, []);
    return h(XxxTube);
  });

  // ------------------------------------------------------------------ v2.13.0: performer details
  // "Fake Tits:" is shown as "Breasts:" (detail list and edit form). Career Length gets a status badge:
  // no end year ("2024 -", "2024 - present", "2024") = green glowing "Active"; a start and an end year
  // ("2010 - 2018") = orange "Not Active".
  function careerStatus(text) {
    const t = String(text || "").trim();
    if (!/\d{4}/.test(t)) return null;
    if (/\b(19|20)\d{2}\b\s*[-\u2013\u2014to]+\s*(19|20)\d{2}\b/i.test(t)) return "inactive";
    return "active";                                                 // no end date -> assume still active
  }
  function performerDetails() {
    if (!/^\/performers\/\d+/.test(window.location.pathname)) return;
    document.querySelectorAll(".detail-item-title.fake-tits").forEach(el => {
      if (el.textContent.trim() === "Fake Tits:") el.textContent = "Breasts:";
    });
    document.querySelectorAll("label[for='fake_tits'], label[for='fakeTits']").forEach(el => {
      if (/^Fake Tits$/i.test(el.textContent.trim())) el.textContent = "Breasts";
    });
    document.querySelectorAll(".detail-item-value.career-length").forEach(el => {
      const raw = Array.from(el.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent).join("");
      const st = careerStatus(raw);
      let badge = el.querySelector(".xt-career-badge");
      if (!st) { if (badge) badge.remove(); return; }
      if (!badge) { badge = document.createElement("span"); el.appendChild(badge); }
      const cls = "xt-career-badge xt-career-" + st, label = st === "active" ? "Active" : "Not Active";
      if (badge.className !== cls) badge.className = cls;
      if (badge.textContent !== label) badge.textContent = label;
    });
    // v2.14.2: long "Details" text shows 10 lines + "Show more" / "Show less"
    document.querySelectorAll("#performer-page .detail-item-value.details").forEach(el => {
      const item = el.parentElement;
      let link = item.querySelector(":scope > .xt-more");
      const key = String(el.textContent.length);
      if (el.dataset.xtLen !== key) {                       // new or changed text: measure again
        el.dataset.xtLen = key;
        el.classList.remove("xt-clamp");
        const lh = parseFloat(getComputedStyle(el).lineHeight) || 21;
        const long = el.scrollHeight > lh * 10.5;
        el.dataset.xtLong = long ? "1" : "";
        if (long && el.dataset.xtOpen !== "1") el.classList.add("xt-clamp");
      }
      if (el.dataset.xtLong !== "1") { if (link) link.remove(); return; }
      if (!link) {
        link = document.createElement("a");
        link.href = "#"; link.className = "xt-more";
        link.addEventListener("click", e => {
          e.preventDefault();
          const open = el.dataset.xtOpen !== "1";
          el.dataset.xtOpen = open ? "1" : "";
          el.classList.toggle("xt-clamp", !open);
          link.textContent = open ? "Show less" : "Show more";
        });
        item.appendChild(link);
      }
      const want = el.dataset.xtOpen === "1" ? "Show less" : "Show more";
      if (link.textContent !== want) link.textContent = want;
    });
  }
  let detailsQueued = false;
  new MutationObserver(() => {
    if (detailsQueued) return;
    detailsQueued = true;
    requestAnimationFrame(() => { detailsQueued = false; performerDetails(); });
  }).observe(document.body, { childList: true, subtree: true, characterData: true });
  performerDetails();

  // ------------------------------------------------------------------ navbar button
  let hideNav = false;
  // v2.11.0: the tube's look for all of Stash (on at once to avoid a flash; off when "Keep Stash's own look" is on)
  document.documentElement.classList.add("xt-theme");
  settings().then(c => {
    hideNav = !!c.hideNavButton;
    document.documentElement.classList.toggle("xt-theme", !truthy(c.noStashTheme));
  });
  api.patch.before("MainNavBar.MenuItems", function (props) {
    if (hideNav) return [props];
    const NavLink = RRD.NavLink || Link;
    const btn = h("div", { key: "xxx-tube", className: "col-4 col-sm-3 col-md-2 col-lg-auto nav-link xt-navitem" },
      h(NavLink, { to: ROUTE, className: "minimal p-4 p-xl-2 d-flex d-xl-inline-block flex-column justify-content-between align-items-center btn btn-primary xt-navbtn" },
        h("span", { className: "xt-logo-img xt-nav-logo", role: "img", "aria-label": "XXX Tube", title: "XXX Tube" })));
    return [Object.assign({}, props, { children: h(React.Fragment, null, props.children, btn) })];
  });
})();
