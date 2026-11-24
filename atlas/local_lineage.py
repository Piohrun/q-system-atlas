"""Connect adjacent direct SELECTs through a function-local table with a cited producer."""
from .analyze import field, identifier
from .lineage import OPERATORS, UNARY, children, position, unparen


SELECT_OPERATORS = OPERATORS | UNARY | {"inter", ":"}


def direct_select(source, statement):
    """Return the assignment target, if any, and its direct SELECT expression."""
    lhs = None
    node = unparen(statement)
    if node.tag == "func_app":
        fn = field(node, "function")
        left, right = field(node, "parameter1"), field(node, "parameter2")
        if fn is not None and fn.tag == "return":
            node = unparen(left)
        elif source.text(fn) == ":" and left is not None and left.tag == "variable":
            lhs, node = left, unparen(right)
        else:
            return None
    if node is None or node.tag != "sql_expression" or (node.text or "").strip().split()[:1] != ["select"]:
        return None
    table = unparen(field(node, "table"))
    if table is None or table.tag not in {"variable", "symbol"}:
        return None
    for child in node.iter():
        if child is not node and child.tag in {"sql_expression", "func_definition"}:
            return None
        if child.tag == "func_app":
            fn = field(child, "function")
            name = source.text(fn)
            if fn is not None and fn.tag == "infix_mod_func":
                # These pure q iterator forms can still have unknown field operands.
                name = name.removesuffix("\\:").removesuffix("':").removesuffix("'")
            if name not in SELECT_OPERATORS:
                return None
    return lhs, node


def link_local_selects(scan, body):
    """Connect only consecutive statements. A later reassignment gets a different origin."""
    rows = {(row["line"], row["column"]): row for row in scan.records if row["operation"] == "select"}
    previous = None
    after_return = False
    for statement in children(body):
        if after_return:
            break
        after_return = any(child.tag == "return" for child in statement.iter())
        parsed = direct_select(scan.source, statement)
        prior, previous = previous, parsed
        if parsed is None:
            continue
        lhs_now, consumer = parsed
        # A return cannot supply a local to a later statement.
        if lhs_now is None:
            previous = None
        if prior is None or not identifier(scan.text(prior[0])):
            continue
        lhs, source = prior
        name = scan.text(lhs)
        use = unparen(field(consumer, "table"))
        if use.tag != "variable" or scan.text(use) != name:
            continue
        a = position(source)
        b = position(consumer)
        producer = rows.get((a["line"], a["column"]))
        reader = rows.get((b["line"], b["column"]))
        if (not producer or not reader or producer["destination"]["kind"] != "local-binding"
                or reader["inputs"][0]["kind"] != "argument-or-local"):
            continue
        origin = position(lhs)
        producer["destination"]["local_origin"] = origin
        reader["inputs"][0]["local_origin"] = origin
        if lhs_now is not None and reader["destination"]["kind"] == "local-binding":
            reader["destination"]["local_origin"] = position(lhs_now)
        labels = [c["output"] for c in producer["columns"] if c["role"] in {"value", "group"}]
        # A projection with implicit or duplicate output names needs a runtime schema.
        known = set(labels) if None not in labels and len(set(labels)) == len(labels) else set()
        for col in reader["columns"]:
            candidates = col.get("candidate_fields", [])
            if not candidates:
                continue
            resolved = [n for n in candidates if n in known]
            if resolved:
                col["local_inputs"] = resolved
            unresolved = [n for n in candidates if n not in known]
            warning = "The source table for these fields is unresolved: " + ", ".join(candidates)
            if warning in reader["unknown"]:
                reader["unknown"].remove(warning)
            if unresolved:
                scan.note(reader, "No explicit local SELECT output establishes these fields: " + ", ".join(unresolved))
