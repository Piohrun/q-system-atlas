"""Compare source facts and join versioned, independently supplied observations."""
from collections import Counter, defaultdict
import json

from .index import APPLICATION_KINDS, candidate_definitions, facts_with_application_gaps
from .repository import AtlasError
from .query_compare import query_changes
from .startup import startup_changes
from .comparison import captured_projection, move_candidates, resolution_diff, scenario_diff, source_basis, verdict_diff


def difference(facts, other):
    """Preserve repeated sites but ignore locations that merely shifted between revisions."""
    def identity(fact):
        disk = fact.get("file_operand", {})
        return fact["kind"], fact["target"], disk.get("operation"), disk.get("input_form")
    counts = Counter(identity(f) for f in other)
    result = []
    for fact in facts:
        key = identity(fact)
        if counts[key]:
            counts[key] -= 1
        else:
            result.append(fact)
    return result


def callers_by_definition(snapshot, side):
    possible = defaultdict(list)
    for caller in snapshot.definitions.values():
        for fact in caller["facts"]:
            if fact["kind"] not in APPLICATION_KINDS:
                continue
            for callee in candidate_definitions(snapshot, caller, fact["target"]):
                possible[(callee["path"], callee["name"])].append(
                    {"name": caller["name"], "path": caller["path"], "line": fact["line"], "side": side})
    return possible


TABLE_FACTS = {"read-table-binding", "read-table-name", "write-table-by-name", "read-column-name", "write-column-by-name",
               "filter-column-name", "group-column-name", "index-table-binding", "version-dependent-join-write", "dotted-column-candidate"}


def table_sites(snapshot, side):
    tables = defaultdict(list)
    for d in snapshot.definitions.values():
        for fact in d["facts"]:
            if fact["kind"] not in TABLE_FACTS:
                continue
            target = fact["target"]
            table = target.rsplit(".", 1)[0] if "-column-" in fact["kind"] else target
            tables[table].append(dict(fact, side=side, name=d["name"], path=d["path"], processes=d["processes"]))
    return tables


def unresolved_sites(snapshot, side):
    from .guarded import grouped
    sites = []
    for d in snapshot.definitions.values():
        loc = dict(side=side, name=d["name"], path=d["path"])
        sites.extend(dict(f, **loc) for f in facts_with_application_gaps(d) if f["kind"].startswith("unresolved-"))
        for arg in d.get("construction_inputs", []):
            sites.extend(dict(f, phase=arg["phase"], **loc) for f in arg["facts"] if f["kind"].startswith("unresolved-"))
    from .startup_facts import sites as startup_sites
    sites.extend(dict(f, side=side, name=f.get("view", "<top level>"), path=path, phase=f.get("phase", "startup"))
                 for path, f in startup_sites(snapshot) if f["kind"].startswith("unresolved-"))
    for (path, name), rows in sorted(grouped(snapshot).items()):
        for row in rows:
            loc = dict(side=side, path=path, name=name, guards=row["guards"])
            sites.append(dict(loc, kind="unresolved-conditional-binding", target=name, line=row["line"], column=row["column"]))
            sites.extend(dict(f, **loc) for f in row["facts"] if f["kind"].startswith("unresolved-"))
    return sites


