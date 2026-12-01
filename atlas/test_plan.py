"""Join changed q bindings to test choices, retaining the side and origin of each link."""
from collections import defaultdict

from .evidence import revision_binding_kind
from .impact import scopes

SIDES = ("base", "head")
MAX_FILE_CHARS = 8000
MAX_SOURCE_CHARS = 160000


class RunIndex:
    def __init__(self, snapshot, run):
        self.snapshot = snapshot
        self.run = run
        self.binding = revision_binding_kind(run)
        self.commit_bound = self.binding in {"resq-commit", "ci-commit", "legacy"}
        self.tests = {t["id"]: t for t in (run or {}).get("tests", [])}
        self.by_path = defaultdict(set)
        self.by_name = defaultdict(set)
        self.executions = defaultdict(set)
        self.used = set()
        for test in self.tests.values():
            self.executions[test["id"]].add(test["id"])
            if test.get("test_id"):
                self.executions[test["test_id"]].add(test["id"])
            for name in test.get("functions", []):
                paths = test.get("locations", {}).get(name, [])
                if not paths:
                    self.by_name[name].add(test["id"])
                for path in paths:
                    self.by_path[path, name].add(test["id"])

    def declarations(self, definition):
        catalog = self.snapshot.config.get("catalog", {})
        result = defaultdict(list)
        for label in definition["capabilities"]:
            for test_id in catalog.get(label, {}).get("tests", []):
                result[test_id].append(label)
        return [{"id": k, "capabilities": sorted(set(result[k])), "executions": sorted(self.executions.get(k, ()))}
                for k in sorted(result)]

    def sources(self, tests):
        """A report may name a test DSL file whose source is readable even if its function parsing failed."""
        files = {}
        budget = MAX_SOURCE_CHARS
        for path in sorted({t["file"] for t in tests if t.get("file")}):
            lines = self.snapshot.source_lines.get(path)
            if lines is None or not any(lines) or any("\0" in line for line in lines):
                files[path] = {"state": "unavailable"}
                continue
            text = "\n".join(lines)
            excerpt = text[:min(budget, MAX_FILE_CHARS)]
            budget -= len(excerpt)
            files[path] = dict(state="excerpt" if len(excerpt) < len(text) else "complete",
                               source=excerpt, sha256=self.snapshot.hashes[path])
        return files

    def result(self):
        tests = []
        for test_id in sorted(self.used):
            t = self.tests.get(test_id, {})
            entry = dict(id=test_id, label=t.get("label"), status=t.get("status"), file=t.get("file"))
            for key in ("failure_details", "error_detail", "skip_reason"):
                if t.get(key):
                    entry[key] = t[key]
            tests.append(entry)
        return dict(revision=self.snapshot.revision, binding=(self.run or {}).get("binding"),
                    revision_binding=self.binding, run_id=(self.run or {}).get("run_id"),
                    limitations=list((self.run or {}).get("limitations", [])),
                    diagnostics=list((self.run or {}).get("diagnostics", [])),
                    tests=tests, files=self.sources(tests))


def related_sites(group, definition, callers, index):
    """Use the impact walk's process/file scopes; deep callers exist on sides examined by that walk."""
    if definition.get("ambiguous"):
        return [], []
    key = definition["path"], definition["name"]
    snapshot = index.snapshot
    eligible = set(scopes(key[0], definition["processes"]))
    sites = []
    for caller in callers.get(key, []):
        target_key = caller["path"], caller["name"]
        related = snapshot.definitions[target_key]
        if target_key == key or not index.by_path.get(target_key) or related.get("ambiguous"):
            continue
        for scope_kind, scope in sorted(eligible.intersection(scopes(related["path"], related["processes"]))):
            sites.append(dict(kind="caller", path=caller["path"], name=caller["name"], line=caller["line"],
                              scope=scope, scope_kind=scope_kind))
    for caller in group.get("indirect_callers", []):
        step = caller["chain"][-1]
        sites.append(dict(kind="indirect-caller", name=caller["name"], path=caller["path"], line=step["line"],
                          scope=caller["scope"], scope_kind=caller["scope_kind"], chain=caller["chain"]))
    for reader in group.get("consumers", []):
        sites.append(dict(kind="consumer", name=reader["name"], path=reader["path"], line=reader["line"],
                          scope=reader["scope"], scope_kind=reader["scope_kind"], role=reader["role"],
                          dataset=reader["write"]["dataset"], field=reader["write"]["field"],
                          write_path=reader["write"]["path"], write_line=reader["write"]["line"],
                          reader_dataset=reader["reader_dataset"], invocation_namespace=reader["invocation_namespace"]))
    result, unchecked = [], []
    for site in sites:
        related_key = site["path"], site["name"]
        related = snapshot.definitions.get(related_key)
        tests = (sorted(index.by_path.get(related_key, ()))
                 if related and not related["ambiguous"] and index.commit_bound else [])
        if tests:
            result.append(dict(site, tests=tests))
            index.used.update(tests)
        elif site["kind"] == "consumer":
            unchecked.append(site)
    return result, unchecked


