"""Find bounded, directed paths of named q source applications at one Git revision."""
from collections import defaultdict, deque
from pathlib import Path
import json

from .analyze import DYNAMIC_PRIMITIVES
from .impact import scopes
from .index import APPLICATION_KINDS, candidate_definitions, labels
from .repository import AtlasError

MAX_INDEX_ROWS = 120_000
MAX_CANDIDATES = 128
MAX_DEPTH = 12
MAX_VISITS = 2_000
MAX_STEPS = 20_000
MAX_GAPS = 12
DYNAMIC = {"unresolved-apply-or-index", "unresolved-computed-application", "unresolved-nested-scope",
           "unresolved-indirect-operation", "unresolved-peer", "unresolved-qsql-operator"} | {
               "unresolved-" + op for op in DYNAMIC_PRIMITIVES}


def other_bindings(snapshot):
    held = defaultdict(lambda: defaultdict(set))
    def record(path, name, reason):
        for scope in scopes(path, labels(path, snapshot.config["processes"])):
            held[scope][name].add((path, reason))
    for path, name in snapshot.duplicates:
        record(path, name, "repeated definition")
    for path, name in snapshot.runtime_bindings:
        record(path, name, "runtime or guarded assignment")
    for path, shapes in snapshot.table_shapes.items():
        for table in shapes:
            record(path, table["name"], "table declaration")
    for path, statements in snapshot.top_level.items():
        for statement in statements:
            if statement.get("literal_binding") and not statement.get("table_declaration"):
                record(path, statement["literal_binding"], "literal data assignment")
    return held


def indexed_targets(snapshot, caller, scope, target, identifiers, blockers):
    if len(snapshot.groups.get(target, ())) > MAX_CANDIDATES:
        return "candidate limit", (), ()
    candidates = [d for d in candidate_definitions(snapshot, caller, target)
                  if scope in scopes(d["path"], d["processes"])]
    found = tuple(sorted(identifiers[d["path"], d["name"]] for d in candidates))
    if blockers and not found and all(r[1] == "table declaration" for r in blockers):
        reason = "declared table binding"
    elif blockers and not found and all(r[1] == "literal data assignment" for r in blockers):
        reason = "declared data binding"
    elif blockers or len(found) > 1 or any(d.get("reassigned_in_file") or d.get("conditionally_reassigned") for d in candidates):
        reason = "competing or runtime binding"
    elif found:
        reason = "one indexed source candidate"
    elif snapshot.groups.get(target):
        reason = "target outside selected scope"
    else:
        reason = "no indexed function"
    return reason, found, tuple(sorted(blockers)[:8])


def planned_target(dest, target_name, scope, identifiers, functions):
    if not dest:
        return "no selected target in declared load plan", (), ()
    if dest["kind"] != "function":
        return "declared data binding", (), ()
    target = identifiers.get((dest["path"], target_name))
    if target is not None:
        fn = functions[target]
        if (fn["line"], fn["column"]) == (dest["line"], dest["column"]) and scope in scopes(fn["path"], fn["processes"]):
            return "declared source target", (target,), ()
    return "selected declaration outside indexed scope", (), ()


