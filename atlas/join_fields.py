"""Column sources conditional on two direct, complete table declarations in the same q script."""
from collections import defaultdict

ASOF = {"aj", "aj0", "ajf", "ajf0"}
STANDARD_TERNARY = ASOF | {"ej"}
DECLARED = STANDARD_TERNARY | {"lj", "ljf"}
MAX_FIELDS = 128


def declared_shapes(shapes):
    by_name = defaultdict(list)
    for shape in shapes:
        if shape["table"] and shape["scope"] == "named binding":
            by_name[shape["table"]].append(shape)
    return {name: rows[0] for name, rows in by_name.items() if len(rows) == 1
            and rows[0]["complete_columns"] and not rows[0]["guards"]}


def attach_join_shapes(definitions, statements, shapes):
    available = declared_shapes(shapes)
    if not available:
        return
    for d in definitions:
        _attach(d["lineage"], available)
        for item in d.get("construction_inputs", []):
            _attach(item["lineage"], available)
    for stmt in statements:
        for key in ("lineage", "view_lineage"):
            _attach(stmt.get(key, []), available)


def _conditions(verb, name, keys, left_fields, right_fields):
    if name in keys:
        if name == keys[-1] and verb in {"aj0", "ajf0"}:
            return [("right", "matching right row"), ("left", "no matching right row")]
        return [("left", "left record")]
    if name not in right_fields:
        return [("left", "left record")]
    if name not in left_fields or verb == "ej":
        return [("right", "matching right row")]
    if verb in {"ljf", "ajf", "ajf0"}:
        return [("right", "matching non-null right value"), ("left", "no match or null right value")]
    return [("right", "matching right row"), ("left", "no matching right row")]


def _fields(op, available, requested):
    left, right = op["inputs"]
    if any(t["kind"] not in {"binding", "named-table"} or t.get("resolution") or t["name"] not in available for t in (left,right)):
        return
    a, b = (available[t["name"]] for t in (left, right))
    names = [{c["name"]: c for c in s["columns"]} for s in (a, b)]
    if any(len(cols) != len(s["columns"]) for cols,s in zip(names, (a,b))):
        return
    verb = op["operation"]
    if verb in {"lj", "ljf"}:
        keys = [c["name"] for c in b["columns"] if c["role"] == "key"]
    else:
        keys = [c["field"] for c in op["columns"] if c["role"] == "join-key"]
        if not op.get("literal_join_keys"):
            return
    if not keys or not all(key in names[0] and key in names[1] for key in keys):
        return
    if any(names[0][k].get("q_type") and names[1][k].get("q_type")
           and names[0][k]["q_type"] != names[1][k]["q_type"] for k in keys):
        return
    if verb in ASOF and not (names[1].keys() - set(keys)):
        return
    scope = [{k:s[k] for k in ("table", "line", "column", "syntax_sha256")} for s in (a,b)]
    fields = []
    ordered = dict.fromkeys([*names[0], *names[1]])
    selected = [f for f in ordered if f in requested] + [f for f in ordered if f not in requested]
    sides = {"left":left["name"], "right":right["name"]}
    for name in selected[:MAX_FIELDS]:
        origins = [dict(side=side, table=sides[side], field=name, when=when)
                   for side, when in _conditions(verb, name, keys, *names)]
        fields.append(dict(field=name, origins=origins))
    op["declared_join_fields"] = dict(
        basis="Candidate field sources assume a successful join with the two declared table shapes in this file. Runtime bindings, schemas and matches can differ.",
        declarations=scope, keys=keys, fields=fields, omitted_fields=len(selected)-len(fields))


def _point(row):
    return tuple(row[k] for k in ("line", "column", "end_line", "end_column"))


def _attach(operations, available):
    if not any(op["operation"] in DECLARED for op in operations):
        return
    joins = {}
    requested = defaultdict(set)
    for op in operations:
        pos = op["inputs"][0].get("expression_site")
        if pos:
            requested[_point(pos)].update(name for c in op["columns"] for name in c.get("candidate_fields", []))
    for op in operations:
        if op["operation"] in DECLARED and op["effect"] != "invalid-join-input":
            _fields(op, available, requested[_point(op)])
            if model := op.get("declared_join_fields"):
                joins[_point(op)] = model
    if not joins:
        return
    for op in operations:
        operand = op["inputs"][0]
        pos = operand.get("expression_site")
        if not pos or not (model := joins.get(_point(pos))):
            continue
        fields = {row["field"]: row["origins"] for row in model["fields"]}
        for col in op["columns"]:
            refs = col.get("candidate_fields", [])
            if refs:
                col["join_field_candidates"] = [dict(field=f, origins=fields[f]) for f in refs if f in fields]
        op["join_declarations"] = model["declarations"]
        op["join_basis"] = model["basis"]


def candidate_lines(op):
    for side, item in zip(("left", "right"), op["inputs"]):
        transform = item.get("reshape")
        if transform:
            names = []
            while transform:
                names.append(transform["operation"] + " " + transform["columns"])
                operand = transform["input"]
                transform = operand.get("reshape")
            yield (f'{side} operand · ' + " over ".join(names) + f' over {operand["name"]} ({operand["kind"]})')
    model = op.get("declared_join_fields")
    if model:
        yield model["basis"]
        yield "Declared schemas · " + ", ".join(f'{s["table"]} at line {s["line"]}' for s in model["declarations"])
        for row in model["fields"]:
            yield _line(row)
        if model["omitted_fields"]:
            yield f'{model["omitted_fields"]} additional declared fields omitted. Referenced fields are prioritized.'
    if op.get("join_basis"):
        yield op["join_basis"]
        for col in op["columns"]:
            for field in col.get("join_field_candidates", []):
                yield f'{col["role"]} · ' + _line(field)
    for col in op["columns"]:
        if col.get("comparison") == "equality":
            yield f'{col["field"]} · equality key on both inputs'
        elif col.get("comparison") == "as-of":
            yield f'{col["field"]} · as-of key · {col["result_time"]}'


def _line(row):
    return row["field"] + " ← " + ", ".join(
        f'{o["table"]}.{o["field"]} ({o["when"]})' for o in row["origins"])