def side_plan(index, change, side, group, callers):
    path, name = change["path"], change["name"]
    key = path, name
    definition = change[side]
    direct, unresolved, declared, related, unchecked, limits = [], [], [], [], [], []
    assignment = change.get("runtime_bindings", {}).get(side, [])
    line = definition["line"] if definition else assignment[0]["line"] if assignment else None
    location_hits = sorted(index.by_path.get(key, ()))
    name_hits = sorted(index.by_name.get(name, ()))
    if definition is None:
        unknown = path in index.snapshot.unavailable or key in index.snapshot.duplicates or bool(assignment)
        state = "source-unresolved" if unknown or location_hits else "absent"
        if unknown:
            limits.append("The source could not identify a single callable body at this path.")
        if location_hits:
            unresolved.extend(dict(id=t, reason="No matching source definition at the reported file and name.") for t in location_hits)
    else:
        declared = index.declarations(definition)
        if definition.get("reassigned_in_file") or definition.get("conditionally_reassigned"):
            limits.append("Another assignment in this file can replace the same binding.")
            unresolved.extend(dict(id=t, reason="The reported file and name cannot select this body.") for t in location_hits)
        elif location_hits and not index.commit_bound:
            unresolved.extend(dict(id=t, reason="The recorded hit cannot be bound to this committed source.")
                              for t in location_hits)
        else:
            direct = location_hits
        state = "reported-hit" if direct else "ambiguous" if definition.get("ambiguous") else "no-attributed-hit"
        if not index.run and state == "no-attributed-hit":
            state = "no-run"
        if definition.get("ambiguous") and not definition.get("reassigned_in_file") and not definition.get("conditionally_reassigned"):
            limits.append("Multiple definitions share this name. Only file-specific hits can select it.")
        if index.run and not index.run.get("tests") and not direct:
            limits.append("The attached run contains no reported tests.")
        if change["status"] != "uncertain" and change.get("basis") != "Layout or comments changed":
            related, unchecked = related_sites(group, definition, callers, index)
        if name_hits:
            unresolved.extend(dict(id=t, reason="The function hit supplies no source file.") for t in name_hits)
        if unresolved and state == "no-attributed-hit":
            state = "unverified-hit"
    index.used.update(direct)
    index.used.update(t["id"] for t in unresolved)
    for d in declared:
        index.used.update(d["executions"] or [d["id"]])
    return dict(line=line, state=state, direct=direct, declarations=declared, related=related,
                consumers_without_attribution=unchecked,
                unresolved_hits=unresolved, limitations=limits + list(group.get("limitations", [])))


def build_test_plan(changes, base, head, evidence, impact, callers=None):
    """Revision-bound test suggestions; a hit demonstrates function entry and leaves the assertion open."""
    from .review import callers_by_definition

    snaps = {"base": base, "head": head}
    runs = {side: RunIndex(snap, evidence.get(side)) for side, snap in snaps.items()}
    if callers is None:
        callers = {side: callers_by_definition(snap, side) for side, snap in snaps.items()}
    groups = {(g["side"], g["path"], g["name"]): g for g in impact["groups"]}
    rows = []
    for i, change in enumerate(changes):
        path, name = change["path"], change["name"]
        row = dict(change_index=i, path=path, name=name, change=change["status"])
        for side in SIDES:
            group = groups.get((side, path, name)) or groups.get(("comparison", path, name), {})
            row[side] = side_plan(runs[side], change, side, group, callers[side])
        rows.append(row)
    return dict(schema_version=1, bindings=rows, runs={s: run.result() for s, run in runs.items()},
                limitations=list(impact["limitations"]))
