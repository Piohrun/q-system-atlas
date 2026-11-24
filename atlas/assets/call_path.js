"use strict";
// Candidate resolution is done once by the Atlas analyzer. Both readers traverse those encoded rows.
function atlasCallPath(db, start, end, scopeId, depth = 6, visitLimit = 2000) {
  const graph = db.call_path_index, scope = graph.scopes[scopeId];
  const result = {status: "", hops: [], gaps: [], gapCount: 0, limits: [], visited: 0, examined: 0, ties: null};
  const limit = (why) => { if (!result.limits.includes(why)) result.limits.push(why); };
  if (graph.limited) limit("source index row limit");
  if (!scope || !scope.nodes.includes(start) || !scope.nodes.includes(end)) {
    result.status = graph.limited ? "incomplete index" : "no shared declared process or unassigned source file";
    return result;
  }
  if (scope.blocked?.[start] || scope.blocked?.[end]) {
    result.status = "endpoint binding uncertain";
    limit(scope.blocked[start] || scope.blocked[end]);
    return result;
  }
  const queue = [start], distances = new Map([[start, 0]]), ways = new Map([[start, 1]]), previous = new Map();
  let stop = false;
  for (let i = 0; i < queue.length && !stop; i++) {
    const owner = queue[i], d = distances.get(owner), targets = new Set();
    if (distances.has(end) && d >= distances.get(end)) break;
    for (const [factId, groupId] of scope.rows[owner] || []) {
      if (result.examined >= 20000) { limit("examined site limit"); stop = true; break; }
      result.examined++;
      const fact = db.functions[owner].facts[factId], [reason, ids, other] = graph.groups[groupId];
      const target = ids[0];
      const supported = ["one indexed source candidate", "declared source target"].includes(reason);
      if (!supported || scope.blocked?.[target]) {
        result.gapCount++;
        if (result.gaps.length < 12) result.gaps.push({owner, fact, reason: supported ? scope.blocked[target] : reason, ids, other});
        continue;
      }
      if (targets.has(target)) continue;
      targets.add(target);
      if (d >= depth) { if (!distances.has(target)) limit("depth limit"); continue; }
      if (!distances.has(target)) {
        if (distances.size >= visitLimit) { limit("visit limit"); continue; }
        distances.set(target, d + 1);
        previous.set(target, {owner, target, fact, reason});
        ways.set(target, 0);
        queue.push(target);
      }
      if (distances.get(target) === d + 1) ways.set(target, Math.min(2, ways.get(target) + ways.get(owner)));
    }
  }
  result.visited = distances.size;
  if (distances.has(end)) {
    for (let id = end; id !== start; id = previous.get(id).owner) result.hops.unshift(previous.get(id));
    result.status = start === end ? "same definition" : "source path found";
    result.ties = ways.get(end) > 1 ? true : result.limits.length ? null : false;
  } else result.status = result.limits.length ? "search limit reached" : "no supported source path";
  return result;
}