def graph(snapshot, functions):
    """Encode fact offsets and interned binding decisions once for both offline readers."""
    identifiers = {(f["path"], f["name"]): f["id"] for f in functions}
    blockers = other_bindings(snapshot)
    contexts = {p: {b["name"]: b for b in c["bindings"]} for p, c in snapshot.load_contexts.items() if c["complete"]}
    scope_ids, group_ids, cache = {}, {}, {}
    output = dict(scopes=[], groups=[], blobs=snapshot.blobs, manifest_blob=snapshot.manifest_blob, limited=False)
    used = 0
    for fn in functions:
        caller = snapshot.definitions[fn["path"], fn["name"]]
        for scope in scopes(fn["path"], fn["processes"]):
            if scope not in scope_ids:
                scope_ids[scope] = len(output["scopes"])
                output["scopes"].append(dict(kind=scope[0], name=scope[1], nodes=[], rows={}))
            index = output["scopes"][scope_ids[scope]]
            index["nodes"].append(fn["id"])
            context = contexts.get(scope[1]) if scope[0] == "process" else None
            declaration = context.get(fn["name"]) if context is not None else None
            selected = declaration["selected"] if declaration else None
            in_plan = bool(selected and selected["kind"] == "function" and selected["path"] == fn["path"]
                           and selected["line"] == fn["line"] and selected["column"] == fn["column"])
            planned = {(a["line"], a["column"], a["target"]): a["declared_target"]
                       for a in declaration["applications"]} if in_plan else {}
            key = str(fn["id"])
            if context is not None and not in_plan:
                index.setdefault("blocked", {})[key] = "definition outside the selected load plan"
            elif fn["reassigned_in_file"] or fn["conditionally_reassigned"]:
                index.setdefault("blocked", {})[key] = "definition also reassigned"
            ordered_sites = sorted(enumerate(fn["facts"]), key=lambda item: (
                item[1]["line"], item[1]["column"], item[1]["kind"], item[1]["target"]))
            for fact_id, fact in ordered_sites:
                kind, target = fact["kind"], fact["target"]
                if kind not in APPLICATION_KINDS and kind not in DYNAMIC and kind != "projection-candidate":
                    continue
                if used >= MAX_INDEX_ROWS:
                    output["limited"] = True
                    return output
                if kind in DYNAMIC:
                    decision = (kind, (), ())
                elif kind == "projection-candidate":
                    decision = ("projection constructed at this site", (), ())
                elif fact.get("inactive_branch"):
                    decision = ("inactive literal branch", (), ())
                elif fact.get("resolution") == "qsql-column-or-binding":
                    decision = ("qSQL column or binding", (), ())
                elif in_plan:
                    dst = planned.get((fact["line"], fact["column"], target))
                    decision = planned_target(dst, target, scope, identifiers, functions)
                else:
                    cache_key = (scope, tuple(fn["processes"]), target)
                    if cache_key not in cache:
                        cache[cache_key] = indexed_targets(snapshot, caller, scope, target, identifiers,
                                                           blockers[scope].get(target, ()))
                    decision = cache[cache_key]
                if decision not in group_ids:
                    group_ids[decision] = len(output["groups"])
                    reason, targets, other = decision
                    output["groups"].append([reason, list(targets), [list(x) for x in other]])
                index["rows"].setdefault(key, []).append([fact_id, group_ids[decision]])
                used += 1
    return output


def endpoints(project, name, file, process):
    matches = [node for node in project["functions"] if node["name"] == name and
               (file is None or node["path"] == file) and (process is None or process in node["processes"])]
    if len(matches) != 1:
        options = ", ".join(m["path"] for m in matches[:10])
        raise AtlasError(f"Expected one indexed definition for {name!r}, found {len(matches)}. " +
                         ("Choose its source file: "+options if options else "Check the path, declared process and analysis gaps."))
    return matches[0]["id"]


