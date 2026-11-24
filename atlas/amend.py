"""Describe q amend and indexed assignment syntax, retaining runtime binding alternatives."""
import re
from html import escape

from .analyze import field, literal_file_path, parts, qualify, regular_symbol
from .attribute_facts import value_attribute_fact
from .lineage import children, position, unparen
from .schema_literals import literal_declaration
from .startup_facts import conditional_paths, inactive


SCOPE = ("Each site describes source syntax. An earlier table declaration supports a possible field when "
         "the binding still holds that table. A variable operand can supply data, a name symbol or a function. "
         "A symbol selector can address a dictionary key or namespace member. Execution and persistence require observation.")
INDEX_OPS = {":", "+:", ",:"}


def excerpt(source, node):
    value = source.text(node)
    return value[:160] + ("…" if len(value) > 160 else "")


def table_column(declaration, name):
    if declaration and not any(c["role"] == "key" for c in declaration["columns"]):
        matches = [c for c in declaration["columns"] if c["name"] == name]
        if len(matches) == 1 and declaration["complete_columns"]:
            return {k: matches[0][k] for k in ("name", "line", "column", "end_line", "end_column")}
    return None


def selector(source, op, args):
    """Only a shallow symbol or a row-then-field pair can name a supported simple-table field."""
    if op == "@":
        parts_ = args
    elif op == ".":
        node = args[0]
        if node.tag != "list_definition":
            return dict(kind="computed or unsupported deep path", expression=excerpt(source, node)), None
        parts_ = parts(node)
    else:
        parts_ = args
    expression = ";".join(excerpt(source, n) for n in parts_)
    if not parts_:
        return dict(kind="whole value", expression="()"), None
    candidate = None
    kind = "key, position or computed path"
    if len(parts_) == 1 and op != ".":
        candidate = regular_symbol(parts_[0])
        if candidate:
            kind = "symbol selector"
    elif len(parts_) == 2 and parts_[0] is not None and parts_[0].tag == "number" and re.fullmatch(
            r"[0-9]+", source.text(parts_[0])):
        candidate = regular_symbol(parts_[1])
        if candidate:
            kind = "literal row then symbol"
    picked = dict(kind=kind, expression=expression)
    if candidate:
        picked.update(symbol=candidate, **position(parts_[-1]))
    return picked, candidate


def operand(source, node, namespace, bound, indexed):
    expr = excerpt(source, node)
    record = dict(expression=expr, **position(node))
    if indexed and node.tag == "variable":
        if expr in bound:
            return dict(record, kind="local binding", local=expr)
        if expr.startswith("."):
            return dict(record, kind="qualified binding", binding=expr)
        return dict(record, kind="unqualified indexed binding", spelling=expr, lexical_namespace=namespace)
    if indexed:
        return dict(record, kind="chained or computed assignment target")
    if (path := literal_file_path(node)) is not None:
        return dict(record, kind="literal file handle", file_path=path,
                    address="absolute" if path.startswith("/") else "relative")
    if node.tag == "symbol" and expr == "`.":
        return dict(record, kind="root namespace", binding=".")
    if sym := regular_symbol(node):
        if sym.startswith("."):
            return dict(record, kind="qualified symbol handle", binding=sym)
        return dict(record, kind="relative symbol handle", spelling=sym)
    if node.tag == "table_definition":
        return dict(record, kind="inline table value")
    if (source.text(field(node, "function")) == "!" and
            (lhs := field(node, "parameter1")) is not None and lhs.tag == "symbol_list"
            and field(node, "parameter2") is not None):
        return dict(record, kind="symbol-keyed dictionary expression")
    if node.tag == "func_definition":
        return dict(record, kind="literal function")
    if node.tag == "variable":
        return dict(record, kind="runtime operand", **({"local": expr} if expr in bound else
                    {"referenced_variable": qualify(namespace, expr)}))
    return dict(record, kind="expression operand")


