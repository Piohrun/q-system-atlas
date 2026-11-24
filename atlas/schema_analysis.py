"""Collect, compare and display source-declared q table shapes, including conditional literals."""
from collections import Counter, defaultdict
from html import escape
from pathlib import Path
import re

from .script_text import prefix_message
from .analyze import COMPOUND_NAME, field, parts, qualify, syntax_encoding
from .lineage import position
from .schema_literals import literal_declaration
from .startup_facts import guard as source_guard, view_clauses, view_expression


def _guard(source, node):
    text = source.text(node)
    return dict(expression=text[:256], truncated=len(text) > 256, syntax_sha256=syntax_encoding(source, node)[0], **position(node))


def extract_shapes(source, root, initial_namespace="."):
    if root.find(".//table_definition") is None:
        return []
    shapes = []
    namespace = initial_namespace
    for statement in root:
        if statement.tag == "system_command":
            match = re.fullmatch(rf"\\d\s+(\.|\.{COMPOUND_NAME})\s*", source.text(statement))
            if match:
                namespace = match[1]
            continue
        lhs = view_expression(source, statement)
        if lhs is not None:
            name = source.text(lhs)
            cond = source_guard(source, lhs, "view", "forced after first read or invalidation")
            for expression, yields_result in view_clauses(statement):
                pending = [expression]
                while pending:
                    node = pending.pop()
                    if node.tag == "table_definition":
                        direct = yields_result and node is expression
                        table = name if direct else None
                        scope = "deferred view result" if direct else "table expression in deferred view"
                        shapes.append(dict(literal_declaration(source, table, node), table=table,
                                           function=name, scope=scope, guards=[cond]))
                    elif node.tag != "func_definition":
                        pending.extend(reversed(node))
            continue
        # The context records only syntactically attributable destinations. A table
        # fed to another expression is not by itself a named table write.
        pending = [(statement, "<top level>", None, "table expression", [])]
        while pending:
            node, owner, name, scope, guards = pending.pop()
            if node.tag == "table_definition":
                shapes.append(dict(literal_declaration(source, name, node), function=owner, table=name, scope=scope, guards=guards))
                continue
            fn = source.text(field(node, "function"))
            lhs, rhs = field(node, "parameter1"), field(node, "parameter2")
            if fn in {":", "::"} and lhs is not None and lhs.tag == "variable" and rhs is not None:
                raw = source.text(lhs)
                if owner == "<top level>" or raw.startswith("."):
                    dest, role = qualify(namespace, raw), "named binding"
                elif fn == "::":
                    dest, role = raw, "invocation namespace binding"
                else:
                    dest, role = raw, "local binding"
                if rhs.tag == "func_definition":
                    pending.append((rhs, dest if owner == "<top level>" else owner, None, "table expression", guards))
                else:
                    pending.append((rhs, owner, dest, role, guards))
                continue
            params = field(node, "parameters")
            if fn in {"@", "."} and params is not None:
                args = parts(params)
                if len(args) == 3 and all(arg is not None for arg in args):
                    operation, argument, fallback = args
                    if (fallback.tag == "table_definition" and
                            (operation.tag == "func_definition" or source.text(operation) in {"value", "get"})):
                        # In the function-trap form q returns a constant fallback unchanged.
                        # A local binding for a name such as value can alter the interpretation.
                        expression = f"{source.text(operation)} applied to {source.text(argument)}"
                        guard = dict(form=fn, branch="error", expression=expression[:256], truncated=len(expression) > 256,
                                     syntax_sha256=syntax_encoding(source, params)[0], **position(operation))
                        pending.append((fallback, owner, name, scope, guards + [guard]))
                        pending.append((argument, owner, None, "table expression", guards))
                        pending.append((operation, owner, None, "table expression", guards))
                        continue
            if fn in {"if", "while", "$"} and params is not None:
                args = parts(params)
                if len(args) >= (3 if fn == "$" else 2) and all(a is not None for a in args):
                    if fn == "$" and len(args) % 2 == 1:
                        earlier = []
                        for i in range(0, len(args) - 1, 2):
                            pred, arm = args[i:i+2]
                            pending.append((pred, owner, None, "table expression", guards + earlier))
                            location = dict(form=fn, **_guard(source, pred))
                            pending.append((arm, owner, name, scope, guards + earlier + [dict(location, branch="true")]))
                            earlier = [*earlier, dict(location, branch="false")]
                        pending.append((args[-1], owner, name, scope, guards + earlier))
                        continue
                    if fn in {"if", "while"}:
                        pred, *arms = args
                        pending.append((pred, owner, None, "table expression", guards))
                        cond = guards + [dict(form=fn, branch="true", **_guard(source, pred))]
                        for arm in arms:
                            pending.append((arm, owner, None, "table expression", cond))
                        continue
            pending.extend((child, owner, None, "table expression", guards) for child in reversed(node))
    return sorted(shapes, key=lambda s: (s["line"], s["column"]))


def inventory(snap):
    records = []
    for path, shapes in sorted(snap.table_shapes.items()):
        for item in shapes:
            records.append(dict(item, path=path, blob=snap.blobs[path]))
    from .index import source_coverage
    return dict(revision=snap.revision, declarations=records, withheld_files=sorted(snap.unavailable),
                source_coverage=source_coverage(snap), partial_sources=snap.partial_sources, analyzer=snap.analyzer)


