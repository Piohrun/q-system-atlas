"""Evidence at direct q dictionary returns and later uses of a local call result."""
from .analyze import field, identifier, literal_arity, parts, qualify, regular_symbol, syntax_encoding
from .lineage import children, position, unparen


MAX_FIELDS = 128
MAX_SITES = 32
MAX_LOOKUPS = 128
MAX_CANDIDATES = 32
MAX_CONSUMERS = 128


def _excerpt(source, node, limit=160):
    text = source.text(node)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _walk(node):
    if node.tag in {"func_definition", "sql_expression", "table_definition"}:
        return
    yield node
    for child in children(node):
        yield from _walk(child)


def _result(source, node, path, guards):
    expr = unparen(node)
    row = dict(path=path, guards=guards, form="other result", expression=_excerpt(source, expr), **position(expr))
    if expr.tag != "func_app" or source.text(field(expr, "function")) != "!":
        return row
    keys, values = unparen(field(expr, "parameter1")), unparen(field(expr, "parameter2"))
    if keys is None or values is None:
        return row
    row["form"] = "unresolved dyadic !"
    if keys.tag != "symbol_list":
        row["reason"] = "Key expression is not a literal vector of simple symbols. Dyadic ! has other meanings."
        return row
    symbols = children(keys)
    if len(symbols) > MAX_FIELDS:
        row["reason"] = f"The literal vector exceeds the {MAX_FIELDS}-key limit."
        return row
    names = [regular_symbol(n) for n in symbols]
    if not all(names) or len(set(names)) != len(names):
        row["reason"] = "The key vector has an unsupported or repeated symbol."
        return row
    operands = parts(values) if values.tag == "list_definition" else children(values) if values.tag in {
        "symbol_list", "number_list", "temporal_list"} else []
    if len(names) != len(operands) or any(n is None for n in operands):
        row["reason"] = "The value expression has no matching, explicit positional list."
        return row
    row.update(form="literal dictionary", fields=[
        dict(name=name, key_site=position(key), expression=_excerpt(source, operand), value_site=position(operand),
             syntax_sha256=syntax_encoding(source, operand)[0]) for name, key, operand in zip(names, symbols, operands)])
    return row


