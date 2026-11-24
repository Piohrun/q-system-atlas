"""Compare the q queries a reviewer can locate in each revision."""
from collections import Counter, defaultdict, deque
from html import escape

from .lineage import collect_lineage
from .qsql_names import output_label


def records(snapshot):
    groups = defaultdict(list)
    for op in collect_lineage(snapshot)["operations"]:
        key = (op["path"], op["function"], op["operation"], op["destination"]["kind"], op["destination"]["name"])
        groups[key].append(op)
    return groups


def join_field_identity(op):
    groups = [op.get("declared_join_fields", {}).get("fields", [])]
    groups.extend(c.get("join_field_candidates", []) for c in op["columns"])
    return tuple(tuple((f["field"], tuple((o["table"], o["field"], o["when"]) for o in f["origins"]))
                       for f in group) for group in groups if group)


def identity(op):
    from .dotted_columns import reference_identity
    inputs = tuple((i["kind"], i["name"], i.get("resolution"), i.get("role"), "local_origin" in i) for i in op["inputs"])
    columns = tuple((c["role"], c["output"], tuple(c["inputs"]), tuple(c.get("local_inputs", ()))) for c in op["columns"])
    return (op["syntax_sha256"], inputs, columns, op["effect"], tuple(op["processes"]),
            op.get("phase"), tuple(op.get("iterator_path", ())), join_field_identity(op), reference_identity(op),
            tuple((g["form"], g["branch"], g["syntax_sha256"]) for g in op.get("guards", ())))


def unpaired(left, right):
    """Cancel matching observations without using line numbers or guessing an order between changed sites."""
    matches = defaultdict(deque)
    for i, op in enumerate(right):
        matches[identity(op)].append(i)
    old, matched = [], set()
    for op in left:
        positions = matches.get(identity(op))
        if positions:
            matched.add(positions.popleft())
        else:
            old.append(op)
    return old, [op for i, op in enumerate(right) if i not in matched]


def reordered_writes(old_ops, new_ops):
    """Compare source order within a binding and named destination. Branches remain source candidates."""
    def by_target(ops):
        groups = defaultdict(list)
        for op in ops:
            dest = op["destination"]
            if dest["kind"] in {"named-binding", "named-table"}:
                groups[dest["kind"], dest["name"]].append(op)
        return groups

    old, new = by_target(old_ops), by_target(new_ops)
    changes = []
    for key in sorted(old.keys() & new.keys()):
        left, right = old[key], new[key]
        a, b = [[identity(op) for op in seq] for seq in (left, right)]
        if a == b:
            continue
        counts, other = Counter(a), Counter(b)
        stable = {k for k, n in counts.items() if n == other[k]}
        a = [(sig, op) for sig, op in zip(a, left) if sig in stable]
        b = [(sig, op) for sig, op in zip(b, right) if sig in stable]
        start, end = 0, len(a)
        while start < end and a[start][0] == b[start][0]:
            start += 1
        while start < end and a[end-1][0] == b[end-1][0]:
            end -= 1
        if start < end:
            sample = left[0]
            changes.append(dict(path=sample["path"], function=sample["function"], destination=key[1],
                                operation="write sequence", status="write order changed",
                                base=[op for _, op in a[start:end]], head=[op for _, op in b[start:end]]))
    return changes