def describe(source, node, namespace, bound, guards):
    fn, params = field(node, "function"), field(node, "parameters")
    op = source.text(fn)
    lhs = field(node, "parameter1")
    if op in {"@", "."} and params is not None:
        args = parts(params)
        if len(args) not in {3, 4}:
            return None
        if any(arg is None for arg in args):
            return dict(form="projection", operator=op, holes=[i + 1 for i, arg in enumerate(args) if arg is None],
                        **position(node), guards=guards)
        target = unparen(args[0])
        obj = operand(source, target, namespace, bound, False)
        if len(args) == 3 and obj["kind"] == "literal function":
            return dict(form="protected application", operator=op, operand=obj, **position(node), guards=guards)
        if op == "@" and value_attribute_fact(source, args) and obj["kind"] == "expression operand":
            obj["kind"] = "fresh value"
        form = "dyadic amend" if len(args) == 4 else "unary amend"
        if len(args) == 3 and obj["kind"] in {"runtime operand", "expression operand"}:
            # The evaluated operand can be data, a name symbol, or a callable.
            form = "unary amend or protected application"
        use, name = selector(source, op, [unparen(args[1])])
        update = excerpt(source, args[2])
        value = args[3] if len(args) == 4 else None
    elif (op in INDEX_OPS and fn is not None and fn.tag == "assignment_func" and lhs is not None
          and lhs.tag == "func_app" and field(lhs, "parameters") is not None):
        target = unparen(field(lhs, "function"))
        if target is None:
            return None
        obj = operand(source, target, namespace, bound, True)
        form = ("unsupported chained indexed assignment" if obj["kind"] == "chained or computed assignment target"
                else "indexed assignment")
        use, name = selector(source, "indexed", parts(field(lhs, "parameters")))
        update = op
        value = field(node, "parameter2")
    else:
        return None
    row = dict(form=form, operator=op, update=update, operand=obj, selector=use, **position(node), guards=guards)
    if value is not None:
        row["supplied_value"] = dict(expression=excerpt(source, value), **position(value))
    if obj["kind"] == "literal file handle" and op == "." and use["kind"] == "whole value" and update == "," and len(args) == 4:
        row["file_operation"] = dict(kind="possible append", payload=("table literal" if unparen(args[3]).tag == "table_definition"
                                                                    else "expression"), layout="unverified")
    if obj["kind"] == "inline table value" and name:
        column = table_column(literal_declaration(source, "<literal>", target), name)
        if column and not inactive(guards):
            row["field_candidate"] = dict(scope="inline table value", field=name, declaration=column)
    return row


def scan(source, node, namespace, bound):
    if node is None:
        return []
    records = []
    pending = [(node, [])]
    while pending:
        current, guards = pending.pop()
        if current.tag in {"func_definition", "sql_expression", "table_definition"}:
            continue
        if current.tag == "func_app":
            row = describe(source, current, namespace, bound, guards)
            if row:
                records.append(row)
            op = source.text(field(current, "function"))
            params = field(current, "parameters")
            if op in {"$", "if", "while", "do"} and params is not None:
                paths = conditional_paths(source, op, parts(params))
                if paths is not None:
                    pending.extend((part, [*guards, *extra]) for part, extra, _ in reversed(paths))
                    continue
        pending.extend((child, guards) for child in reversed(children(current)))
    return sorted(records, key=lambda r: (r["line"], r["column"], r["end_line"], r["end_column"]))


def declarations(definitions, statements, counts, conditional):
    known = {s["table_declaration"]["name"]: s["table_declaration"]
             for s in statements if "table_declaration" in s}
    for owner in [*definitions, *statements]:
        for site in owner.get("amend_sites", []):
            obj = site.get("operand", {})
            binding = obj.get("binding") or obj.get("referenced_variable")
            declaration = known.get(binding)
            if (not declaration or counts[binding] != 1 or binding in conditional or inactive(site["guards"])
                    or (declaration["line"], declaration["column"]) >= (site["line"], site["column"])):
                continue
            name = site.get("selector", {}).get("symbol")
            if name and (column := table_column(declaration, name)):
                site["field_candidate"] = dict(scope="earlier same-file table declaration", binding=binding,
                                               field=name, declaration=column,
                                               effect=("returned table value" if "referenced_variable" in obj else
                                                       "possible named table change"))