def observations(filename, snapshot, *, receipts=None):
    if filename is None:
        return {}
    from .evidence import artifact_receipt
    raw = filename.read_bytes()
    doc = json.loads(raw)
    if receipts is not None:
        receipts["state"] = artifact_receipt(raw)
    if not isinstance(doc, dict) or type(doc.get("schema_version")) is not int or doc["schema_version"] != 1 or not isinstance(doc.get("observations"), list):
        raise AtlasError("Observation file requires schema_version 1 and an observations array")
    if "revision" in doc and doc["revision"] != snapshot.revision:
        raise AtlasError("State capture revision differs from the selected Git revision")
    from .scenarios import CapturedReadings
    result = CapturedReadings()
    for row in doc["observations"]:
        fields = ("path", "function", "scenario", "source_sha256")
        if not isinstance(row, dict) or not all(isinstance(row.get(f), str) and row[f] for f in fields):
            raise AtlasError("Observation requires path, function, scenario and source_sha256 strings")
        path, name, scenario = (row[f] for f in fields[:3])
        if snapshot.hashes.get(path) != row["source_sha256"]:
            raise AtlasError(f"Observation source digest differs from {snapshot.revision[:12]}:{path}")
        if (path, name) not in snapshot.definitions:
            raise AtlasError(f"Observation function is unavailable at {path}: {name}")
        values = row.get("values")
        if not isinstance(values, dict) or not values or not all(isinstance(k, str) and k for k in values):
            raise AtlasError("Observation values must be a nonempty object with named measurements")
        json.dumps(values, allow_nan=False)
        key = path, name, scenario
        if key in result:
            raise AtlasError(f"Duplicate observations for {name} in {scenario}")
        if "input_sha256" in row:
            from .runtime import DIGEST
            digest = row["input_sha256"]
            if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
                raise AtlasError("State input_sha256 must be a lowercase SHA-256 digest")
            result.input_digests[key] = digest
        result[key] = values
    return result