function atlasCallPathScreen(screen, db, parts, {el, a, fileLink, hasSourceBrowser}) {
  const graph = db.call_path_index;
  screen.append(el("h1", "Call paths"), el("p", "Follow named q applications from a caller to a callee in this revision.", "sub"));
  if (parts[4] && parts[4] !== db.revision) {
    screen.append(el("p", "This saved path belongs to a different Git revision.", "hint"),
      a("Choose functions in this revision", "call-paths"));
    return;
  }
  if (!graph || !graph.scopes.length) { screen.append(el("p", "No indexed functions in this revision.")); return; }
  const inputGroup = el("form", undefined, "panel");
  let panel = null;
  const options = new Map();
  for (const f of db.functions) options.set(f.name + " · " + f.path, f.id);
  const chooser = (label, id, reference) => {
    const lbl = el("label", label), field = el("input");
    field.id = id; field.type = "search"; field.setAttribute("list", "call-definitions");
    field.placeholder = "Function name and source file"; lbl.htmlFor = id;
    if (reference && /^\d+$/.test(reference) && db.functions[Number(reference)]) {
      const f = db.functions[Number(reference)]; field.value = f.name + " · " + f.path;
    }
    inputGroup.append(lbl, field);
    return field;
  };
  const from = chooser("From caller", "call-from", parts[1]);
  const to = chooser("To callee", "call-to", parts[2]);
  const hints = el("datalist"); hints.id = "call-definitions";
  // Keep keyboard completion responsive on large systems; exact full values always work.
  function suggestions(field) {
    const needle = field.value.trim().toLowerCase(), items = [];
    for (const text of options.keys()) {
      if (!needle || text.toLowerCase().includes(needle)) items.push(Object.assign(el("option"), {value: text}));
      if (items.length >= 45) break;
    }
    hints.replaceChildren(...items);
  }
  for (const field of [from,to]) {
    field.addEventListener("input", () => { suggestions(field); updateScopes(); clearResult(); });
    field.addEventListener("focus", () => suggestions(field));
  }
  inputGroup.append(hints);
  const label = el("label", "Process or source file"); label.htmlFor = "call-scope";
  const scopeSelect = el("select"); scopeSelect.id = "call-scope"; inputGroup.append(label, scopeSelect);
  const button = el("button", "Find path"); button.type = "submit"; inputGroup.append(button);
  const message = el("p", undefined, "hint"); message.setAttribute("role", "status"); inputGroup.append(message);
  inputGroup.classList.add("call-path-form"); screen.append(inputGroup);
  function clearResult() {
    panel?.remove();
    message.textContent = "";
  }
  scopeSelect.addEventListener("change", clearResult);
  function id(field) {
    if (options.has(field.value)) return options.get(field.value);
    const names = db.functions.filter(f => f.name === field.value);
    return names.length === 1 ? names[0].id : undefined;
  }
  function updateScopes() {
    const left = id(from), right = id(to), current = scopeSelect.value;
    scopeSelect.replaceChildren();
    if (left === undefined && right === undefined) return;
    graph.scopes.forEach((scope, index) => {
      if (left !== undefined && !scope.nodes.includes(left)) return;
      if (right !== undefined && !scope.nodes.includes(right)) return;
      const opt = el("option",scope.kind + " · " + scope.name); opt.value=String(index); scopeSelect.append(opt);
    });
    if (scopeSelect.options.length > 1) {
      const prompt = el("option","Choose a process or source file"); prompt.value="";
      scopeSelect.prepend(prompt); scopeSelect.value="";
    }
    if (current && [...scopeSelect.options].some(o => o.value === current)) scopeSelect.value = current;
  }
  updateScopes();
  if (parts[3] && [...scopeSelect.options].some(o => o.value === parts[3])) scopeSelect.value=parts[3];
  inputGroup.addEventListener("submit", (event) => {
    event.preventDefault();
    const s = id(from), t = id(to);
    if (s === undefined || t === undefined) {
      clearResult();
      message.textContent="Select one indexed function and source file for each endpoint.";
      (s === undefined ? from : to).focus();
      return;
    }
    if (!scopeSelect.value) {
      clearResult();
      message.textContent=scopeSelect.options.length ? "Choose one shared process or source file." : "These functions share no declared process or unassigned source file.";
      scopeSelect.focus();
      return;
    }
    const destination = "#call-paths/" + s + "/" + t + "/" + scopeSelect.value + "/" + db.revision;
    const focusResult = () => screen.querySelector("#call-path-result h2")?.focus();
    if (location.hash === destination && panel) {
      message.textContent = "";
      screen.append(panel);
      focusResult();
    } else {
      window.addEventListener("hashchange", focusResult, {once: true});
      location.hash = destination;
    }
  });
  if (!/^\d+$/.test(parts[1] || "") || !/^\d+$/.test(parts[2] || "") || !/^\d+$/.test(parts[3] || "")) return;
  const result = atlasCallPath(db,Number(parts[1]),Number(parts[2]),Number(parts[3]));
  panel = el("section", undefined, "panel"); panel.id = "call-path-result"; screen.append(panel);
  const heading = el("h2", result.status);
  heading.tabIndex = -1;
  panel.append(heading, el("p", result.hops.length + " hops · " + result.visited + " definitions visited · " + result.examined + " application sites examined", "meta"));
  const cite = (fn, fact) => {
    const link = hasSourceBrowser ? fileLink(fn.path,fact.line,fact.column) : a("", "function/"+fn.id+"/"+fact.line+"/"+fact.column);
    link.textContent=fn.path+":"+fact.line+":"+fact.column; return link;
  };
  const steps = el("ol");
  for (const hop of result.hops) {
    const item = el("li"), source = db.functions[hop.owner], dest = db.functions[hop.target];
    item.append(a(source.name,"function/"+hop.owner), " → ", a(dest.name,"function/"+hop.target), " · ",cite(source,hop.fact),
      el("p", hop.reason + ((hop.fact.guards || []).length ? " · " + hop.fact.guards.map(g=>g.form+" "+g.branch+" ("+g.expression+")").join(" · ") : ""), "hint"));
    steps.append(item);
  }
  panel.append(steps);
  if (result.ties) panel.append(el("p", "Several shortest function routes exist. One is shown.", "hint"));
  if (result.limits.length) panel.append(el("p", "Search limits: " + result.limits.join(", "), "hint"));
  if (result.gapCount) {
    const detail=el("details"); detail.append(el("summary", result.gapCount+" unresolved or excluded sites in the examined frontier"));
    for (const gap of result.gaps) {
      const row=el("p", gap.fact.target+" · "+(gap.fact.label ? gap.fact.label+" · " : "")+gap.reason+" · ");row.append(cite(db.functions[gap.owner],gap.fact));
      for (const target of gap.ids.slice(0,8)) row.append(" · ",a(db.functions[target].path,"function/"+target));
      for (const item of gap.other) row.append(" · "+item[0]+" ("+item[1]+")");
      detail.append(row);
    }
    panel.append(detail);
  }
  panel.append(el("p","Source applications may index values or use runtime bindings. Unknown applications, IPC and withheld files leave other routes possible.","hint"));
}
