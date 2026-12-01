"use strict";
(() => {
  const db = JSON.parse(document.querySelector("#project").textContent);
  const screen = document.querySelector("#content");
  const query = document.querySelector("#query");
  const tests = new Map((db.evidence?.tests || []).map((t) => [t.id, t]));
  const tableIndex = new Map(db.tables.map((t, i) => [t.name, i]));
  const scriptIndex = new Map(db.scripts.map((file, i) => [file.path, i]));
  const guarded = db.guarded_bindings || [];
  const capIndex = new Map(db.catalog.map((c, i) => [c.name, i]));
  const hasSourceBrowser = (db.related || []).some(r => r.href === "source.html");
  function fileLink(path, line, column) {
    const link = el("a", "Open full file", "context");
    const params = new URLSearchParams({side:"head", path, line});
    if (column) params.set("column", column);
    link.href = "source.html#" + params.toString();
    return link;
  }
  function unresolvedFacts(fn) {
    const startup = (fn.construction_inputs || []).flatMap((arg) => arg.facts);
    return [...fn.facts, ...startup].filter((f) => f.kind.startsWith("unresolved-"));
  }
  const totalUnresolved = db.functions.reduce(
    (s, f) => s + unresolvedFacts(f).length,
    guarded.reduce((count, row) => count + 1 + unresolvedFacts(row).length, 0),
  );
  const validIndex = (list, raw) => (/^\d+$/.test(raw ?? "") && Number(raw) < list.length ? Number(raw) : -1);

  function el(tag, value, cls) {
    const node = document.createElement(tag);
    if (value !== undefined) node.textContent = value;
    if (cls) node.className = cls;
    return node;
  }
  function a(label, route, cls) {
    const node = el("a", label, cls);
    node.href = "#" + route;
    return node;
  }
  function title(parent, heading, subtitle) {
    parent.append(el("h1", heading));
    if (subtitle) parent.append(el("p", subtitle, "sub"));
  }
  function list(parent, items, empty) {
    if (!items.length) {
      if (empty) parent.append(el("p", empty, "hint"));
      return;
    }
    const ul = el("ul", undefined, "list");
    for (const item of items) {
      const li = el("li");
      li.append(item);
      ul.append(li);
    }
    parent.append(ul);
  }
  function disclosure(parent, name, content) {
    const detail = el("details");
    detail.append(el("summary", name), content);
    parent.append(detail);
  }
  function row(parent, label, detail, route) {
    const link = a("", route, "row");
    link.append(el("strong", label), el("small", detail));
    parent.append(link);
  }
  function chips(parent, links) {
    if (!links.length) return;
    const bar = el("div", undefined, "chips");
    for (const [label, route] of links) bar.append(a(label, route, "chip"));
    parent.append(bar);
  }
  function source(parent, fn, targetLine, { follow = true, column, lineRoute = (n) => "function/" + fn.id + "/" + n } = {}) {
    parent.append(
      el("h3", "Source"),
      el("p", fn.path + " · lines " + fn.line + "–" + fn.end_line, "context mono"),
    );
    if (hasSourceBrowser) parent.append(fileLink(fn.path, targetLine || fn.line, column));
    const box = el("div", undefined, "listing");
    box.tabIndex = 0;
    box.setAttribute("aria-label", "q source");
    const lines = fn.source.split("\n");
    for (let i = 0; i < lines.length; i++) {
      const n = fn.line + i;
      const line = el("div", undefined, n === targetLine ? "code-line focused" : "code-line");
      const label = a(n, lineRoute(n), "num");
      label.setAttribute("aria-label", "Line " + n);
      const code = el("code", lines[i]);
      if (n === targetLine) highlightSourceColumn(code, i === 0 ? fn.column : 1, column);
      line.append(label, code);
      box.append(line);
    }
    parent.append(box);
    if (targetLine && follow)
      requestAnimationFrame(() => box.querySelector(".focused")?.scrollIntoView({ block: "nearest" }));
  }
  function testDetailSummary(test) {
    if (test.failure_details?.length) {
      const f = test.failure_details[0];
      const line = (f.summary || "").split("\n")[0];
      const more = test.failure_details.length > 1 ? " (+" + (test.failure_details.length - 1) + " more)" : "";
      return f.assertion + " #" + f.ordinal + (line ? ": " + line : "") + more;
    }
    if (test.error_detail) {
      const e = test.error_detail;
      const frame = (e.frames || []).find((fr) => fr.file || fr.function);
      const loc = frame ? (frame.file ? frame.file + (frame.line ? ":" + frame.line : "") : frame.function) : "";
      return "error " + (e.signal || "unknown") + (loc ? " at " + loc : "");
    }
    if (test.skip_reason) return "skip: " + test.skip_reason;
    return "";
  }
  function testLabel(id) {
    const test = tests.get(id);
    if (!test) return el("span", id);
    const detail = testDetailSummary(test);
    const label = test.status + " · " + test.label + " · " + id + (detail ? " · " + detail : "");
    const file = scriptIndex.get(test.file);
    return file !== undefined && db.scripts[file].test_source
      ? a(label + " · " + test.file, "script/" + file + "/source/1")
      : el("span", label);
  }
  function operations(parent, fn, label = "Column lineage") {
    if (!fn.lineage.length) return;
    const body = el("div");
    for (const op of fn.lineage) {
      const dest = op.destination || {};
      const sources = (op.inputs || []).map((item) => item.name + " (" + item.kind + ")");
      body.append(
        el("h4", op.operation + " · " + (dest.name || "unnamed result")),
        el("p", sources.join(", ") + " → " + (dest.kind || "unresolved"), "context"),
      );
      list(
        body,
        (op.columns || []).map((c) => {
          const local = (c.local_inputs || []).map((name) => op.inputs[0].name + "." + name + " (function-local)");
          const fields = [...c.inputs, ...local].join(", ") || "no resolved input columns";
          const result = c.output || [c.result_kind, c.projection_label].filter(Boolean).join(" · ");
          const text = c.role + (result ? " · " + result : "") + " ← " + fields;
          if (fn.id !== undefined) return a(text, "function/" + fn.id + "/" + c.line);
          const site = el("span", text + " · ");
          site.append(hasSourceBrowser ? fileLink(fn.path, c.line, c.column) : el("span", "line " + c.line));
          return site;
        }),
      );
      const joinedField = (f) => f.field + " ← " + f.origins.map((o) => o.table + "." + o.field + " (" + o.when + ")").join(", ");
      if (op.declared_join_fields) {
        const model = op.declared_join_fields;
        body.append(el("p", model.basis, "hint"));
        list(body, model.declarations.map((s) => {
          const item = el("span", s.table + " · ");
          item.append(hasSourceBrowser ? fileLink(fn.path, s.line, s.column) : el("span", "line " + s.line));
          return item;
        }));
        list(body, model.fields.map((f) => el("span", joinedField(f))));
        if (model.omitted_fields) body.append(el("p", model.omitted_fields + " additional declared fields omitted.", "hint"));
      }
      for (const [index, input] of (op.inputs || []).entries()) {
        if (!input.reshape) continue;
        let operand = input;
        const names = [];
        while (operand.reshape) {
          names.push(operand.reshape.operation + " " + operand.reshape.columns);
          operand = operand.reshape.input;
        }
        body.append(el("p", (index === 0 ? "left" : "right") + " operand · " + names.join(" over ") +
          " over " + operand.name + " (" + operand.kind + ")"));
      }
      if (op.join_basis) body.append(el("p", op.join_basis, "hint"));
      for (const c of op.columns || []) {
        if (c.comparison === "equality") body.append(el("p", c.field + " · equality key on both inputs"));
        if (c.comparison === "as-of") body.append(el("p", c.field + " · as-of key · " + c.result_time));
        for (const f of c.join_field_candidates || []) body.append(el("p", c.role + " · " + joinedField(f)));
        for (const ref of c.qsql_references || []) {
          if (ref.kind === "dotted-selector") {
            body.append(el("p", c.role + " · " + ref.name + " · possible base " + ref.operand + "." + ref.base +
              " · lookup " + ref.suffix.join(".") + " · live input type and linked-table metadata needed. An absent base can resolve outside the table or fail." +
              (ref.same_named_local ? " A local has the same spelling." : "")));
            if (ref.declaration) {
              const decl = ref.declaration, line = decl.field_line || decl.line;
              const label = decl.base_present ? "Declared base field" : "Table literal lacks this base field";
              const text = el("p", label + (decl.declared_type ? " · " + decl.declared_type : "") + " · ");
              text.append(hasSourceBrowser ? fileLink(fn.path, line, decl.field_column || decl.column) : el("span", "line " + line));
              body.append(text);
            }
          } else {
            body.append(el("p", ref.name + (ref.kind === "namespace-application" ? " · namespace application or index" : " · namespace value") +
              (ref.argument_fields?.length ? " · argument fields " + ref.argument_fields.join(", ") : "")));
            if (ref.function_candidate) {
              const target = ref.function_candidate, text = el("p", "Possible source function · ");
              text.append(hasSourceBrowser ? fileLink(fn.path, target.line, target.column) : el("span", "line " + target.line));
              body.append(text);
            }
          }
        }
      }
      if (op.iterator_path) body.append(el("p", "Inside iterator " + op.iterator_path.join(" → "), "hint"));
      for (const note of op.unknown || []) body.append(el("p", note, "hint"));
    }
    disclosure(parent, label + " · " + fn.lineage.length + " operations", body);
  }
  function relation(parent, heading, sites, incoming) {
    const group = el("div");
    group.append(el("h3", heading));
    const items = sites.map((site) => {
      const member = db.functions[site.id];
      const wrap = el("span");
      wrap.append(
        a(member.name, "function/" + site.id + (incoming ? "/" + site.line : "")),
        el("small", "   " + member.path + (incoming ? ":" + site.line : ""), "context"),
      );
      return wrap;
    });
    list(group, items, "No resolved candidate sites.");
    parent.append(group);
  }
  function functionDetail(parent, fn, targetLine, column) {
    const card = el("article", undefined, "panel");
    card.append(
      el("h2", fn.name, "fn-title mono"),
      a(fn.path + ":" + fn.line, "script/" + scriptIndex.get(fn.path), "context mono"),
    );
    if (db.call_path_index) card.append(a("Find a path from this function", "call-paths/" + fn.id + "///" + db.revision, "action"));
    if (Number.isInteger(fn.review_change)) {
      const review = el("a", "Investigate this change", "action");
      review.href = "review.html#investigate-" + fn.review_change;
      card.append(review);
    }
    if (fn.qprof_cases?.length) {
      const group = el("details");
      group.append(el("summary", "Native qprof statement groups"));
      for (const item of fn.qprof_cases) {
        const link = el("a", item.label, "action");
        link.href = "qprof.html#" + item.id;
        group.append(link);
      }
      card.append(group);
    }
    if (fn.eod_cases?.length) {
      const group = el("details");
      group.append(el("summary", "End-of-day persistence · " + fn.eod_cases.length + " source sites"));
      for (const item of fn.eod_cases) {
        const link = el("a", item.helper + " at line " + item.line + " · " + item.windows + " captured windows", "action");
        link.href = "eod.html#" + item.id;
        group.append(link);
      }
      card.append(group);
    }
    if (fn.lookup_case) {
      const link = el("a", "Foreign-key lookup observations · " + fn.lookup_case.status, "action");
      link.href = "lookups.html#" + fn.lookup_case.id;
      card.append(link);
    }
    if (fn.projection) {
      card.append(el("p", "Projected function · remaining arguments: " + fn.projection.remaining.join(", "), "hint"));
      if (fn.projection.target) {
        const p = fn.projection;
        const target = db.functions.find(f => f.path === fn.path && f.name === p.target && f.line === p.target_line);
        const line = el("p", "Captured at construction: ", "hint");
        const label = p.target + " · " + fn.path + ":" + p.target_line;
        line.append(target ? a(label, "function/" + target.id + "/" + p.target_line) : el("span", label));
        card.append(line);
      }
    }
    if (fn.reassigned_in_file)
      card.append(el("p", "This file also assigns a computed value or data to the same name. Its active binding depends on execution.", "stale"));
    else if (fn.conditionally_reassigned)
      card.append(el("p", "A conditional startup assignment can replace this body. Open the script to see its guards.", "stale"));
    else if (fn.ambiguous)
      card.append(
        el("p", "Multiple source definitions share this name. This view uses the displayed file.", "stale"),
      );
    chips(
      card,
      fn.capabilities.map((n) => [n, "capability/" + capIndex.get(n)]),
    );
    const refs = el("div", undefined, "columns");
    relation(refs, "Possible callers", fn.callers, true);
    relation(refs, "Possible calls from here", fn.calls, false);
    card.append(refs);
    if (fn.return_key_evidence?.length) {
      const body = el("div");
      body.append(el("p", "Return sites and possible lookups from source. The caller's actual value depends on execution.", "hint"));
      list(body, fn.return_key_evidence.map(record => {
        const item = el("span", record.label);
        for (const dest of record.links) {
          const route = "function/" + dest.id + "/" + dest.line + "/" + dest.column;
          item.append(" · ", a(dest.label + " " + dest.line + ":" + dest.column, route));
        }
        return item;
      }));
      disclosure(card, "Returned dictionary keys and possible caller uses", body);
    }
    if (fn.construction_inputs?.length) {
      const inputs = el("div");
      for (const arg of fn.construction_inputs) {
        inputs.append(a(arg.parameter + " ← " + arg.expression, "function/" + fn.id + "/" + arg.line));
        list(inputs, arg.facts.map((fact) => {
          const item = el("span", fact.label + " · " + fact.target + " ");
          for (const id of fact.function_ids) {
            const target = db.functions[id];
            item.append(a(target.path + ":" + target.line, "function/" + id + "/" + target.line), " ");
          }
          return item;
        }));
        operations(inputs, {id: fn.id, lineage: arg.lineage});
      }
      disclosure(card, "Inputs evaluated at projection construction", inputs);
    }
    if (fn.used_at_construction) relation(card, "Used to construct a projection at startup", fn.used_at_construction, true);
    if (fn.tests.length) {
      card.append(el("h3", "Tests with attributed function hits"));
      list(card, fn.tests.map(testLabel));
    }
    if (fn.tables.length) {
      card.append(el("h3", "Tables referenced in source"));
      chips(
        card,
        fn.tables.flatMap(name => {
          const index = tableIndex.get(name), base = "table/" + index;
          const scopes = db.tables[index].scopes;
          if (!scopes) return [[name, base]];
          return scopes.flatMap((s, i) => {
            const matches = s.kind === "process" ? fn.processes.includes(s.name) : fn.path === s.name;
            return matches ? [[name + " · " + s.name, base + "/" + i]] : [];
          });
        }),
      );
    }
    operations(card, fn);
    if (fn.facts.length) {
      const facts = el("div");
      list(
        facts,
        fn.facts.map((f) =>
          a(f.label + " · " + f.target + "  (line " + f.line + ")", "function/" + fn.id + "/" + f.line),
        ),
      );
      disclosure(card, "Source findings · " + fn.facts.length, facts);
    }
    source(card, fn, targetLine, { column });
    parent.append(card);
  }
  function options(parent, label, items, active, makeLabel, makeRoute, extra) {
    const tier = el("section", undefined, "tier");
    const head = el("h3", label);
    head.append(el("span", items.length));
    const box = el("div", undefined, "options");
    items.forEach((item, i) => {
      const link = a(makeLabel(item), makeRoute(item, i), "option" + (active === i ? " active" : ""));
      if (active === i) link.setAttribute("aria-current", "true");
      if (extra && extra(item)) link.append(el("small", extra(item)));
      box.append(link);
    });
    tier.append(head, box);
    parent.append(tier);
  }
  function architecture(parts, inspected) {
    title(
      screen,
      "Architecture",
      db.file_count +
        " q files · " +
        (db.source_coverage?.prefix_indexed ? db.source_coverage.fully_indexed + " fully indexed · " +
          db.source_coverage.prefix_indexed + " indexed through the script terminator · " +
          db.source_coverage.withheld + " withheld · " : "") +
        db.functions.length +
        " named functions · " +
        db.processes.filter((p) => !p.unassigned).length +
        " declared processes",
    );
    if (!inspected && !parts[1]) {
      if ((db.related || []).some(item => item.href === "review.html")) {
        const review = el("a", "Review changes", "architecture-review");
        review.href = "review.html";
        screen.append(review);
      }
      if (db.ipc_topology) atlasProcessMap(screen, db, [], {el, a, fileLink, hasSourceBrowser}, true);
    }
    if (!db.processes.length) {
      screen.append(el("p", "No named functions or declared process groups were found.", "hint"));
      return;
    }
    let pi = Math.max(0, validIndex(db.processes, parts[1]));
    let ni = 0;
    let fi = 0;
    let focus = null;
    if (inspected) {
      const id = validIndex(db.functions, parts[1]);
      if (id < 0) {
        screen.append(el("p", "This source anchor is unavailable.", "stale"));
        return;
      }
      pi = db.processes.findIndex((p) => p.namespaces.some((ns) => ns.functions.includes(id)));
      if (pi < 0) return;
      ni = db.processes[pi].namespaces.findIndex((ns) => ns.functions.includes(id));
      fi = db.processes[pi].namespaces[ni].functions.indexOf(id);
      focus = /^\d+$/.test(parts[2] || "") ? Number(parts[2]) : null;
    } else {
      ni = Math.max(0, validIndex(db.processes[pi].namespaces, parts[2]));
      fi = Math.max(0, validIndex(db.processes[pi].namespaces[ni]?.functions || [], parts[3]));
    }
    const process = db.processes[pi];
    if (process.release_anchor && parts[1] !== undefined && !inspected) {
      const release = el("a", "Release impact for " + process.name);
      release.href = "review.html#" + encodeURIComponent(process.release_anchor);
      screen.append(release);
    }
    const namespace = process.namespaces[ni];
    const ids = namespace?.functions || [];
    const map = el("div", undefined, "map");
    map.setAttribute("aria-label", "Process to namespace to function hierarchy");
    options(
      map,
      "Process",
      db.processes,
      pi,
      (p) => p.name,
      (_, i) => "architecture/" + i,
    );
    options(
      map,
      "Namespace",
      process.namespaces,
      ni,
      (n) => n.name,
      (_, i) => "architecture/" + pi + "/" + i,
    );
    options(
      map,
      "Function",
      ids,
      fi,
      (id) => db.functions[id].name,
      (_, i) => "architecture/" + pi + "/" + ni + "/" + i,
      (id) => (db.functions[id].ambiguous ? db.functions[id].path : ""),
    );
    screen.append(map);
    const context = db.load_contexts && Object.hasOwn(db.load_contexts, process.name) && db.load_contexts[process.name];
    if (context) {
      const detail = el("div");
      detail.append(el("p", "Entrypoint " + context.config.entrypoint + " · working directory " + context.config.cwd));
      list(detail, context.loads.map(s => el("span", s.path + " · starting namespace " + s.namespace)));
      for (const gap of context.gaps) {
        detail.append(el("p", "Stopped at " + gap.path + ":" + gap.line + " · " + gap.reason, "stale"));
      }
      if (context.complete) {
        detail.append(el("h3", "Bindings after the declared startup"));
        list(detail, context.bindings.map(binding => {
          const block = el("div");
          const last = binding.selected;
          block.append(el("strong", binding.name), el("span", " · " + last.kind + " · " + last.path + ":" + last.line));
          if (hasSourceBrowser) block.append(" ", fileLink(last.path, last.line));
          for (const call of binding.applications) {
            if (call.resolution === "qsql-column-or-binding") {
              const candidate = call.candidate_binding;
              const source = candidate ? " at " + candidate.path + ":" + candidate.line : "";
              block.append(el("p", "Line " + call.line + " · qSQL operator may use a table column or " + call.target + source, "context"));
              continue;
            }
            const target = call.declared_target;
            const label = target ? target.path + ":" + target.line : "unknown in this context";
            block.append(el("p", "Line " + call.line + " applies " + call.target + " · " + label, "context"));
          }
          return block;
        }));
      }
      disclosure(screen, "Declared process startup", detail);
    }
    if (process.unassigned)
      screen.append(el("p", "These files have no matching process declaration.", "hint"));
    if (ids.length) functionDetail(screen, db.functions[ids[fi]], focus, inspected ? Number(parts[3]) : null);
    else screen.append(el("p", "No indexed functions matched this declared process.", "hint"));
  }
  function capabilities(index) {
    title(screen, "Capabilities", "Business names and ownership declared by the team.");
    if (index < 0) {
      const box = el("div", undefined, "stack");
      db.catalog.forEach((c, i) =>
        row(
          box,
          c.name,
          [c.owner, c.description, c.functions.length + " functions"].filter(Boolean).join(" · "),
          "capability/" + i,
        ),
      );
      screen.append(box);
      if (!db.catalog.length) screen.append(el("p", "No capabilities declared in .qatlas.json.", "hint"));
      return;
    }
    const cap = db.catalog[index];
    const panel = el("article", undefined, "panel");
    panel.append(el("h2", cap.name), el("p", cap.description));
    if (cap.history_href) {
      const history = el("a", "Follow this capability through Git history", "action");
      history.href = cap.history_href;
      panel.append(history);
    }
    if (cap.owner) panel.append(el("p", "Owner · " + cap.owner, "meta"));
    if (cap.aliases.length) panel.append(el("p", "Also known as " + cap.aliases.join(", "), "meta"));
    panel.append(el("h3", "Linked functions"));
    list(
      panel,
      cap.functions.map((id) => a(db.functions[id].name + " · " + db.functions[id].path, "function/" + id)),
      "No source functions matched the declaration at this commit.",
    );
    panel.append(el("h3", "Declared tests"));
    list(panel, cap.declared_tests.map(testLabel), "No test IDs declared.");
    panel.append(el("h3", "Tests with attributed hits"));
    list(panel, cap.observed_tests.map(testLabel), "No per-test hits attached for the linked functions.");
    if (db.evidence) panel.append(el("p", db.evidence.binding, "hint"));
    screen.append(panel, a("All capabilities", "catalog", "action"));
  }
  function walkthrough(parts) {
    const index = validIndex(db.tours, parts[1]);
    title(screen, "Walkthroughs", index < 0 ? "Authored paths through the source at this revision." : "");
    if (index < 0) {
      const box = el("div", undefined, "stack");
      db.tours.forEach((t, i) =>
        row(
          box,
          t.title,
          t.steps.length + " steps" + (t.description ? " · " + t.description : ""),
          "tour/" + i + "/0",
        ),
      );
      screen.append(box);
      if (!db.tours.length) screen.append(el("p", "No walkthroughs declared in .qatlas.json.", "hint"));
      return;
    }
    const tour = db.tours[index],
      n = Math.max(0, validIndex(tour.steps, parts[2])),
      step = tour.steps[n];
    const panel = el("article", undefined, "panel");
    panel.append(el("h2", tour.title), el("p", tour.description, "hint"));
    const bar = el("div", undefined, "next");
    bar.append(
      n ? a("← Previous", "tour/" + index + "/" + (n - 1), "action") : el("span", "Start"),
      el("span", "Step " + (n + 1) + " of " + tour.steps.length),
      n + 1 < tour.steps.length
        ? a("Next →", "tour/" + index + "/" + (n + 1), "action")
        : a("All walkthroughs", "tours", "action"),
    );
    panel.append(bar, el("h3", step.title || step.symbol), el("p", step.description, "note"));
    if (/^walkthrough(?:-[1-9][0-9]*)?\.tour$/.test(tour.export_file || "")) {
      const download = el("a", "Download this CodeTour", "action");
      download.href = tour.export_file;
      download.download = tour.export_file;
      panel.append(download);
    }
    if (step.site) panel.append(el("p", step.site.kind + " · " + step.site.target, "context"));
    if (step.function === null)
      panel.append(el("p", "Stale source anchor · " + step.symbol + " in " + step.path, "stale"));
    else {
      const fn = db.functions[step.function];
      panel.append(a("Inspect " + fn.name, "function/" + fn.id + (step.line ? "/" + step.line : "") + (step.site && step.column ? "/" + step.column : ""), "action"));
      if (step.line === null) {
        panel.append(el("p", step.anchor_status + " · " + step.path, "stale"));
        list(panel, step.candidates.map((site) =>
          a("Inspect line " + site.line + ", column " + site.column, "function/" + fn.id + "/" + site.line + "/" + site.column)));
      } else {
        source(panel, fn, step.line, { follow: false, column: step.site && step.column });
      }
    }
    screen.append(panel);
  }
  function tables(index, scopeNumber) {
    title(screen, "Tables", "Source-based reads, possible writes and column roles.");
    if (index < 0) {
      const box = el("div", undefined, "stack");
      db.tables.forEach((t, i) => row(box, t.name, t.sites.length + " source sites", "table/" + i));
      screen.append(box);
      if (!db.tables.length)
        screen.append(el("p", "No table references resolved among the supported forms.", "hint"));
      return;
    }
    const table = db.tables[index],
      panel = el("article", undefined, "panel");
    panel.append(el("h2", table.name, "mono"));
    const groups = table.scopes || [];
    const selected = validIndex(groups, scopeNumber);
    if (groups.length > 1 && selected < 0) {
      panel.append(el("p", "This table spelling occurs in several source scopes. Choose one to inspect its writers and readers."));
      groups.forEach((s, i) => row(panel, s.kind + " · " + s.name,
        [s.declared?.service, s.declared?.storage, s.sites.length + " source sites"].filter(Boolean).join(" · "), "table/" + index + "/" + i));
      screen.append(panel, a("All tables", "tables", "action"));
      return;
    }
    const scope = groups[selected >= 0 ? selected : 0];
    const sitesInScope = scope ? scope.sites.map(i => table.sites[i]) : table.sites;
    const changes = scope ? scope.review_changes : table.review_changes;
    if (scope) {
      panel.append(el("p", scope.kind + " · " + scope.name, "meta"));
      if (scope.declared) panel.append(el("p", "Manifest declaration for this table spelling · " +
        Object.entries(scope.declared).map(([k, v]) => k + " " + v).join(" · "), "context"));
      if (groups.length > 1) panel.append(a("All scopes for " + table.name, "table/" + index));
    }
    if (changes?.length) {
      panel.append(el("h3", "Changed writers"));
      list(panel, changes.map(change => {
        const target = el("a", change.name + " · " + change.path);
        target.href = "review.html#investigate-" + change.change;
        return target;
      }));
    }
    for (const [heading, sites] of [
      ["Possible writes", sitesInScope.filter((s) => s.kind.startsWith("write-"))],
      ["Inputs and reads", sitesInScope.filter((s) => !s.kind.startsWith("write-"))],
    ]) {
      panel.append(el("h3", heading));
      list(
        panel,
        sites.map((s) =>
          a(
            s.label +
              " " +
              s.target +
              " · " +
              db.functions[s.function].name +
              " · " +
              db.functions[s.function].path +
              ":" +
              s.line,
            "function/" + s.function + "/" + s.line,
          ),
        ),
        "No recognized sites.",
      );
    }
    screen.append(panel, a("All tables", "tables", "action"));
  }
  function guardedDetail(parts) {
    const i = validIndex(guarded, parts[1]);
    if (i < 0) return scripts([]);
    const record = guarded[i], card = el("article", undefined, "panel");
    title(screen, record.name, "Conditional startup " + record.kind);
    card.append(a(record.path, "script/" + scriptIndex.get(record.path)));
    card.append(el("h2", "Conditions for assignment"));
    for (const g of record.guards) {
      card.append(el("p", g.expression + " · " + record.path + ":" + g.line, "mono"));
      if (hasSourceBrowser) card.append(fileLink(record.path, g.line));
    }
    if (record.facts.length) {
      card.append(el("h3", "Source findings if this body runs"));
      list(card, record.facts.map(f => a(f.label + " · " + f.target,
        "guarded/" + i + "/" + f.line)));
    }
    source(card, record, Number(parts[2]) || record.line, { lineRoute: n => "guarded/" + i + "/" + n });
    screen.append(card);
  }
  function scripts(parts) {
    const index = validIndex(db.scripts, parts[1]);
    title(screen, "Scripts", "Inspect startup expressions, deferred views and script load sites at this revision.");
    if (index < 0) {
      const box = el("div", undefined, "stack");
      db.scripts.forEach((file, i) =>
        row(
          box,
          file.path,
          file.loads.length +
            " load or computed system sites · " +
            file.referenced_by.length +
            " incoming sites",
          "script/" + i,
        ),
      );
      screen.append(box);
      if (!db.scripts.length) screen.append(el("p", "No committed .q files in this revision.", "hint"));
      return;
    }
    const file = db.scripts[index];
    const card = el("article", undefined, "panel");
    if (hasSourceBrowser) card.append(fileLink(file.path, 1));
    card.append(el("h2", file.path, "fn-title mono"));
    if (file.timed_queries?.length)
      operations(card, {path: file.path, lineage: file.timed_queries}, "Queries inside timing commands");
    const prefix = file.partial_source;
    if (prefix) card.append(el("p", "Partial source · " + prefix.parsed_bytes + " of " + prefix.raw_bytes +
      " bytes available through the script terminator on line " + prefix.terminator_line + ". " +
      prefix.omitted_bytes + " footer bytes omitted.", "hint"));
    const guards = guarded.flatMap((r, i) => r.path === file.path
      ? [a(r.name + " · line " + r.line, "guarded/" + i)] : []);
    if (guards.length) {
      card.append(el("h3", "Conditional startup assignments"));
      list(card, guards);
    }
    for (const [label, facts] of [["Startup expressions", file.startup_facts], ["When a view is evaluated", file.deferred_view_sites]]) {
      if (!facts?.length) continue;
      const block = el("details", undefined, "load-site");
      block.append(el("summary", label + " · " + facts.length + " source sites"));
      for (const fact of facts) {
        const entry = el("p");
        if (hasSourceBrowser) entry.append(fileLink(file.path, fact.line, fact.column), document.createTextNode(" · "));
        else entry.append(document.createTextNode("line " + fact.line + ":" + fact.column + " · "));
        entry.append(document.createTextNode((fact.view ? fact.view + " · " : "") + (fact.label || fact.kind) + " · " + fact.target));
        for (const g of fact.guards || []) {
          entry.append(document.createTextNode(" · " + g.form + " " + g.expression + " (" + g.branch + ")"));
        }
        if (fact.kind === "timer-handler-reference") {
          for (const candidate of fact.candidates || []) {
            const label = "Possible body at " + candidate.path + ":" + candidate.line;
            entry.append(document.createTextNode(" · "));
            if (hasSourceBrowser) {
              const target = fileLink(candidate.path, candidate.line);
              target.textContent = label;
              entry.append(target);
            } else entry.append(document.createTextNode(label));
          }
        }
        block.append(entry);
      }
      card.append(block);
    }
    if (!file.indexed)
      card.append(
        el(
          "p",
          "Semantic analysis was withheld for this file. Any load sites shown come from complete commands before the first parser error.",
          "stale",
        ),
      );
    if (file.test_source) {
      const lines = file.test_source.split("\n");
      const focus = parts[2] === "source" && /^\d+$/.test(parts[3] || "") ? Number(parts[3]) : null;
      source(
        card,
        { path: file.path, source: file.test_source, line: 1, end_line: lines.length },
        focus,
        { lineRoute: (n) => "script/" + index + "/source/" + n },
      );
    }
    card.append(el("h3", "Loads and computed system commands"));
    if (!file.loads.length) card.append(el("p", "No recognized load sites.", "hint"));
    for (const site of file.loads) {
      const selected = String(site.line) === parts[2] && String(site.column) === parts[3];
      const block = el("section", undefined, "load-site" + (selected ? " selected" : ""));
      const anchor = "script/" + index + "/" + site.line + "/" + site.column;
      block.append(
        a("Line " + site.line + ", column " + site.column, anchor, "context"),
        el("pre", site.source, "load-source"),
        el("p", site.reason, "hint"),
      );
      if (site.candidates.length > 1)
        block.append(el("p", site.candidates.length + " files match this path.", "hint"));
      if (site.kind === "relative-script" && !site.candidates.length)
        block.append(el("p", "No matching .q path in this revision.", "hint"));
      list(
        block,
        site.candidates.map((p) => a(p, "script/" + scriptIndex.get(p))),
      );
      card.append(block);
      if (selected) requestAnimationFrame(() => block.scrollIntoView({ block: "nearest" }));
    }
    card.append(el("h3", "Potential loaders of this file"));
    list(
      card,
      file.referenced_by.map((ref) =>
        a(
          ref.path +
            ":" +
            ref.line +
            " · " +
            ref.candidate_count +
            (ref.candidate_count === 1 ? " candidate" : " candidates"),
          "script/" + scriptIndex.get(ref.path) + "/" + ref.line + "/" + ref.column,
        ),
      ),
      "No matching literal references.",
    );
    card.append(el("h3", "Functions in this file"));
    list(
      card,
      db.functions
        .filter((fn) => fn.path === file.path)
        .map((fn) => a(fn.name + " · line " + fn.line, "function/" + fn.id)),
      "No named functions indexed.",
    );
    screen.append(card, a("All scripts", "scripts", "action"));
  }
  function runtime() {
    title(screen, "Runtime", "Measurements and message events from the attached capture.");
    if (db.runtime) screen.append(document.querySelector("#runtime-fragment").content.cloneNode(true));
    else
      screen.append(
        el("p", "Generate this explorer with --trace to include a capture for this commit.", "hint"),
      );
  }
  function gaps() {
    title(
      screen,
      "Analysis gaps",
      db.diagnostics.length + " source diagnostics · " + totalUnresolved + " unresolved sites",
    );
    if (db.evidence) {
      screen.append(el("h2", "Attached test evidence"), el("p", db.evidence.binding));
      list(
        screen,
        (db.evidence.limitations || []).map((s) => el("span", s)),
      );
      list(
        screen,
        (db.evidence.diagnostics || []).map((s) => el("span", s)),
      );
    }
    screen.append(el("h2", "Source diagnostics"));
    list(
      screen,
      db.diagnostics.map((d) => el("span", d.path + ":" + d.line + " · " + d.message)),
      "No source diagnostics.",
    );
    screen.append(el("h2", "Unresolved source sites"));
    guarded.forEach((r, i) => row(screen, r.name, "Conditional assignment · " + r.path + ":" + r.line, "guarded/" + i));
    for (const fn of db.functions) {
      const unresolved = unresolvedFacts(fn);
      if (!unresolved.length) continue;
      const box = el("div");
      list(
        box,
        unresolved.map((f) => {
          const item = el("div");
          item.append(a(f.label + " · " + f.target + " at line " + f.line, "function/" + fn.id + "/" + f.line));
          const needed = db.gap_guidance?.[f.kind];
          if (needed) item.append(el("p", needed, "hint"));
          return item;
        }),
      );
      disclosure(screen, fn.name + " · " + fn.path + " · " + unresolved.length + " sites", box);
    }
    if (!totalUnresolved)
      screen.append(el("p", "No unresolved sites recorded by the supported rules.", "hint"));
  }
  const searchRows = [];
  function register(label, detail, route, tags) {
    searchRows.push({ label, detail, route, text: [label, detail, ...tags].join(" ").toLowerCase() });
  }
  guarded.forEach((r, i) => register(r.name, "Conditional " + r.kind + " · " + r.path + ":" + r.line,
    "guarded/" + i, [...r.guards.map(g => g.expression), ...r.facts.map(f => f.target)]));
  db.processes.forEach((p, i) =>
    register(
      p.name,
      "Process",
      "architecture/" + i,
      p.namespaces.map((n) => n.name),
    ),
  );
  db.catalog.forEach((c, i) =>
    register(
      c.name,
      "Capability · " + (c.description || c.functions.length + " functions"),
      "capability/" + i,
      [
        c.owner,
        ...c.aliases,
        ...c.declared_tests,
        ...c.observed_tests,
        ...c.functions.map((id) => db.functions[id].name),
      ],
    ),
  );
  db.functions.forEach((f) =>
    register(f.name, "Function · " + f.path + ":" + f.line, "function/" + f.id, [
      ...f.processes,
      ...f.capabilities,
      ...f.tables,
      ...f.tests,
    ]),
  );
  db.tables.forEach((t, i) =>
    register(
      t.name,
      "Table · " + t.sites.length + " source sites",
      "table/" + i,
      t.sites.map((s) => s.target),
    ),
  );
  db.scripts.forEach((file, i) =>
    register(
      file.path,
      "Script · " + file.loads.length + " load or computed system sites",
      "script/" + i,
      file.loads.map((site) => site.target),
    ),
  );
  db.tours.forEach((t, i) =>
    register(t.title, "Walkthrough · " + t.steps.length + " steps", "tour/" + i + "/0", [t.description]),
  );
  function search(text) {
    const words = text.toLowerCase().trim().split(/\s+/);
    const results = searchRows.filter((r) => words.every((w) => r.text.includes(w)));
    const limit = 75;
    title(
      screen,
      "Search results",
      results.length + " matches" + (results.length > limit ? " · showing the first " + limit : ""),
    );
    const box = el("div", undefined, "stack");
    results.slice(0, limit).forEach((r) => row(box, r.label, r.detail, r.route));
    screen.append(box);
    if (!results.length)
      screen.append(el("p", "Try a symbol, business name, repository path, or table.", "hint"));
  }
  for (const entry of db.change_inventory?.rows || []) {
    const movedScope = entry.base && entry.head && (
      JSON.stringify(entry.base.processes) !== JSON.stringify(entry.head.processes) ||
      JSON.stringify(entry.base.capabilities) !== JSON.stringify(entry.head.capabilities));
    if (entry.symbol && entry.head && !movedScope) continue;
    const scopes = [entry.base,entry.head].filter(Boolean).flatMap(s => [...s.processes,...s.capabilities]);
    register(entry.symbol || entry.path, "Change · " + entry.status + " · " + entry.path,
      "changes?item=" + entry.id, [entry.kind,...scopes]);
  }
  const runtimeAnchor = /^(?:at-(?:event|span|timer-window)-\d+|dispatch(?:-\d+)?|message-paths|timer-delivery)$/;
  function draw() {
    screen.replaceChildren();
    const parts = location.hash.slice(1).split("/");
    const replayAnchor = runtimeAnchor.test(parts[0]);
    const changes = db.change_inventory && (location.hash === "#changes" || location.hash.startsWith("#changes?"));
    const view = changes ? "changes" : replayAnchor ? "runtime" : parts[0] || "architecture";
    const active =
      { function: "architecture", capability: "catalog", tour: "tours", table: "tables", script: "scripts", guarded: "scripts" }[
        view
      ] || view;
    for (const link of document.querySelectorAll(".rail nav a")) {
      if (!query.value.trim() && link.hash === "#" + active) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    if (query.value.trim()) {
      search(query.value);
      return;
    }
    switch (view) {
      case "topology":
        if (db.ipc_topology) atlasProcessMap(screen, db, parts.slice(1), {el, a, fileLink, hasSourceBrowser}, false);
        else architecture([], false);
        break;
      case "call-paths":
        atlasCallPathScreen(screen, db, parts, {el,a,fileLink,hasSourceBrowser});
        break;
      case "changes":
        atlasChangeNavigator(screen, db.change_inventory, () => { displayedHash = location.hash; });
        break;
      case "guarded":
        guardedDetail(parts);
        break;
      case "architecture":
      case "function":
        architecture(parts, view === "function");
        break;
      case "catalog":
      case "capability":
        capabilities(validIndex(db.catalog, parts[1]));
        break;
      case "tours":
      case "tour":
        walkthrough(parts);
        break;
      case "scripts":
      case "script":
        scripts(parts);
        break;
      case "tables":
      case "table":
        tables(validIndex(db.tables, parts[1]), parts[2]);
        break;
      case "runtime":
        runtime();
        if (replayAnchor)
          requestAnimationFrame(() =>
            document.getElementById(parts[0])?.scrollIntoView({ block: "nearest" }),
          );
        break;
      case "gaps":
        gaps();
        break;
      default:
        architecture([], false);
    }
  }
  function rememberQuery() {
    history.replaceState({ atlasQuery: query.value }, "");
    draw();
  }
  function savedQuery() {
    return typeof history.state?.atlasQuery === "string" ? history.state.atlasQuery : "";
  }
  let displayedHash = location.hash;
  query.addEventListener("input", rememberQuery);
  query.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      query.value = "";
      rememberQuery();
    }
  });
  function restoreView() {
    const saved = savedQuery();
    if (displayedHash === location.hash && query.value === saved) return;
    displayedHash = location.hash;
    query.value = saved;
    // Keep the target element alive when navigating between recorded endpoints.
    if (
      !saved && runtimeAnchor.test(location.hash.slice(1)) &&
      screen.querySelector(".at-runtime") &&
      document.getElementById(location.hash.slice(1))
    )
      return;
    draw();
  }
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a");
    if (!query.value || !link || !link.hash || link.href !== location.href ||
        event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    // A search can lead back to the function already in the URL. Keep both history entries.
    event.preventDefault();
    history.pushState(null, "");
    restoreView();
  });
  window.addEventListener("popstate", restoreView);
  window.addEventListener("hashchange", restoreView);
  query.value = savedQuery();
  draw();
})();
