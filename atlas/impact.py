"""Bounded source-based review leads within declared q processes."""
from collections import Counter, defaultdict, deque
from html import escape

from .lineage import collect_lineage
from .query_compare import reordered_writes
from .index import APPLICATION_KINDS

READ_ROLES = {"value", "filter", "group", "join-key"}
MAX_GROUPS = 120
MAX_CALL_NODES = 2000
MAX_CHANGED_BINDINGS = 400


def scopes(path, processes):
    return [("process", p) for p in sorted(set(processes))] or [("file", path)]


def suffixes(name):
    segments = name.lstrip(".").split(".")
    return [".".join(segments[i:]) for i in range(len(segments))]


def unresolved_fields(op):
    return any(reason.startswith(("Row operation", "Implicit or empty", "Input schemas", "Unresolved",
                                  "Record layout", "The source table for these fields", "Computed filter list",
                                  "Join keys are computed")) for reason in op["unknown"])


def source_ref(row):
    return (row["path"], row["name"])


class ImpactIndex:
    def __init__(self, snapshot):
        self.callers = defaultdict(list)
        self.consumers = defaultdict(list)
        self.operations = defaultdict(list)
        self.suffixes = defaultdict(set)
        self.relative_tables = set()
        for d in sorted(snapshot.definitions.values(), key=source_ref):
            for fact in d["facts"]:
                if fact["kind"] in APPLICATION_KINDS:
                    for scope in scopes(d["path"], d["processes"]):
                        self.callers[scope, fact["target"]].append((d, fact))

        for op in collect_lineage(snapshot)["operations"]:
            key = op["path"], op["function"]
            self.operations[key].append(op)
            if snapshot.definitions.get(key, {}).get("ambiguous"):
                continue
            tables = {(d["name"], d.get("resolution") == "invocation-namespace")
                      for d in op["inputs"] if d["kind"] in {"binding", "named-table"}}
            for table, relative in sorted(tables):
                for scope in scopes(op["path"], op["processes"]):
                    self.consumers[scope, table].append((op, relative))
                    for suffix in suffixes(table):
                        self.suffixes[scope, suffix].add(table)
                    if relative:
                        self.relative_tables.add((scope, table))

    def reader_tables(self, write, scope):
        table = write["dataset"]
        relatives = {suffix for suffix in suffixes(table) if (scope, suffix) in self.relative_tables}
        return sorted({table} | relatives | (self.suffixes[scope, table] if write["relative_symbol"] else set()))

    def indirect(self, changed, max_depth, max_results):
        start = source_ref(changed)
        queue = deque((scope, start, []) for scope in scopes(changed["path"], changed["processes"]))
        seen = {(scope, key) for scope, key, _ in queue}
        rows, bounds = [], set()
        while queue:
            scope, key, chain = queue.popleft()
            for caller, fact in self.callers.get((scope, key[1]), ()):
                caller_key = source_ref(caller)
                if (scope, caller_key) in seen:
                    continue
                if caller.get("ambiguous"):
                    bounds.add("An ambiguous caller binding ended a call path.")
                    continue
                if len(chain) == max_depth:
                    bounds.add("Additional call sites exceed the depth bound.")
                    continue
                if len(seen) >= MAX_CALL_NODES:
                    bounds.add("Call exploration reached the per-group visited-node bound.")
                    return rows, bounds
                seen.add((scope, caller_key))
                step = dict(callee=key[1], callee_path=key[0], caller=caller_key[1], path=caller_key[0],
                            line=fact["line"], column=fact["column"], kind=fact["kind"])
                path = [*chain, step]
                if len(path) >= 2:
                    if len(rows) == max_results:
                        bounds.add("Additional indirect callers exceed the result bound.")
                        return rows, bounds
                    rows.append(dict(name=caller_key[1], path=caller_key[0], depth=len(path), chain=path,
                                     scope_kind=scope[0], scope=scope[1]))
                queue.append((scope, caller_key, path))
        return rows, bounds

    def readers(self, key, writes, max_results):
        found, bounds = [], set()
        for w in writes:
            for scope in scopes(w["path"], w["processes"]):
                for table in self.reader_tables(w, scope):
                    full = table + "." + w["field"] if w["field"] is not None else None
                    for op, relative in self.consumers.get((scope, table), ()):
                        if table != w["dataset"] and not (relative or w["relative_symbol"]):
                            continue
                        if key == (op["path"], op["function"]) and (key[1] != "<top level>" or op["line"] == w["line"]):
                            continue
                        matches = [(c["role"], c["line"], c["column"]) for c in op["columns"]
                                   if full and c["role"] in READ_ROLES and full in c["inputs"]]
                        if not matches:
                            if full and not unresolved_fields(op):
                                continue
                            matches = [("fields-unresolved" if full else "table", op["line"], op["column"])]
                        for role, row, col in matches:
                            if len(found) == max_results:
                                bounds.add("Additional consumer sites exceed the result bound.")
                                return found, bounds
                            found.append(dict(write=w, name=op["function"], path=op["path"], line=row, column=col,
                                              role=role, operation=op["operation"], scope_kind=scope[0], scope=scope[1],
                                              reader_dataset=table, invocation_namespace=relative or w["relative_symbol"]))
        return found, bounds