def _returns(source, body):
    rows, omitted, interesting = [], 0, False

    def record(node, label, guards):
        nonlocal omitted, interesting
        expr = unparen(node)
        if (source.text(field(expr, "function")) == "!" and field(expr, "parameter1") is not None
                and field(expr, "parameter2") is not None):
            interesting = True
        if len(rows) == MAX_SITES:
            omitted += 1
        else:
            rows.append(_result(source, expr, label, guards))

    def inspect(node, guards, result_path=None):
        if node.tag in {"func_definition", "sql_expression", "table_definition"}:
            if result_path:
                record(node, result_path, guards)
            return
        fn = field(node, "function")
        if fn is not None and fn.tag == "return":
            output = field(node, "parameter1")
            if output is not None:
                label = "guarded explicit" if guards else "final explicit" if result_path else "early explicit"
                record(output, label, guards)
            return
        verb = source.text(fn)
        params = field(node, "parameters")
        if result_path and verb == "$" and params is not None:
            args = parts(params)
            if len(args) >= 3 and len(args) % 2 == 1 and all(arg is not None for arg in args):
                for i in range(0, len(args) - 1, 2):
                    inspect(args[i], guards)
                    branch = dict(control="$", arm=1 + i // 2, condition=_excerpt(source, args[i]), **position(args[i]))
                    inspect(args[i + 1], guards + [branch], "conditional result")
                inspect(args[-1], guards + [dict(control="$", arm="otherwise", **position(fn))], "conditional result")
                return
        if result_path:
            record(node, result_path, guards)
        if verb in {"if", "while", "do", "$"} and params is not None:
            context = dict(control=verb, **position(fn))
            operands = children(params)
            if operands:
                context["condition"] = _excerpt(source, operands[0])
            for arg in operands:
                inspect(arg, guards + [context])
            return
        for child in children(node):
            inspect(child, guards)

    for stmt in children(body):
        inspect(stmt, [], "final expression" if stmt.get("field") == "output" else None)
        op = field(unparen(stmt), "function")
        if op is not None and op.tag == "return":
            break
    return (rows, omitted) if interesting else ([], 0)


def _binding(source, node):
    op = field(node, "function")
    if op is None or op.tag != "assignment_func" or source.text(op).endswith("::"):
        return None
    lhs = unparen(field(node, "parameter1"))
    if lhs is None:
        return None
    target = lhs
    while target is not None and target.tag == "func_app":
        target = field(target, "function")
    if target is None or target.tag != "variable" or not identifier(source.text(target)):
        return None
    return source.text(target), lhs, op


def _origin(source, namespace, node, bound):
    binding = _binding(source, node)
    if not binding or binding[1].tag != "variable" or source.text(binding[2]) != ":":
        return None
    call = unparen(field(node, "parameter2"))
    fn = field(call, "function")
    args = field(call, "parameters")
    if fn is None or fn.tag != "variable" or args is None:
        return None
    operands = parts(args)
    name = source.text(fn)
    origin = dict(target=name if name in bound else qualify(namespace, name), argument_count=len(operands),
                  binding_site=position(binding[1]), **position(call))
    if name in bound:
        origin["reason"] = "The applied name is a local or argument and can hold data or a callable."
    elif any(arg is None for arg in operands):
        origin["reason"] = "The source application has argument holes and can construct a projection."
    return origin


def _lookups(source, namespace, body, bound, locals_used):
    active, known, rows, omitted = {}, set(), [], 0
    for statement in children(body):
        nodes = list(_walk(statement))
        writes = {}
        for node in nodes:
            if binding := _binding(source, node):
                name = binding[0]
                if name in locals_used:
                    origin = _origin(source, namespace, node, bound)
                    if origin:
                        known.add(name)
                    writes.setdefault(name, []).append((node, origin, binding[1]))

        write_targets = {id(target) for group in writes.values() for _, _, target in group}
        for node in nodes:
            if node.tag != "func_app" or id(node) in write_targets:
                continue
            operator = field(node, "function")
            name = source.text(operator)
            if operator is None or operator.tag != "variable" or name not in known:
                continue
            params = field(node, "parameters")
            args = parts(params) if params is not None else [field(node, "parameter1")]
            if not args or args[0] is None:
                continue
            if len(rows) == MAX_LOOKUPS:
                omitted += 1
                continue
            first = unparen(args[0])
            symbol = regular_symbol(first)
            kind = "literal key" if symbol else "numeric index" if first.tag == "number" else "computed index"
            row = dict(local=name, kind=kind, operand=_excerpt(source, first), lookup=position(first),
                       application=position(node))
            if symbol:
                row["key"] = symbol
            if name in writes or name not in active:
                row["reason"] = "The local was rebound, conditionally assigned or written in the same statement."
            else:
                row["assignment"] = active[name]
            rows.append(row)
        for name, group in writes.items():
            active.pop(name, None)
            if len(group) == 1 and group[0][0] is unparen(statement) and group[0][1]:
                active[name] = group[0][1]
        op = field(unparen(statement), "function")
        if op is not None and op.tag == "return":
            break
    return rows, omitted


def source_records(source, namespace, fn, body, bound, facts):
    result = {}
    if "!" in source.text(body):
        sites, omitted = _returns(source, body)
        if sites:
            result["return_keys"] = dict(arity=literal_arity(source, fn), sites=sites, omitted_sites=omitted)
    locals_used = {f["target"] for f in facts if f["kind"] == "unresolved-apply-or-index"}
    if locals_used:
        rows, omitted = _lookups(source, namespace, body, bound, locals_used)
        if rows:
            result["result_lookups"] = rows
        if omitted:
            result["omitted_result_lookups"] = omitted
    return result


def resolve(snapshot):
    from .index import candidate_definitions

    for caller in snapshot.definitions.values():
        if "result_lookups" not in caller:
            continue
        result = []
        for raw in caller["result_lookups"]:
            row = dict(raw)
            result.append(row)
            assignment = row.get("assignment")
            if not assignment:
                continue
            if assignment.get("reason"):
                row["reason"] = assignment["reason"]
                continue
            candidates = candidate_definitions(snapshot, caller, assignment["target"])
            row["candidates"] = []
            if not candidates:
                row["reason"] = "No compatible indexed lambda. This application can index data or use an external binding."
            if len(candidates) > MAX_CANDIDATES:
                row["reason"] = f"{len(candidates)} compatible definitions exceed the {MAX_CANDIDATES}-candidate limit."
                continue
            for callee in candidates:
                target = dict(path=callee["path"], name=callee["name"], processes=callee["processes"])
                row["candidates"].append(target)
                contract = callee.get("return_keys")
                if callee.get("projection") or callee.get("conditionally_reassigned") or callee.get("reassigned_in_file"):
                    target["reason"] = "Projected or reassigned binding."
                elif not contract:
                    target["reason"] = "No supported dictionary return in this body."
                elif assignment["argument_count"] != contract["arity"]:
                    target["reason"] = "Argument count differs from this lambda's rank."
                elif "key" not in row:
                    target["reason"] = "The first index is not a literal symbol."
                else:
                    matches = []
                    for site in contract["sites"]:
                        match = dict(path=site["path"], line=site["line"], column=site["column"])
                        if site["form"] != "literal dictionary":
                            match["status"] = "unresolved result"
                        else:
                            found = next((f for f in site["fields"] if f["name"] == row["key"]), None)
                            match.update(status="listed" if found else "absent from literal return")
                            if found:
                                match.update(key_site=found["key_site"], value_site=found["value_site"],
                                             expression=found["expression"])
                        matches.append(match)
                    target["matches"] = matches
                    if contract.get("omitted_sites"):
                        target["omitted_return_sites"] = contract["omitted_sites"]
                    if len(callee.get("return_key_consumers", [])) >= MAX_CONSUMERS:
                        callee["omitted_return_key_consumers"] = callee.get("omitted_return_key_consumers", 0) + 1
                        continue
                    callee.setdefault("return_key_consumers", []).append(dict(
                        caller=caller["name"], path=caller["path"], processes=caller["processes"],
                        local=row["local"], key=row["key"], lookup=row["lookup"], assignment=assignment,
                        matches=matches))
        caller["result_lookups"] = result


def compare_fields(base, head):
    def fields(d):
        contract = (d or {}).get("return_keys", {})
        sites = contract.get("sites", [])
        if not contract.get("omitted_sites") and len(sites) == 1 and sites[0]["form"] == "literal dictionary":
            return {f["name"]: f for f in sites[0]["fields"]}
        return None

    old, new = fields(base), fields(head)
    if old is None or new is None:
        return None
    return dict(added=[k for k in new if k not in old], removed=[k for k in old if k not in new],
                value_syntax_changed=[k for k in new if k in old and new[k]["syntax_sha256"] != old[k]["syntax_sha256"]],
                base_order=list(old), head_order=list(new))


def evidence_lines(definition):
    """Human-readable text with independently navigable source positions."""
    if not definition:
        return
    owner, path = definition["name"], definition["path"]

    def point(label, site, name=owner, file=path):
        return dict(label=label, path=file, name=name, line=site["line"], column=site["column"])

    contract = definition.get("return_keys", {})
    for site in contract.get("sites", []):
        label = site["path"].capitalize() + " · " + site["form"]
        if site["guards"]:
            label += " inside " + ", ".join(g["control"] for g in site["guards"])
        if site.get("reason"):
            label += " · " + site["reason"]
        yield label, [point("return", site)]
        for item in site.get("fields", []):
            yield ("`" + item["name"] + " ← " + item["expression"],
                   [point("key", item["key_site"]), point("value", item["value_site"])])
    if contract.get("omitted_sites"):
        yield f'{contract["omitted_sites"]} more return sites omitted.', []
    for row in definition.get("return_key_consumers", []):
        statuses = ", ".join(dict.fromkeys(m["status"] for m in row["matches"]))
        caller, file = row["caller"], row["path"]
        process = " (" + ", ".join(row["processes"]) + ")" if row["processes"] else ""
        yield (f'Possible caller lookup · {caller}{process} · {row["local"]}[`{row["key"]}] · {statuses}',
               [point("call assigned to " + row["local"], row["assignment"], caller, file),
                point("first index", row["lookup"], caller, file)])
    for row in definition.get("result_lookups", []):
        label = f'{row["local"]} · {row["kind"]} · {row["operand"]}'
        links = [point("first index", row["lookup"])]
        if origin := row.get("assignment"):
            links.append(point("source application " + origin["target"], origin))
        if row.get("reason"):
            label += " · " + row["reason"]
        yield label, links
        for candidate in row.get("candidates", []):
            title = "Possible source " + candidate["name"] + " in " + candidate["path"]
            if candidate["processes"]:
                title += " (" + ", ".join(candidate["processes"]) + ")"
            if candidate.get("reason"):
                yield title + " · " + candidate["reason"], []
            for match in candidate.get("matches", []):
                anchor = match.get("key_site", match)
                yield title + " · " + match["status"], [point("return", anchor, candidate["name"], candidate["path"])]
            if candidate.get("omitted_return_sites"):
                yield f'{candidate["omitted_return_sites"]} more return sites omitted.', []
    for key, label in (("omitted_result_lookups", "local lookups"), ("omitted_return_key_consumers", "possible caller uses")):
        if definition.get(key):
            yield f'{definition[key]} more {label} omitted.', []


def delta_labels(delta):
    if not delta:
        return []
    labels = []
    for key, title in (("added", "Keys added"), ("removed", "Keys removed"), ("value_syntax_changed", "Value expressions changed")):
        if delta[key]:
            labels.append(title + " · " + ", ".join(delta[key]))
    if delta["base_order"] == delta["head_order"]:
        labels.append("Same literal key order at both return sites · " + ", ".join(delta["head_order"]))
    if delta["base_order"] != delta["head_order"] and not delta["added"] and not delta["removed"]:
        labels.append("Key order changed.")
    return labels
