"""Follow only source-supported dataset and value edges within a declared process or file."""
from collections import defaultdict, deque


def endpoint_name(endpoint):
    _, name, column = endpoint
    if isinstance(name, tuple):
        path, function, line, col, binding = name
        name = f"{function}::{binding} [{path}:{line}:{col}]"
    return name + ("." + column if column is not None else "")


def local_identity(op, item):
    origin = item["local_origin"]
    return (op["path"], op["function"], origin["line"], origin["column"], item["name"])


def endpoints(op):
    dest = op["destination"]
    if dest.get("resolution") == "invocation-namespace":
        return
    dest_name = dest["name"]
    if dest.get("local_origin"):
        dest_kind, dest_name = "local-result", local_identity(op, dest)
    elif dest["kind"] in {"named-table", "named-binding"}:
        dest_kind = "exec-result" if op.get("result_kind") in {"exec-value", "grouped-exec", "exec-result"} else "dataset"
    elif dest["kind"] == "return":
        dest_kind = "function-return"
    elif dest["kind"] == "view-result":
        dest_kind = "view-result"
    else:
        # A local variable or an intermediate value has no stable cross-site identity.
        return
    datasets = [i["name"] for i in op["inputs"] if i["kind"] in {"binding", "named-table"}
                and i.get("resolution") != "invocation-namespace"]
    out = (dest_kind, dest_name, None)
    local = next((local_identity(op, item) for item in op["inputs"] if item.get("local_origin")), None)
    if local:
        yield ("local-result", local, None), out, "table"
    for name in datasets:
        yield ("dataset", name, None), out, "table"
    for field in op.get("declared_join_fields", {}).get("fields", []):
        for origin in field["origins"]:
            yield (("dataset", origin["table"], origin["field"]), (dest_kind, dest_name, field["field"]),
                   "declared join candidate · " + origin["when"])
    for col in op["columns"]:
        role = col["role"]
        if role in {"value", "group"} and col["output"] is not None:
            target = (dest_kind, dest_name, col["output"])
        elif role in {"filter", "join-key"} or col.get("result_kind") in {"exec-value", "grouped-exec"}:
            target = out
        else:
            continue
        from .dotted_columns import query_candidates
        for table, field in query_candidates(col, omit_declared_absences=True):
            yield ("dataset", table, field), target, role + " via dotted selector, conditional on live input schema"
        for field in col.get("join_field_candidates", []):
            for origin in field["origins"]:
                yield (("dataset", origin["table"], origin["field"]), target,
                       role + " via declared join candidate · " + origin["when"])
        if local:
            for field in col.get("local_inputs", []):
                yield ("local-result", local, field), target, role
        for raw in col["inputs"]:
            matches = [(name, raw[len(name) + 1:]) for name in datasets if raw.startswith(name + ".")]
            # A q symbol can contain dots. Preserve boundaries from the query inputs.
            if len(matches) == 1:
                name, input_col = matches[0]
                yield ("dataset", name, input_col), target, role


def walk(operations, seed, direction):
    adjacent = defaultdict(list)
    writers = defaultdict(set)
    seeds = set()
    for i, op in enumerate(operations):
        scopes = [("process", p) for p in op["processes"]] or [("file", op["path"])]
        dest = op["destination"]
        if dest["kind"] in {"named-table", "named-binding"} and dest.get("resolution") != "invocation-namespace":
            for scope in scopes:
                writers[scope, ("dataset", dest["name"], None)].add(i)
                for col in op["columns"]:
                    if col["output"] is not None:
                        writers[scope, ("dataset", dest["name"], col["output"])].add(i)
        for a, b, role in endpoints(op):
            for scope in scopes:
                writers[scope, b].add(i)
                start, end = (a, b) if direction == "downstream" else (b, a)
                adjacent[scope, start].append((end, a, b, role, i))
                if endpoint_name(start) == seed:
                    seeds.add((scope, start))
    queue = deque((scope, endpoint, 1) for scope, endpoint in sorted(seeds, key=repr))
    expanded = set()
    hops = []
    for_lookup = set()
    while queue:
        scope, start, depth = queue.popleft()
        if (scope, start) in expanded:
            continue
        expanded.add((scope, start))
        for end, a, b, role, i in adjacent[scope, start]:
            op = operations[i]
            ambiguous = len(writers[scope, b]) > 1
            hop = dict(depth=depth, input=endpoint_name(a), output=endpoint_name(b), output_kind=b[0],
                       role=role, scope_kind=scope[0], scope=scope[1], path=op["path"], function=op["function"],
                       line=op["line"], column=op["column"], multiple_producers=ambiguous)
            if op.get("guards"):
                hop["guards"] = op["guards"]
            if op.get("view"):
                hop.update(view=op["view"], phase="view-evaluation")
            hops.append(hop)
            for_lookup.add(i)
            if not ambiguous and (scope, end) not in expanded:
                queue.append((scope, end, depth + 1))
    hops.sort(key=lambda h: (h["depth"], h["scope_kind"], h["scope"], h["path"], h["line"], h["column"],
                             h["input"], h["output"], h["role"]))
    return dict(direction=direction, seed=seed, hops=hops), for_lookup