def query_changes(base, head):
    sides = records(base), records(head)
    result = []
    duplicates = base.duplicates | head.duplicates
    for key in sorted(sides[0].keys() | sides[1].keys()):
        path, name, operation, _, destination = key
        old, new = unpaired(sides[0].get(key, []), sides[1].get(key, []))
        if not old and not new:
            continue
        if path in base.unavailable or path in head.unavailable or (path, name) in duplicates:
            status = "source incomplete"
        elif (old and (path, name) in head.runtime_bindings) or (new and (path, name) in base.runtime_bindings):
            status = "runtime binding"
        elif len(old) == len(new) == 1:
            from .dotted_columns import reference_identity
            status = "changed"
            if old[0]["syntax_sha256"] == new[0]["syntax_sha256"]:
                if reference_identity(old[0]) != reference_identity(new[0]):
                    status = "declared qSQL reference changed"
                elif join_field_identity(old[0]) != join_field_identity(new[0]):
                    status = "declared join field sources changed"
        elif old and new:
            status = "multiple unmatched sites"
        else:
            status = "added" if new else "removed"
        result.append(dict(path=path, function=name, operation=operation, destination=destination, status=status,
                           base=old, head=new))
    by_binding = [defaultdict(list), defaultdict(list)]
    for i, side in enumerate(sides):
        for (path, name, *_), ops in side.items():
            by_binding[i][path, name].extend(ops)
    for key in sorted(by_binding[0].keys() & by_binding[1].keys()):
        old, new = (sorted(side[key], key=lambda op: (op["line"], op["column"])) for side in by_binding)
        result.extend(reordered_writes(old, new))
    for change in result:
        for side, snap in (("base", base), ("head", head)):
            for op in change[side]:
                lines = snap.source_lines[op["path"]][op["line"] - 1:op["end_line"]]
                # Tree-sitter reports byte columns, including when non-ASCII text
                # precedes a query on the same line.
                pieces = [s.encode("utf-8") for s in lines]
                pieces[-1] = pieces[-1][:op["end_column"] - 1]
                pieces[0] = pieces[0][op["column"] - 1:]
                source = b"\n".join(pieces).decode("utf-8")
                op["source_excerpt"] = source[:4096]
                op["source_truncated"] = len(source) > 4096
    return result


def readout(op):
    if op.get("phase") == "view-evaluation":
        yield f'When q evaluates the view {op["view"]}'
    inputs = ", ".join(f'{i["name"]} ({i["kind"]})' for i in op["inputs"])
    yield f'{op["path"]}:{op["line"]}:{op["column"]} · {inputs} → {op["destination"]["name"]} · {op["effect"]}'
    if op.get("iterator_path"):
        yield "Inside iterator " + " → ".join(op["iterator_path"])
    if op.get("phase"):
        yield "Evaluation phase · " + op["phase"]
    for col in op["columns"]:
        output = output_label(col)
        label = col["role"] + (f" {output}" if output else "")
        yield f'{label} · {col["expression"]}'
    from .join_fields import candidate_lines
    yield from candidate_lines(op)
    from .dotted_columns import lines as dotted_lines
    yield from dotted_lines(op)
    yield from op["unknown"]


def render_queries_html(rows):
    if not rows:
        return ""
    from .render import safe_text
    from .source_browser import citation
    h = lambda t: escape(safe_text(t))
    parts = ['<section id="query-changes"><h2>Changed q queries</h2>']
    for r in rows:
        parts.append(f'<details><summary><code>{h(r["function"])}</code> · {h(r["operation"])} · {h(r["status"])}</summary>')
        for side in ("base", "head"):
            for op in r[side]:
                suffix = " … [excerpt]" if op["source_truncated"] else ""
                site = citation(side, op["path"], op["line"])
                parts.append(f'<p><strong>{side.title()}</strong> · {site}</p><pre class="listing">{h(op["source_excerpt"] + suffix)}</pre><ul>')
                parts.extend(f'<li>{h(line)}</li>' for line in readout(op))
                parts.append('</ul>')
        parts.append('</details>')
    return "".join(parts) + '</section>'


def render_queries_text(rows):
    if not rows:
        return []
    lines = ["", "Changed q queries"]
    for r in rows:
        lines.append(f'{r["function"]} · {r["operation"]} · {r["status"]}')
        for side in ("base", "head"):
            for op in r[side]:
                suffix = " … [excerpt]" if op["source_truncated"] else ""
                lines.append(f'  {side.title()} q · {op["source_excerpt"]}{suffix}')
                lines.extend(f'  {side.title()} · {line}' for line in readout(op))
    return lines