def search(project, start, end, *, process=None, depth=6, visits=MAX_VISITS):
    if not (1 <= depth <= MAX_DEPTH and 1 <= visits <= MAX_VISITS):
        raise AtlasError(f"Choose depth 1–{MAX_DEPTH} and visits 1–{MAX_VISITS}.")
    index, nodes = project["call_path_index"], project["functions"]
    def definition(i):
        f = nodes[i]
        return dict(name=f["name"],path=f["path"],line=f["line"],column=f["column"],blob=index["blobs"][f["path"]])
    sides = [set(scopes(nodes[i]["path"],nodes[i]["processes"])) for i in (start,end)]
    shared = sorted(sides[0] & sides[1])
    if process is not None:
        shared = [s for s in shared if s == ("process",process)]
    if len(shared) > 1:
        raise AtlasError("Choose one shared process: "+", ".join(s[1] for s in shared))
    result = dict(revision=project["revision"], analyzer=project["analyzer"], origin=definition(start), destination=definition(end),
                  scope=dict(kind=shared[0][0], name=shared[0][1]) if shared else None, hops=[], gaps=[],
                  gap_count=0, limits=[], visited=0, examined_sites=0, alternative_shortest=None,
                  source_coverage=project["source_coverage"], manifest_blob=index["manifest_blob"])
    if not shared:
        result["status"]="no shared declared process or unassigned source file"
        return result
    selected = next((s for s in index["scopes"] if (s["kind"],s["name"]) == shared[0]),None)
    if index["limited"]:
        result["limits"].append("source index row limit")
    if not selected or start not in selected["nodes"] or end not in selected["nodes"]:
        result["status"]="incomplete index"
        return result
    blocked = selected.get("blocked",{})
    if str(start) in blocked or str(end) in blocked:
        result["status"]="endpoint binding uncertain"
        result["limits"].append(blocked.get(str(start)) or blocked[str(end)])
        return result
    queue = deque([start])
    distances = {start: 0}
    ways = {start: 1}
    previous = {}
    stop = False
    while queue and not stop:
        owner = queue.popleft()
        distance = distances[owner]
        if end in distances and distance >= distances[end]:
            break
        outgoing = set()
        for fact_id, group_id in selected["rows"].get(str(owner),()):
            if result["examined_sites"] >= MAX_STEPS:
                result["limits"].append("examined site limit")
                stop = True
                break
            result["examined_sites"] += 1
            fact = nodes[owner]["facts"][fact_id]
            reason, ids, competing = index["groups"][group_id]
            cite = dict(path=nodes[owner]["path"],blob=index["blobs"][nodes[owner]["path"]],line=fact["line"],
                        column=fact["column"],end_line=fact.get("end_line"),end_column=fact.get("end_column"))
            if reason in {"one indexed source candidate","declared source target"} and str(ids[0]) in blocked:
                reason = blocked[str(ids[0])]
            if reason not in {"one indexed source candidate","declared source target"}:
                result["gap_count"] += 1
                if len(result["gaps"]) < MAX_GAPS:
                    result["gaps"].append(dict(caller=definition(owner),subject=fact["target"],reason=reason,site=cite,
                                               candidates=[definition(i) for i in ids[:8]],candidate_count=len(ids),other_bindings=competing))
                continue
            target = ids[0]
            if target in outgoing:
                continue
            outgoing.add(target)
            if distance >= depth:
                if target not in distances and "depth limit" not in result["limits"]:
                    result["limits"].append("depth limit")
                continue
            if target not in distances:
                if len(distances)>=visits:
                    if "visit limit" not in result["limits"]:
                        result["limits"].append("visit limit")
                    continue
                distances[target] = distance+1
                previous[target] = (owner,dict(caller=definition(owner),callee=definition(target),site=cite,
                                               kind=fact["kind"],basis=reason,guards=fact.get("guards",[])))
                ways[target] = 0
                queue.append(target)
            if distances[target] == distance + 1:
                ways[target] = min(2, ways[target] + ways[owner])
    result["visited"] = len(distances)
    if end in distances:
        target=end
        while target != start:
            target, hop = previous[target]
            result["hops"].append(hop)
        result["hops"].reverse()
        result["status"]="same definition" if start==end else "source path found"
        result["alternative_shortest"] = True if ways[end]>1 else (None if result["limits"] else False)
    else:
        result["status"]="search limit reached" if result["limits"] else "no supported source path"
    return result


def command(args):
    from .explore import build_explorer
    from .render import safe_text
    from .workspace import snapshot
    p=build_explorer(snapshot(args.repo,args.ref,args.cache))
    start=endpoints(p,args.origin,args.from_file,args.process)
    end=endpoints(p,args.destination,args.to_file,args.process)
    r=search(p,start,end,process=args.process,depth=args.depth,visits=args.visits)
    if args.format=="json":
        print(json.dumps(r,sort_keys=True,indent=2))
    else:
        rows = [f'{r["status"]} at {r["revision"]}']
        if r["scope"]:
            rows.append(f'{r["scope"]["kind"]} · {r["scope"]["name"]}')
        for hop in r["hops"]:
            site = hop["site"]
            rows.append(f'{hop["caller"]["name"]} → {hop["callee"]["name"]}  {site["path"]}:{site["line"]}:{site["column"]}  {hop["basis"]}')
            for guard in hop["guards"]:
                rows.append(f'  {guard["form"]} {guard["branch"]} ({guard["expression"]})')
        for gap in r["gaps"]:
            site = gap["site"]
            rows.append(f'  {gap["reason"]} · {gap["subject"]}  {site["path"]}:{site["line"]}:{site["column"]}')
        rows.extend(r["limits"])
        if r["alternative_shortest"]:
            rows.append("Several shortest function routes exist.")
        rows.append("Named source applications may index values or follow runtime bindings. A missing path leaves runtime effects open.")
        print(safe_text("\n".join(rows)))


def add_commands(sub):
    command_parser = sub.add_parser("call-path", help="Find one shortest directed path between two source definitions.")
    command_parser.add_argument("origin")
    command_parser.add_argument("destination")
    command_parser.add_argument("--from-file")
    command_parser.add_argument("--to-file")
    command_parser.add_argument("--process")
    command_parser.add_argument("--depth", type=int, default=6)
    command_parser.add_argument("--visits", type=int, default=MAX_VISITS)
    command_parser.add_argument("--format", choices=("text","json"), default="text")
    command_parser.add_argument("--repo", type=Path, default=Path("."))
    command_parser.add_argument("--ref", default="HEAD")
    command_parser.set_defaults(action=command)