def sites(snapshot, target):
    from .index import labels
    owners = [(d["path"], d["name"], d["processes"], d) for d in snapshot.definitions.values()]
    for path, stmts in snapshot.top_level.items():
        scopes = labels(path, snapshot.config["processes"])
        owners.extend((path, "<top level>", scopes, s) for s in stmts)
    out = []
    for path, name, processes, owner in owners:
        for site in owner.get("amend_sites", []):
            obj = site.get("operand", {})
            keys = {name, obj.get("binding"), obj.get("referenced_variable")}
            if obj.get("kind") in {"relative symbol handle", "qualified symbol handle", "literal file handle"}:
                keys.add(obj["expression"])
            f = site.get("field_candidate")
            if f and "binding" in f:
                keys.add(f["binding"] + "." + f["field"])
            if target is None or target in keys:
                out.append(dict(site, path=path, function=name, processes=processes,
                                blob=snapshot.blobs.get(path), source_sha256=snapshot.hashes.get(path)))
    return sorted(out, key=lambda s: (s["path"], s["line"], s["column"], s["end_line"], s["end_column"]))


def summary(s):
    obj = s.get("operand")
    text = s["form"] + " " + s["operator"]
    if obj:
        text += " · " + obj["kind"] + " " + obj["expression"]
    if obj and obj["kind"] == "relative symbol handle":
        text += " (resolved in the active q namespace)"
    if obj and obj["kind"] == "literal file handle" and obj["address"] == "relative":
        text += " (relative to the executing process)"
    if pick := s.get("selector"):
        text += " · " + pick["kind"] + " " + pick["expression"]
    if "update" in s:
        text += " · apply " + s["update"]
    if value := s.get("supplied_value"):
        text += " with " + value["expression"]
    if s["form"] == "projection":
        text += " · open argument positions " + ", ".join(map(str, s["holes"]))
    if "file_operation" in s:
        text += " · possible file append (" + s["file_operation"]["payload"] + " supplied)"
    if f := s.get("field_candidate"):
        text += " · possible field " + (f["binding"] + "." if "binding" in f else "") + f["field"]
        text += " · " + f.get("effect", "returned table value")
        text += " (declared at " + str(f["declaration"]["line"]) + ":" + str(f["declaration"]["column"]) + ")"
    if s.get("guards"):
        text += " · under " + ", ".join(g["form"] + " " + g["expression"] + " (" + g["branch"] + ")" for g in s["guards"])
    return text


def render(sites):
    from .render import safe_text
    if not sites:
        return ""
    rows = []
    for s in sites:
        label = f'{s["path"]}:{s["line"]}:{s["column"]} · {s["function"]} · {summary(s)}'
        rows.append("<li>" + escape(safe_text(label)) + "</li>")
    return '<section><h2>Amend and indexed assignment</h2><p>' + SCOPE + '</p><ul>' + "".join(rows) + "</ul></section>"


def declaration_changes(base, head):
    """Pair source sites only within the same path, name and byte-identical lambda expression."""
    def support(site):
        candidate = site.get("field_candidate", {})
        if candidate.get("scope") == "earlier same-file table declaration":
            return {k: candidate[k] for k in ("binding", "field", "effect")}
        return None

    def relative(site, owner):
        row = site["line"] - owner["line"]
        return row, site["column"] - (owner["column"] if row == 0 else 1), site["operator"], site["form"]

    def point(site, snap, path):
        return dict(line=site["line"], column=site["column"], blob=snap.blobs.get(path), source_sha256=snap.hashes.get(path),
                    declaration=site.get("field_candidate", {}).get("declaration"))

    result = []
    for key in sorted(base.definitions.keys() & head.definitions.keys()):
        path, name = key
        if path in base.blobs and base.blobs[path] == head.blobs.get(path):
            continue
        before, after = (snap.definitions[key] for snap in (base, head))
        if before["digest"] != after["digest"]:
            continue
        left, right = (d.get("amend_sites", []) for d in (before, after))
        if len(left) != len(right):
            continue
        for old, new in zip(left, right):
            a, b = support(old), support(new)
            if a == b:
                continue
            if relative(old, before) != relative(new, after):
                continue
            status = "lost" if b is None else "gained" if a is None else "changed"
            result.append(dict(path=path, function=name, status=status, base_candidate=a, head_candidate=b,
                               base=point(old, base, path), head=point(new, head, path)))
    return result


def change_label(row):
    def display(candidate):
        return (candidate["binding"] + "." + candidate["field"] + " (" + candidate["effect"] + ")"
                if candidate else "unresolved")
    return (f'{row["function"]} · {row["status"]} declaration evidence · '
            + display(row["base_candidate"]) + " → " + display(row["head_candidate"]))
