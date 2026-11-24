"use strict";
(() => {
  const db = JSON.parse(document.querySelector("#sources").textContent);
  const paths = Object.keys(db.paths).sort();
  const $ = (s) => document.getElementById(s);
  const message = $("message");
  let active, queryState, page = 0;
  const perPage = 40;
  function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  function target(side, path, line) {
    return "#" + new URLSearchParams({side, path, line}).toString();
  }
  function link(text, side, path, line) {
    const n = el("a", text);
    n.href = target(side, path, line);
    return n;
  }
  function button(text, cb) {
    const b = el("button", text);
    b.type = "button";
    b.addEventListener("click", cb);
    return b;
  }
  function blob(row, side) {
    const v = row[side];
    return v && !v.unavailable ? db.blobs[v.oid] : null;
  }
  function sideRange(edit, side) {
    return side === "base" ? edit.slice(0, 2) : edit.slice(2, 4);
  }
  function atLine(n, max) {
    return Math.max(1, Math.min(n, max));
  }
  function clearSearch() {
    queryState = null;
    page = 0;
    $("results").replaceChildren();
  }
  function listResults() {
    const box = $("results");
    box.replaceChildren();
    if (!queryState) return;
    const {hits, total, side, q, skipped, partial, scope} = queryState;
    const offset = page * perPage;
    box.append(el("h2", "Search results"), el("p", total + " matching lines for “" + q + "” in " + side +
      (scope ? " · " + scope : "") + (partial ? " · " + partial + (partial === 1 ? " file" : " files") + " searched through the script terminator" : "") + (skipped ? " · " + skipped + " unreadable files" : "") +
      (total > hits.length ? " · showing the first " + hits.length + " lines" : "")));
    const list = el("ul");
    for (const hit of hits.slice(offset, offset + perPage)) {
      const li = el("li");
      li.append(link(hit.path + ":" + hit.line, side, hit.path, hit.line), el("code", "  " + hit.excerpt));
      list.append(li);
    }
    box.append(list);
    const nav = el("div", undefined, "actions");
    if (offset > 0) nav.append(button("Previous matches", () => { page--; listResults(); }));
    if (offset + perPage < hits.length) nav.append(button("More matches", () => { page++; listResults(); }));
    nav.append(button("Close results", clearSearch));
    box.append(nav);
  }
  $("find").addEventListener("submit", e => {
    e.preventDefault();
    const q = $("needle").value;
    if (!q) return;
    const side = $("side").value, hits = [];
    let skipped = 0, partial = 0, total = 0;
    const scope = $("scope").value === "file" ? $("file").value : null;
    for (const path of scope ? [scope] : paths) {
      const row = db.paths[path];
      if (!row[side]) continue;
      const content = blob(row, side);
      if (!content) { skipped++; continue; }
      if (row[side].partial_source) partial++;
      content.lines.forEach((text, index) => {
        const pos = text.indexOf(q);
        if (pos >= 0) {
          total++;
          if (hits.length < 2000) hits.push({path, line:index + 1, excerpt:text.slice(Math.max(0, pos - 48), pos + Math.min(q.length, 80) + 75)});
        }
      });
    }
    page = 0;
    queryState = {side, q, hits, total, skipped, partial, scope};
    listResults();
  });
  function compareBox(view, row, side, path, line) {
    if (!row.edits.length) return;
    const panel = el("div", undefined, "delta");
    const ranges = row.edits.map(e => sideRange(e, side));
    const pos = line - 1;
    let near = ranges.findIndex(([a, b]) => pos < Math.max(a + 1, b));
    if (near < 0) near = ranges.length - 1;
    const edit = row.edits[near];
    panel.append(el("h3", (row.coarse ? "Changed region " : "Source change ") + (near + 1) + " of " + row.edits.length));
    if (row.coarse) panel.append(el("p", "Large edit. The outlined region may include unchanged lines."));
    const columns = el("div", undefined, "pair");
    for (const other of ["base", "head"]) {
      const block = el("div"), [a, b] = sideRange(edit, other), content = blob(row, other);
      block.append(el("strong", other === "base" ? "Base" : "Head"));
      if (a < b && content) {
        block.append(link("Lines " + (a + 1) + "–" + b, other, path, a + 1));
        block.append(el("pre", content.lines.slice(a, Math.min(a + 6, b)).join("\n")));
        if (b - a > 6) block.append(el("small", (b - a - 6) + " more lines in file"));
      } else block.append(el("p", "No lines on this side."));
      columns.append(block);
    }
    panel.append(columns);
    const actions = el("div", undefined, "actions");
    for (const [i, label] of [[near - 1, "Previous change"], [near + 1, "Next change"]]) {
      if (i < 0 || i >= ranges.length) continue;
      const sideToShow = ranges[i][1] > ranges[i][0] ? side : (side === "base" ? "head" : "base");
      actions.append(link(label, sideToShow, path, sideRange(row.edits[i], sideToShow)[0] + 1));
    }
    panel.append(actions);
    view.append(panel);
  }
  function redraw() {
    const p = new URLSearchParams(location.hash.slice(1)), view = $("view");
    view.replaceChildren();
    message.textContent = "";
    if (!paths.length) { message.textContent = "Neither revision has a tracked q file."; return; }
    const fallback = paths.find(n => db.paths[n].head && db.paths[n].change !== "unchanged") ?? paths[0];
    const path = p.get("path") ?? fallback;
    const row = Object.hasOwn(db.paths, path) ? db.paths[path] : null;
    const side = p.get("side") || (row?.head ? "head" : "base");
    if (!row || !["base","head"].includes(side)) { message.textContent = "This source location is outside this bundle."; active = null; return; }
    if (queryState && queryState.side !== side) clearSearch();
    $("side").value = side;
    $("file").value = path;
    const content = blob(row, side), lineCount = content?.lines.length || 0;
    const requested = p.get("line") ?? "1";
    const n = Number(requested);
    const line = atLine(Number.isSafeInteger(n) ? n : 1, lineCount);
    active = {side, path, line};
    $("line").max = String(lineCount || 1); $("line").value = String(line);
    $("line").disabled = !lineCount;
    view.append(el("h2", path), el("p", row.change + " · " + side + " " + db[side].slice(0, 12), "meta"));
    if (!row[side]) { view.append(el("p", "File absent from this revision.")); return; }
    if (!content) { view.append(el("p", row[side].unavailable)); return; }
    const prefix = row[side].partial_source;
    if (prefix) view.append(el("p", "Partial source · bytes [0, " + prefix.parsed_bytes + ") of " + prefix.raw_bytes +
      " · script terminator at line " + prefix.terminator_line + " · " + prefix.omitted_bytes + " footer bytes omitted."));
    if (row.diff_note) view.append(el("p", row.diff_note));
    if (row[side].analysis_withheld) view.append(el("p", "Function analysis was withheld for this file. The available text is shown below."));
    if (n !== line || !/^\d+$/.test(requested)) message.textContent = (prefix ? "Requested line is outside the available source." : "Requested line is outside this file.") + " Showing line " + line + ".";
    if (row.base && row.head && !row.base.partial_source && !row.head.partial_source && blob(row,"base") && blob(row,"head") &&
        blob(row,"base").final_lf !== blob(row,"head").final_lf) view.append(el("p", "The final newline changed."));
    compareBox(view, row, side, path, line);
    if (!lineCount) { view.append(el("p", "This file is empty.")); return; }
    const low = Math.max(1, line - 18), high = Math.min(lineCount, line + 42);
    view.append(el("h3", prefix ? "Executable script prefix" : "File source"), el("p", "Lines " + low + "–" + high + " of " + lineCount + (prefix ? " available lines" : "")));
    const listing = el("div", undefined, "listing");
    for (let i = low; i <= high; i++) {
      const r = el("div", undefined, i === line ? "source-line current" : "source-line");
      const num = link(i, side, path, i);
      num.setAttribute("aria-label", "Line " + i);
      if (i === line) num.setAttribute("aria-current", "location");
      const code = el("code", content.lines[i-1]);
      if (i === line && n === line && p.has("column")) {
        if (!highlightSourceColumn(code, 1, Number(p.get("column"))))
          message.textContent = "The requested byte column does not start a character on this line.";
      }
      r.append(num, code);
      listing.append(r);
    }
    view.append(listing);
    const step = el("div", undefined, "actions");
    if (low > 1) step.append(link("Earlier lines", side, path, Math.max(1, low - 42)));
    if (high < lineCount) step.append(link("Later lines", side, path, Math.min(lineCount, high + 19)));
    view.append(step);
  }
  for (const path of paths) {
    const o = el("option", path);
    o.value = path; $("file").append(o);
  }
  $("side").addEventListener("change", () => {
    const side = $("side").value, path = $("file").value;
    // Line numbers shift across revisions. Open the first changed range on the selected side.
    const row = db.paths[path], first = row.edits[0];
    location.hash = target(side, path, first ? atLine(sideRange(first, side)[0] + 1, blob(row, side)?.lines.length || 1) : active?.line || 1);
  });
  $("file").addEventListener("change", () => { location.hash = target($("side").value, $("file").value, 1); });
  $("jump").addEventListener("submit", e => {
    e.preventDefault();
    location.hash = target($("side").value, $("file").value, Number($("line").value));
  });
  window.addEventListener("hashchange", redraw);
  redraw();
})();
