"""Bounded qSQL template projection naming, separate from the origin of field values."""
from collections import Counter

from .analyze import field, parts


# q's default name uses the first operand of these arithmetic primitives and the last
# operand of the supported comparisons, casts and named applications.
LEFT_NAME = {"+", "-", "*", "%", "&", "|"}
RIGHT_NAME = {"<", ">", "=", "<=", ">=", "<>", "~", "!", "^", "#", "?", "@", "$", "in", "div", "mod",
              "like", "xbar", "xprev", "wavg", "wsum", "within"}


def implicit_name(source, node):
    from .lineage import LITERALS, children, unparen
    while node is not None:
        node = unparen(node)
        if node.tag == "variable":
            tail = source.text(node).rsplit(".", 1)[-1]
            return "x" if tail == "i" else tail
        if node.tag in LITERALS | {"symbol", "symbol_list"}:
            return "x"
        if node.tag == "list_definition":
            elements = children(node)
            if not elements:
                return "x"
            node = elements[-1]
            continue
        if node.tag != "func_app":
            return None
        fn = field(node, "function")
        if fn is None:
            return None
        named = source.text(fn)
        if fn.tag != "variable" and named not in LEFT_NAME | RIGHT_NAME:
            return None
        parameters = field(node, "parameters")
        args = (parts(parameters) if parameters is not None else
                [arg for arg in (field(node, "parameter1"), field(node, "parameter2")) if arg is not None])
        if not args or any(arg is None for arg in args):
            return None
        node = args[0] if named in LEFT_NAME else args[-1]
    return None


def label_clause(scan, row, role, specs, verb, grouped):
    """Each tuple is (source expression, raw output name, explicit alias)."""
    count = Counter()
    emitted = []
    unknown_before = False
    for node, base, alias in specs:
        name = base
        bare_exec = verb == "exec" and len(specs) == 1 and not alias
        if verb != "delete" and base is not None:
            if count[base]:
                name = f"{base}{count[base]}"
            count[base] += 1
        if unknown_before and not bare_exec:
            name = None
        scan.column(row, node, name, role)
        col = row["columns"][-1]
        if bare_exec or (verb == "exec" and grouped):
            col["output"] = None
            col["result_kind"] = "grouped-exec" if grouped else "exec-value"
            if not bare_exec and name is not None:
                col["projection_label"] = name
        elif name is None:
            scan.note(row, "The implicit output name or its collision suffix is unresolved.")
        emitted.append(col)
        if base is None:
            unknown_before = True
    if verb == "delete":
        return
    actual = Counter(c["output"] for c in emitted if c["output"] is not None)
    for col in emitted:
        name = col["output"]
        if actual[name] > 1:
            col.update(output=None, projection_label=name, result_kind="duplicate-name")
            scan.note(row, f"The result contains several fields named {name}. A lookup by that name has ambiguous lineage.")


def template_fields(scan, node, row, verb):
    from .lineage import children
    grouped = bool(children(field(node, "keys")))
    for key, role in (("columns", "drop" if verb == "delete" else "value"), ("keys", "group")):
        specs = []
        for col in children(field(node, key)):
            lhs = field(col, "parameter1")
            alias = scan.text(field(col, "function")) == ":" and lhs is not None and lhs.tag == "variable"
            rhs = field(col, "parameter2") if alias else col
            if verb == "delete" and role == "drop":
                name = scan.text(col) if col.tag == "variable" else None
            else:
                name = scan.text(lhs) if alias else implicit_name(scan.source, col)
            if rhs is not None:
                specs.append((rhs, name, alias))
        label_clause(scan, row, role, specs, verb, grouped)
    conditions = children(field(node, "conditions"))
    if len(conditions) == 1 and conditions[0].tag == "table_columns":
        conditions = children(conditions[0])
    for col in conditions:
        scan.column(row, col, None, "filter")
    if verb == "exec":
        value_specs = [c for c in row["columns"] if c["role"] == "value"]
        row["result_kind"] = ("grouped-exec" if grouped else "exec-value" if any(
            c.get("result_kind") == "exec-value" for c in value_specs) else "exec-result")
    if verb in {"select", "exec"}:
        def outputs(role):
            return {c.get("projection_label", c["output"]) for c in row["columns"] if c["role"] == role} - {None}
        collision = sorted(outputs("value") & outputs("group"))
        if collision:
            row.update(effect="version-dependent-invalid-query", destination=dict(kind="invalid-result", name="<colliding projection and group names>"))
            version = "q 4.0 (2020.03.17) and later" if verb == "select" else "The tested q 4.1 release"
            scan.note(row, version + " rejects this collision between projected and group names: " + ", ".join(collision))
            for col in row["columns"]:
                if col["output"] is not None:
                    col.update(projection_label=col["output"], output=None, result_kind="invalid-query")


def output_label(col):
    if col["output"] is not None:
        return col["output"]
    kind = col.get("result_kind")
    if kind == "exec-value":
        return "exec result"
    if kind == "grouped-exec":
        return "grouped exec" + (" · " + col["projection_label"] if "projection_label" in col else "")
    if kind in {"duplicate-name", "invalid-query"}:
        return col["projection_label"] + " · " + ("repeated name" if kind == "duplicate-name" else "invalid on tested q")
    return None
