"""Describe observable differences, keeping syntactic and measured evidence separate."""
import json


def captured_projection(definition):
    projection = definition.get("projection") or {}
    if projection.get("target"):
        return {"target": projection["target"], "namespace": projection["target_namespace"],
                "syntax_sha256": projection["target_syntax_sha256"]}
    return None


def source_basis(status, before, after, added, removed):
    if status != "modified":
        return {"uncertain":"Source incomplete", "added":"Definition introduced", "removed":"Definition removed"}[status]
    if before["digest"] == after["digest"]:
        if captured_projection(before) != captured_projection(after):
            return "The projection captures a different source implementation"
        return "Source binding or declared context changed"
    if before.get("shape_digest") and before["shape_digest"] == after.get("shape_digest"):
        if added or removed or any(before.get(k) != after.get(k) for k in ("capabilities", "processes", "ambiguous")):
            return "Same syntax with different source resolution or declared context"
        return "Layout or comments changed"
    return "q syntax and recognized effects changed" if added or removed else "q syntax changed"


def verdict_diff(evidence):
    if not evidence.get("base") or not evidence.get("head"):
        return []
    before, after = [{t["id"]: t for t in evidence[side]["tests"]} for side in ("base", "head")]
    result = []
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        old, new = a and a["status"], b and b["status"]
        if old != new:
            result.append(dict(id=key, label=(b or a)["label"], base=old, head=new))
    return result


def scenario_diff(observations):
    changed = []
    for obs in observations:
        if obs.get("pairing") == "input identity mismatch":
            continue
        a, b = obs["base"] or {}, obs["head"] or {}
        for measurement in sorted(a.keys() | b.keys()):
            if measurement not in a or measurement not in b:
                status = "observed on one side"
            elif json.dumps(a[measurement], sort_keys=True) == json.dumps(b[measurement], sort_keys=True):
                continue
            else:
                status = "different captured values"
            changed.append(dict(name=obs["name"], path=obs["path"], scenario=obs["scenario"],
                                measurement=measurement, status=status, base_present=measurement in a,
                                head_present=measurement in b, base=a.get(measurement), head=b.get(measurement)))
    return changed


def move_candidates(changes):
    """Suggest unique path changes with an identical qualified binding and syntax tree."""
    left, right = {}, {}
    for change in changes:
        if change["status"] in {"added", "removed"}:
            d = change["head"] or change["base"]
            if d.get("shape_digest") and not d["ambiguous"]:
                key = (d["name"], d["shape_digest"])
                (left if change["status"] == "removed" else right).setdefault(key, []).append(d)
    rows = []
    for key in sorted(left.keys() & right.keys()):
        if len(left[key]) == len(right[key]) == 1:
            a, b = left[key][0], right[key][0]
            rows.append(dict(name=a["name"], base_path=a["path"], head_path=b["path"], shape_digest=key[1]))
    return rows


def resolution_diff(base, head):
    """Isolate caller-site changes caused by edits elsewhere in the Git tree."""
    from .index import APPLICATION_KINDS, candidate_definitions

    def bindings(snap, caller):
        sites = {}
        for fact in caller["facts"]:
            if fact["kind"] in APPLICATION_KINDS:
                sites.setdefault(fact["target"], []).append({"line": fact["line"], "column": fact["column"]})
        gaps = {f["target"]: f["kind"] for f in caller.get("application_gaps", [])}
        return {name: dict(candidates=sorted(d["path"] for d in candidate_definitions(snap, caller, name)),
                           gap=gaps.get(name), sites=locations) for name, locations in sites.items()}

    rows = []
    for key in sorted(base.definitions.keys() & head.definitions.keys()):
        old, new = base.definitions[key], head.definitions[key]
        if old["digest"] != new["digest"] or old["ambiguous"] or new["ambiguous"]:
            continue
        left, right = bindings(base, old), bindings(head, new)
        for target in sorted(left.keys() | right.keys()):
            a, b = left.get(target), right.get(target)
            if a and b and (a["candidates"], a["gap"]) == (b["candidates"], b["gap"]):
                continue
            rows.append(dict(caller=key[1], path=key[0], target=target, base=a, head=b))
    return rows