def write_sites(operations):
    sites = []
    for op in operations:
        dest = op["destination"]
        if dest["kind"] not in {"named-binding", "named-table"}:
            continue
        fields = []
        for col in op["columns"]:
            if col["output"] and (col["role"] in {"value", "drop"} or
                                  (col["role"] == "group" and dest["kind"] == "named-binding")):
                fields.append((col["output"], col["role"], col["line"], col["column"],
                               col.get("syntax_sha256"), col["expression"]))
        # Whole replacements and row mutations can affect readers of other fields.
        if not fields or dest["kind"] == "named-binding" or op["operation"] in {"insert", "upsert"}:
            fields.append((None, "table", op["line"], op["column"], op["syntax_sha256"], None))
        context = op.get("selection_sha256", [])
        for field, role, line, column, expression_digest, expression in fields:
            sites.append(dict(dataset=dest["name"], field=field, role=role, operation=op["operation"],
                              path=op["path"], line=line, column=column, processes=op["processes"],
                              expression=expression, formula_sha256=expression_digest, selection_sha256=context,
                              iterator_path=op.get("iterator_path", []), phase=op.get("phase"),
                              relative_symbol=dest.get("resolution") == "invocation-namespace"))
    return sites


def additional_writes(definition, operations):
    """Include global modifications whose right-hand side is outside the query rules."""
    if definition is None:
        return []
    candidates = [f for f in definition["facts"] if f["kind"] in {
        "write-table-by-name", "modify-binding-by-name", "replace-binding-by-name"}]
    covered = set()
    for op in operations:
        dest = op["destination"]
        start = (op["line"], op["column"])
        end = (op["end_line"], op["end_column"])
        assignment = []
        for i, fact in enumerate(candidates):
            if fact["target"] != dest["name"] or i in covered:
                continue
            pos = (fact["line"], fact["column"])
            if dest["kind"] == "named-table" and fact["kind"] == "write-table-by-name" and start <= pos < end:
                covered.add(i)
            elif dest["kind"] == "named-binding" and fact["kind"] == "replace-binding-by-name" and pos < start:
                assignment.append((pos, i))
        if assignment:
            covered.add(max(assignment)[1])
    return [dict(dataset=f["target"], field=None, role="table", operation=f["kind"], path=definition["path"],
                 line=f["line"], column=f["column"], processes=definition["processes"],
                 relative_symbol=f.get("resolution") == "invocation-namespace")
            for i, f in enumerate(candidates) if i not in covered]