def _field_changes(before, after):
    if not before["complete_columns"] or not after["complete_columns"]:
        return []
    old, new = [{c["name"]: c for c in t["columns"]} for t in (before, after)]
    if len(old) != len(before["columns"]) or len(new) != len(after["columns"]):
        return []
    rows = []
    for name in sorted(old.keys() | new.keys()):
        a, b = old.get(name), new.get(name)
        effects = []
        if not a or not b:
            effects.append("declared field added" if b else "declared field removed")
        else:
            if a["q_type"] != b["q_type"]:
                effects.append("type changed" if a["q_type"] and b["q_type"] else "type unresolved on one side")
            for key in ("role", "ordinal", "attribute"):
                if a[key] != b[key]:
                    effects.append(key + " changed")
            if a["syntax_sha256"] != b["syntax_sha256"] and not effects:
                effects.append("initializer syntax changed")
        if effects:
            rows.append(dict(name=name, effects=effects, base=a, head=b))
    return rows


def compare_shapes(base, head):
    def groups(data):
        result = defaultdict(list)
        for r in data["declarations"]:
            result[(r["path"], r["function"], r["scope"], r["table"])].append(r)
        return result

    def identity(row):
        return (row["syntax_sha256"], tuple((g["form"], g["branch"], g["syntax_sha256"]) for g in row["guards"]))

    left, right = groups(base), groups(head)
    changes = []
    for key in sorted(left.keys() | right.keys(), key=lambda k: tuple(x or "" for x in k)):
        old, new = left.get(key, []), right.get(key, [])
        before_ids, after_ids = list(map(identity, old)), list(map(identity, new))
        if before_ids == after_ids:
            continue
        path, owner, scope, table = key
        fields = []
        if path in base["withheld_files"] or path in head["withheld_files"]:
            status = "source withheld"
        elif not old or not new:
            status = "literal introduced" if new else "literal absent at head"
        elif len(old) == len(new) == 1:
            status = "literal changed"
            fields = _field_changes(old[0], new[0])
        elif Counter(before_ids) == Counter(after_ids):
            status = "literal order changed"
        else:
            status = "multiple literal sites"
        changes.append(dict(path=path, function=owner, scope=scope, table=table, status=status, fields=fields, base=old, head=new))
    return changes


def _field_label(column):
    if column is None:
        return "absent"
    typ = column["q_type"] or "type unresolved"
    return f'{typ}, {column["role"]} {column["ordinal"]}'


def describe(change):
    table = change["table"] or "unnamed table"
    yield f'{table} · {change["scope"]} · {change["function"]} · {change["status"]}'
    for side in ("base", "head"):
        for item in change[side]:
            cond = ", ".join(f'{g["expression"]} is {g["branch"]}' for g in item["guards"])
            yield f'{side.title()} · {item["path"]}:{item["line"]}:{item["column"]}' + (" · when " + cond if cond else "")
    for f in change["fields"]:
        yield f'{f["name"]} · {", ".join(f["effects"])} · {_field_label(f["base"])} → {_field_label(f["head"])}'


def render_changes(changes):
    from .render import safe_text
    from .source_browser import citation
    h = lambda value: escape(safe_text(value))
    out = ['<section id="schema-changes"><h2>Table declarations</h2>']
    for change in changes:
        out.append('<details><summary>' + h(next(describe(change))) + '</summary>')
        for side in ("base", "head"):
            for item in change[side]:
                site = citation(side, item["path"], item["line"])
                out.append(f'<p>{side.title()} · {site}</p>')
                for g in item["guards"]:
                    out.append(f'<p>Branch · <code>{h(g["expression"])}</code> is {g["branch"]}</p>')
                columns = [h(c["name"] + " · " + _field_label(c)) for c in item["columns"]]
                if columns:
                    out.append("<p>" + " · ".join(columns) + "</p>")
        for f in change["fields"]:
            out.append(f'<p><strong>{h(f["name"])}</strong> · {h(", ".join(f["effects"]))} · '
                       f'{h(_field_label(f["base"]))} → {h(_field_label(f["head"]))}</p>')
        out.append("</details>")
    return "".join(out) + "</section>"


def command(args):
    from .cli import canonical
    from .render import safe_text
    from .workspace import snapshots
    refs = [args.base, args.ref] if args.base else [args.ref]
    reports = [inventory(s) for s in snapshots(args.repo, refs, args.cache)]
    if args.table:
        for report in reports:
            report["declarations"] = [r for r in report["declarations"] if r["table"] == args.table]
    doc = dict(schema_version=1, head=reports[-1])
    if args.base:
        doc.update(base=reports[0], changes=compare_shapes(*reports))
    if args.format == "json":
        print(canonical(doc), end="")
        return
    lines = []
    for row in doc["head"]["declarations"]:
        name = row["table"] or "unnamed table"
        lines.append(f'{name} · {row["scope"]} · {row["function"]} · {row["path"]}:{row["line"]}')
        for col in row["columns"]:
            lines.append(f'  {col["name"]} · {_field_label(col)}')
    if "changes" in doc:
        lines.extend(line for change in doc["changes"] for line in describe(change))
    for side in ("base", "head"):
        for path, detail in doc.get(side, {}).get("partial_sources", {}).items():
            lines.append(f"{side.title()} {path} · {prefix_message(detail)}")
    if doc["head"]["withheld_files"]:
        lines.append(f'{len(doc["head"]["withheld_files"])} source files withheld at head. See JSON for paths.')
    print(safe_text("\n".join(lines) or "No matching table literals at this revision."))


def add_commands(sub):
    cmd = sub.add_parser("schema", help="Inspect and compare q table literal fields, roles and declared types.")
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--ref", default="HEAD")
    cmd.add_argument("--base", help="Compare against an earlier revision")
    cmd.add_argument("--table", help="Exact source binding name")
    cmd.add_argument("--format", choices=("json", "text"), default="text")
    cmd.set_defaults(action=command)