def compare(base, head, evidence, states):
    changes, changed_files = [], []
    diagnostics = [dict(d, side=side) for side, snap in (("base", base), ("head", head)) for d in snap.diagnostics]
    for path in sorted(base.blobs.keys() | head.blobs.keys()):
        if base.blobs.get(path) == head.blobs.get(path):
            continue
        status = "modified" if path in base.blobs and path in head.blobs else ("added" if path in head.blobs else "removed")
        changed_files.append(dict(path=path, status=status))
        if path in base.unavailable or path in head.unavailable:
            continue
        before, after = base.top_level.get(path, []), head.top_level.get(path, [])
        if [s["text"] for s in before] != [s["text"] for s in after]:
            at = 0
            while at < min(len(before), len(after)) and before[at]["text"] == after[at]["text"]:
                at += 1
            side, rows = ("head", after) if at < len(after) else ("base", before)
            diagnostics.append(dict(side=side, path=path, line=rows[at]["line"],
                                    message="Top-level q code changed. Its effects require source review."))
    callers = {"base": callers_by_definition(base, "base"), "head": callers_by_definition(head, "head")}
    for key in sorted(base.definitions.keys() | head.definitions.keys(), key=lambda pair: (pair[1], pair[0])):
        path, name = key
        a, b = base.definitions.get(key), head.definitions.get(key)
        uncertain = (a is None and (path in base.unavailable or key in base.duplicates) or
                     b is None and (path in head.unavailable or key in head.duplicates))
        bindings = {}
        for side, definition, snap in (("base", a, base), ("head", b, head)):
            if definition is None and key in snap.runtime_bindings:
                bindings[side] = snap.runtime_bindings[key]
        uncertain = uncertain or bool(bindings)
        if uncertain:
            status = "uncertain"
        elif a is None:
            status = "added"
        elif b is None:
            status = "removed"
        else:
            # Include context/semantic changes when unchanged lambda text resolves differently.
            same_facts = not difference(a["facts"], b["facts"]) and not difference(b["facts"], a["facts"])
            if (same_facts and captured_projection(a) == captured_projection(b)
                    and all(a[k] == b[k] for k in ("digest", "capabilities", "processes", "ambiguous"))):
                continue
            status = "modified"
        af, bf = (a["facts"] if a else []), (b["facts"] if b else [])
        preferred = b or a
        changes.append(dict(name=name, path=path, status=status, base=a, head=b, runtime_bindings=bindings,
                            added=[] if uncertain else difference(bf, af),
                            removed=[] if uncertain else difference(af, bf),
                            callers=callers["head" if b else "base"].get(key, []),
                            capabilities=preferred["capabilities"], processes=preferred["processes"]))
    bt, ht = table_sites(base, "base"), table_sites(head, "head")
    tables = [dict(name=name, sites=bt.get(name, []) + ht.get(name, [])) for name in sorted(bt.keys() | ht.keys())]
    from .return_keys import compare_fields, evidence_lines as return_key_lines
    from .amend import declaration_changes as amend_changes
    amend_declarations = amend_changes(base, head)
    sites = {(r["side"], r["path"], r["line"]) for r in diagnostics}
    for row in amend_declarations:
        for side in ("base", "head"):
            sites.add((side, row["path"], row[side]["line"]))
            if col := row[side]["declaration"]:
                sites.add((side, row["path"], col["line"]))
    for change in changes:
        for side in ("base", "head"):
            for amend in (change.get(side) or {}).get("amend_sites", []):
                if col := amend.get("field_candidate", {}).get("declaration"):
                    sites.add((side, change["path"], col["line"]))
            for _, points in return_key_lines(change[side]):
                sites.update((side, p["path"], p["line"]) for p in points
                             if (p["path"], p["name"]) != (change["path"], change["name"]))
    sites.update((c["side"], c["path"], c["line"]) for d in changes for c in d["callers"])
    sites.update((s["side"], s["path"], s["line"]) for t in tables for s in t["sites"])
    unresolved = unresolved_sites(head, "head")
    sites.update((s["side"], s["path"], s["line"]) for s in unresolved)
    excerpts = []
    for side, path, line in sorted(sites):
        lines = (head if side == "head" else base).source_lines.get(path, [])
        if 0 < line <= len(lines):
            excerpts.append(dict(side=side, path=path, line=line, source=lines[line - 1]))
    from .schema_analysis import compare_shapes, inventory as schema_inventory
    from .scenarios import pair_scenarios, scenario_support
    observed = pair_scenarios(states)
    from .text_edits import function_edits
    for change in changes:
        edits = function_edits(change["base"], change["head"])
        for side, snap in (("base", base), ("head", head)):
            if change[side]:
                edits[side + "_blob"] = snap.blobs.get(change[side]["path"])
        change["source_edits"] = edits
        if fields := compare_fields(change["base"], change["head"]):
            change["return_key_changes"] = fields
        change["basis"] = ("Binding assigned at runtime. Its callable value is unresolved." if change["runtime_bindings"]
                           else source_basis(change["status"], change["base"], change["head"], change["added"], change["removed"]))
    from .resq_sites import attach as attach_site_coverage
    attach_site_coverage(changes, evidence)
    from .guide_changes import changes as guide_changes
    from .clone_changes import compare as clone_changes
    clone_delta = clone_changes(base, head, evidence)
    if clone_delta:
        references = defaultdict(list)
        for i, group in enumerate(clone_delta["groups"]):
            for site in group["members"]:
                references[site["path"],site["name"]].append(dict(group=i, label=group["change"]))
        for change in changes:
            if related := references.get((change["path"], change["name"])):
                change["matching_source"] = related
    from .timers import changes as timer_changes
    from .deployment import deployment_changes
    from .guarded import changes as guarded_changes
    from .impact import impact_summary
    from .test_plan import build_test_plan
    impact = impact_summary(changes, base, head)
    from .index import source_coverage
    return dict(schema_version=1, base=base.revision, head=head.revision, analyzer=head.analyzer,
                source_coverage=dict(base=source_coverage(base), head=source_coverage(head)),
                partial_sources=dict(base=base.partial_sources, head=head.partial_sources),
                amend_declaration_changes=amend_declarations, guarded_changes=guarded_changes(base, head), guide_changes=guide_changes(base, head),
                **({"clone_changes": clone_delta} if clone_delta is not None else {}),
                impact=impact, test_plan=build_test_plan(changes, base, head, evidence, impact, callers=callers),
                startup_changes=startup_changes(base, head, changed_files), timer_changes=timer_changes(base, head, changed_files),
                query_changes=query_changes(base, head), resolution_changes=resolution_diff(base, head), source_moves=move_candidates(changes),
                deployment_changes=deployment_changes(base, head), verdict_changes=verdict_diff(evidence),
                schema_changes=compare_shapes(schema_inventory(base), schema_inventory(head)),
                measurement_changes=scenario_diff(observed), scenario_support=scenario_support(observed),
                files=dict(base=len(base.blobs), head=len(head.blobs)), changed_files=changed_files,
                changes=changes, tables=tables, observations=observed, evidence=evidence, source_sites=excerpts, unresolved_sites=unresolved,
                diagnostics=sorted(diagnostics, key=lambda d: (d["side"], d["path"], d["line"], d["message"])))