def write_delta(current, other):
    def target(w):
        return (w["dataset"], w["field"], w["role"], w["operation"], tuple(w["processes"]), w["relative_symbol"])

    def signature(w):
        return (target(w), w.get("formula_sha256"), tuple(w.get("selection_sha256", [])),
                w.get("phase"), tuple(w.get("iterator_path", ())))

    counts = Counter(signature(w) for w in other)
    unmatched = []
    for w in current:
        k = signature(w)
        if counts[k]:
            counts[k] -= 1
        else:
            unmatched.append(w)
    old_targets = Counter()
    for key, number in counts.items():
        old_targets[key[0]] += number
    new_targets = Counter(target(w) for w in unmatched)
    result = []
    for w in unmatched:
        key = target(w)
        change = "site-delta"
        if old_targets[key] and new_targets[key]:
            change = "query-changed" if old_targets[key] == new_targets[key] == 1 else "unmatched-sites"
        result.append(dict(w, change=change))
    return result


def impact_summary(changes, base_snapshot, head_snapshot, *, max_depth=4, max_results=40):
    if not 1 <= max_depth <= 12 or not 1 <= max_results <= 500:
        raise ValueError("Impact depth must be 1–12 and the per-group result bound must be 1–500.")
    snaps = {"base": base_snapshot, "head": head_snapshot}
    indices = {side: ImpactIndex(snap) for side, snap in snaps.items()}
    groups, limits = [], set()
    truncated_groups = 0
    considered = 0
    skipped = 0

    def add_group(group):
        nonlocal truncated_groups
        if len(groups) < MAX_GROUPS:
            groups.append(group)
        else:
            truncated_groups += 1

    def group(key, side):
        return dict(path=key[0], name=key[1], side=side, indirect_callers=[], consumers=[], writes=[], limitations=[])

    def consider(key, status, before, after):
        nonlocal considered, skipped
        if considered == MAX_CHANGED_BINDINGS:
            skipped += 1
            return
        considered += 1
        sides = {"base": before, "head": after}
        if status == "uncertain" or any(d and d.get("ambiguous") for d in sides.values()):
            g = group(key, "comparison")
            g["limitations"].append("Incomplete or ambiguous source prevents attribution of changes to this binding.")
            add_group(g)
            return
        writes = {s: write_sites(i.operations.get(key, ())) for s, i in indices.items()}
        for s, i in indices.items():
            writes[s].extend(additional_writes(sides[s], i.operations.get(key, ())))
        reorder = reordered_writes(indices["base"].operations.get(key, []), indices["head"].operations.get(key, []))
        for side, other in (("head", "base"), ("base", "head")):
            g = group(key, side)
            bounds = set()
            if sides[side] and side == ("base" if status == "removed" else "head"):
                g["indirect_callers"], call_limits = indices[side].indirect(sides[side], max_depth, max_results)
                bounds.update(call_limits)
            delta = [w for w in write_delta(writes[side], writes[other])
                     if w["operation"] not in {"modify-binding-by-name", "replace-binding-by-name"}
                     or any((scope, table) in indices[side].consumers for scope in scopes(w["path"], w["processes"])
                            for table in indices[side].reader_tables(w, scope))]
            for sequence in reorder:
                delta.extend(dict(w, change="reordered") for w in write_sites(sequence[side]))
            if delta:
                g["writes"] = delta[:max_results]
                if len(delta) > max_results:
                    bounds.add("Additional named write sites exceed the result bound.")
                g["consumers"], reader_limits = indices[side].readers(key, g["writes"], max_results)
                bounds.update(reader_limits)
            if g["writes"] or g["indirect_callers"] or bounds:
                g["limitations"] = sorted(bounds)
                add_group(g)

    for c in sorted(changes, key=lambda c: (c["path"], c["name"])):
        if c.get("basis") != "Layout or comments changed":
            consider((c["path"], c["name"]), c["status"], c["base"], c["head"])
    for path in sorted(base_snapshot.top_level.keys() | head_snapshot.top_level.keys()):
        if base_snapshot.blobs.get(path) == head_snapshot.blobs.get(path):
            continue
        if path in base_snapshot.unavailable or path in head_snapshot.unavailable:
            continue
        if not any((path, "<top level>") in i.operations for i in indices.values()):
            continue
        consider((path, "<top level>"), "modified", None, None)
    if truncated_groups:
        limits.add(f"{truncated_groups} additional impact groups exceed the report bound.")
    if skipped:
        limits.add(f"{skipped} additional changed bindings or top-level files exceed the analysis bound.")
    for side, snap in snaps.items():
        if snap.unavailable or snap.duplicates:
            limits.add(f'{side.capitalize()} has {len(snap.unavailable)} unavailable files and {len(snap.duplicates)} repeated bindings.')
    return dict(groups=groups, max_depth=max_depth, max_results=max_results, max_groups=MAX_GROUPS,
                max_visited=MAX_CALL_NODES, max_changed_bindings=MAX_CHANGED_BINDINGS, skipped_changes=skipped,
                truncated_groups=truncated_groups, limitations=sorted(limits))


