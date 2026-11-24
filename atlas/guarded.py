"""Find direct q bindings inside top-level if branches without evaluating their guards."""
from collections import defaultdict

from .analyze import FunctionScan, field, local_names, parts, qualify, syntax_encoding
from .lineage import QueryScan, position


def collect(source, expr, namespace, arities):
    if source.text(field(expr, "function")) != "if":
        return []
    result = []
    pending = [(expr, [])]
    while pending:
        node, guards = pending.pop()
        fn = source.text(field(node, "function"))
        if fn == "if":
            args = field(node, "parameters")
            items = parts(args) if args is not None else []
            if len(items) >= 2 and items[0] is not None:
                condition = items[0]
                guard = dict(expression=source.text(condition), syntax_sha256=syntax_encoding(source, condition)[0],
                             **position(condition))
                pending.extend((branch, [*guards, guard]) for branch in reversed(items[1:]) if branch is not None)
            continue
        lhs, rhs = field(node, "parameter1"), field(node, "parameter2")
        if fn not in {":", "::"} or lhs is None or lhs.tag != "variable" or rhs is None:
            continue
        name = qualify(namespace, source.text(lhs))
        row = dict(name=name, guards=guards, source=source.text(node), kind="binding", facts=[], lineage=[],
                   syntax_sha256=syntax_encoding(source, rhs)[0], **position(node))
        if rhs.tag == "func_definition":
            row["kind"] = "function"
            body = field(rhs, "body")
            if body is not None:
                bound = local_names(source, body, field(rhs, "parameters"))
                scan = FunctionScan(source, namespace, arities, bound)
                scan.visit(body)
                row["facts"] = sorted(scan.facts, key=lambda f: (f["line"], f["column"], f["kind"], f["target"]))
                row["lineage"] = QueryScan(source, namespace, name, bound).scan(body)
        result.append(row)
    return result


def grouped(snapshot):
    result = defaultdict(list)
    for path, statements in snapshot.top_level.items():
        for stmt in statements:
            for row in stmt.get("guarded", []):
                result[path, row["name"]].append(row)
    return result


def changes(before, after):
    base, head = grouped(before), grouped(after)
    def signature(rows):
        return [(r["kind"], r["syntax_sha256"], [g["syntax_sha256"] for g in r["guards"]]) for r in rows]
    return [dict(path=path, name=name, base=base[path, name], head=head[path, name])
            for path, name in sorted(base.keys() | head.keys()) if signature(base[path, name]) != signature(head[path, name])]


def description(path, item):
    guards = " and ".join(f'{g["expression"]} ({path}:{g["line"]})' for g in item["guards"])
    return f'{item["name"]} at {path}:{item["line"]} may be assigned when {guards}'


def change_lines(review):
    for change in review.get("guarded_changes", []):
        for side in ("base", "head"):
            for item in change[side]:
                yield side.title() + " · " + description(change["path"], item)
