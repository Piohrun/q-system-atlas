// The URL contains the current review slice, so local source pages and Back return to it.
function atlasChangeNavigator(screen, model, syncHash) {
  const labels = {
    syntax: "q syntax", layout: "Layout or comments", context: "Binding or declared context",
    definition: "Definition", "top-level": "Top-level q", file: "File content"
  };
  const pageSize = 40;
  const settings = new URLSearchParams(location.hash.split("?")[1] || "");
  const node = (tag, value) => {
    const n = document.createElement(tag);
    if (value !== undefined) n.textContent = value;
    return n;
  };
  function link(text, href) {
    const a = node("a", text);
    a.href = href;
    return a;
  }
  function address(params) {
    const query = params.toString();
    return "#changes" + (query ? "?" + query : "");
  }
  function update(key, value, replace) {
    if (value) settings.set(key, value);
    else settings.delete(key);
    if (key !== "page") {
      settings.delete("page");
      settings.delete("item");
    }
    const hash = address(settings);
    if (hash !== location.hash) {
      if (replace) history.replaceState(history.state, "", hash);
      else history.pushState(null, "", hash);
      syncHash();
    }
    results();
  }
  const heading = node("h1", "Browse changes");
  const context = node("p", model.function_records + " function records · " + model.changed_q_files +
    " changed q files · " + model.base.slice(0,12) + " → " + model.head.slice(0,12));
  context.className = "sub";
  const controls = node("form");
  controls.className = "change-filters";
  controls.setAttribute("aria-label", "Filter q source changes");
  controls.addEventListener("submit", e => e.preventDefault());
  const search = node("input");
  search.type = "search";
  search.value = settings.get("q") || "";
  search.id = "change-query";
  search.placeholder = "Path or q symbol";
  const searchLabel = node("label", "Find a change");
  searchLabel.htmlFor = search.id;
  searchLabel.append(search);
  controls.append(searchLabel);
  search.addEventListener("input", () => update("q", search.value, true));
  const facets = {process:new Set(), capability:new Set(), status:new Set(), kind:new Set()};
  for (const entry of model.rows) {
    facets.status.add(entry.status);
    facets.kind.add(entry.kind);
    for (const side of [entry.base, entry.head]) {
      for (const p of side?.processes || []) facets.process.add(p);
      for (const c of side?.capabilities || []) facets.capability.add(c);
    }
  }
  function select(key, caption, options, names={}) {
    const label = node("label", caption), control = node("select");
    control.id = "change-" + key;
    label.htmlFor = control.id;
    control.append(new Option(key === "side" ? "Either revision" : "All", ""));
    options.forEach(v => control.append(new Option(names[v] || v, v)));
    const value = settings.get(key) || "";
    if (value && !options.includes(value)) control.append(new Option(value, value));
    control.value = value;
    control.addEventListener("change", () => update(key, control.value, false));
    label.append(control);
    controls.append(label);
  }
  select("kind", "Change kind", [...facets.kind].sort(), labels);
  select("status", "Status", [...facets.status].sort());
  select("process", "Process", [...facets.process].sort());
  select("capability", "Capability", [...facets.capability].sort());
  select("side", "Match scope on", ["base","head"], {base:"Base",head:"Head"});
  const summary = node("p");
  summary.id = "change-count";
  summary.setAttribute("role","status");
  const reset = link("Clear filters", "#changes");
  const pages = node("nav");
  pages.setAttribute("aria-label","Change result pages");
  const list = node("ol");
  list.id = "change-results";
  const full = link("Open full change review","review.html#changes");
  screen.append(heading, context, controls, summary, reset, pages, list, full);

  function matches(entry, words) {
    if (settings.has("item") && settings.get("item") !== entry.id) return false;
    for (const key of ["kind","status"]) if (settings.get(key) && settings.get(key) !== entry[key]) return false;
    const hay = (entry.path + " " + (entry.symbol || "")).toLowerCase();
    if (!words.every(word => hay.includes(word))) return false;
    const sides = settings.get("side") ? [settings.get("side")] : ["base","head"];
    return sides.some(side => {
      const scope = entry[side];
      return scope && (!settings.get("process") || scope.processes.includes(settings.get("process"))) &&
        (!settings.get("capability") || scope.capabilities.includes(settings.get("capability")));
    });
  }
  function item(entry) {
    const row = node("li"), title = node("strong",entry.symbol || entry.path);
    row.dataset.change = entry.id;
    const description = node("span", [labels[entry.kind],entry.status,entry.symbol ? entry.path : ""].filter(Boolean).join(" · "));
    const navigation = node("div");
    for (const side of ["base","head"]) {
      const source = entry[side];
      if (!source?.line) continue;
      const loc = new URLSearchParams({side,path:entry.path,line:source.line});
      if (source.column) loc.set("column",source.column);
      const where = source.line + (source.column ? ":" + source.column : "");
      const a = link((side === "base" ? "Base" : "Head") + " source · " + where, "source.html#" + loc);
      a.dataset.side = side;
      a.title = source.anchor + " · " + source.blob;
      navigation.append(a);
    }
    if (entry.possible_move?.line) {
      const m = entry.possible_move, loc = new URLSearchParams({side:m.side,path:m.path,line:m.line});
      if (m.column) loc.set("column",m.column);
      navigation.append(link("Possible move · matching " + m.side + " definition in " + m.path, "source.html#" + loc));
    }
    if (entry.review) navigation.append(link("Full review","review.html#" + entry.review));
    const showScope = Boolean(settings.get("process") || settings.get("capability")) ||
      (entry.base && entry.head && JSON.stringify([entry.base.processes,entry.base.capabilities]) !== JSON.stringify([entry.head.processes,entry.head.capabilities]));
    row.append(title, description, node("p",entry.description));
    if (entry.statements?.base.omitted || entry.statements?.head.omitted) {
      const counts = ["base","head"].map(s => s + " " + entry.statements[s].omitted + " of " + entry.statements[s].total);
      row.append(node("small", "Statement excerpts omitted in the full review · " + counts.join(" · ")));
    }
    if (showScope) {
      for (const side of ["base","head"]) if (entry[side]) {
        const evidence = [...entry[side].processes,...entry[side].capabilities];
        row.append(node("small",(side === "base" ? "Base" : "Head") + " · " + (evidence.join(" · ") || "unassigned")));
      }
    }
    if (entry.base?.excerpt !== entry.head?.excerpt) {
      const excerpts = node("details");
      excerpts.append(node("summary", "Compare source excerpts"));
      for (const side of ["base","head"]) {
        const source = entry[side];
        if (source?.excerpt === undefined) continue;
        const text = (source.excerpt_start_column > 1 ? "… " : "") + source.excerpt + (source.excerpt_continues ? " …" : "");
        excerpts.append(node("small", (side === "base" ? "Base" : "Head") + " · line " + source.line +
          " · starts at byte " + source.excerpt_start_column), node("pre",text));
      }
      row.append(excerpts);
    }
    row.append(navigation);
    return row;
  }
  function results() {
    const words = (settings.get("q") || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
    const found = model.rows.filter(r => matches(r,words));
    const pageCount = Math.max(1,Math.ceil(found.length/pageSize));
    const requested = Number(settings.get("page"));
    const page = Number.isSafeInteger(requested) && requested > 0 ? Math.min(requested,pageCount) : 1;
    const start = (page-1)*pageSize;
    list.start = start+1;
    list.replaceChildren(...found.slice(start,start+pageSize).map(item));
    summary.textContent = found.length ? found.length + " matching changes · showing " + (start+1) + "–" +
      Math.min(start+pageSize,found.length) : "No changes match these filters.";
    reset.hidden = !settings.toString();
    pages.replaceChildren();
    if (pageCount === 1) return;
    function paged(n) {
      const copy = new URLSearchParams(settings);
      if (n===1) copy.delete("page"); else copy.set("page",String(n));
      return address(copy);
    }
    if (page>1) pages.append(link("Previous page",paged(page-1)));
    pages.append(node("span","Page " + page + " of " + pageCount));
    if (page<pageCount) pages.append(link("Next page",paged(page+1)));
  }
  results();
}