def group_details(group, *, html=False):
    from .render import safe_text
    from .source_browser import citation
    def text(value):
        return escape(safe_text(value)) if html else str(value)

    def site(row):
        label = f'{row["path"]}:{row["line"]}:{row["column"]}'
        return citation(group["side"], row["path"], row["line"], label) if html else label

    lines = []
    for caller in group["indirect_callers"]:
        chain = " ← ".join(f'{text(step["caller"])} ({site(step)})' for step in caller["chain"])
        lines.append(f'{caller["depth"]} possible call hops · {text(group["name"])} ← {chain} · {text(caller["scope"])}')
    for write in group["writes"]:
        target = write["dataset"] + ("." + write["field"] if write["field"] is not None else "")
        change = "Added" if group["side"] == "head" else "Removed"
        if write.get("change") == "query-changed":
            change = "Revised" if group["side"] == "head" else "Previous"
        elif write.get("change") == "reordered":
            change = "Reordered"
        elif write.get("change") == "unmatched-sites":
            change = "Unpaired"
        expression = " · " + write["expression"] if write.get("expression") else ""
        qualifier = " · invocation namespace unresolved" if write["relative_symbol"] else ""
        lines.append(f'{change} write site · {text(target)} · {text(write["operation"])} at {site(write)}{text(expression)}{qualifier}')
    for row in group["consumers"]:
        write = row["write"]
        target = write["dataset"] + ("." + write["field"] if write["field"] is not None else "")
        qualifier = f' · conditional on identical resolved dataset ({row["reader_dataset"]}) · invocation namespace unresolved' if row["invocation_namespace"] else ''
        lines.append(f'{text(target)} → {text(row["name"])} · {text(row["role"])} in {text(row["operation"])} at '
                     f'{site(row)} · {text(row["scope"])}{text(qualifier)}')
    return lines + [text(limit) for limit in group["limitations"]]


def render_impact_text(summary):
    from .render import safe_text

    lines = ["Potential source impact"]
    for g in summary["groups"]:
        lines.append(f'{g["name"]} · {g["path"]} · {g["side"]}')
        lines.extend("  " + line for line in group_details(g))
    if not summary["groups"]:
        lines.append("No indirect callers or changed named writes were identified within the supported source rules.")
    lines.extend(summary["limitations"])
    return safe_text("\n".join(lines))


def render_impact_html(summary):
    from .render import safe_text

    def h(value):
        return escape(safe_text(value), quote=True)
    body = ['<section id="impact"><h2>Potential source impact</h2>',
            '<p>Follow possible call chains and inspect consumers of changed named writes within the same declared process or source file. '
            'Each location identifies a source candidate.</p>']
    for g in summary["groups"]:
        body.append(f'<details><summary><code>{h(g["name"])}</code> · {h(g["path"])} · {h(g["side"])} '
                    f'· {len(g["indirect_callers"])} indirect callers · {len(g["consumers"])} consumer sites</summary><ul>')
        body.extend(f'<li>{line}</li>' for line in group_details(g, html=True))
        body.append('</ul></details>')
    if not summary["groups"]:
        body.append('<p>No indirect callers or changed named writes were identified within the supported source rules.</p>')
    body.extend(f'<p>{h(limit)}</p>' for limit in summary["limitations"])
    return "".join(body) + "</section>"
