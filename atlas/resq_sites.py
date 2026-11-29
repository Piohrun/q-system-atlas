"""Match resQ statement starts and branch outcomes to changed lines of committed q."""
from collections import defaultdict

from .evidence import _id, _path, _rows, _text
from .text_edits import source_lines


def integer(value, minimum, field):
    if type(value) is not int or value < minimum:
        raise ValueError(f"Invalid resQ coverage {field}.")
    return value


def collect(files, attributed, limitations, entered=None):
    """Read file-level site inventories once. Function entries repeat the same sites.

    `entered` receives the executions that ran a statement directly in a named
    function's body. That statement runs only inside a call of the function.
    """
    sites = {}
    unmatched = set(attributed)
    for file in _rows(files, "coverage files"):
        path = _path(_text(file.get("path"), "coverage file path"))
        if path is None:
            limitations.add("Coverage site coordinates outside repository-relative files were withheld.")
            continue
        for kind, key in (("statement", "statementSites"), ("branch", "branches")):
            for row in _rows(file.get(key, []), key):
                site_id = _id(row.get("siteId"), "coverage site ID")
                identity = path, kind, site_id
                if identity in sites:
                    raise ValueError("A resQ coverage file contains a repeated site ID.")
                eligible, instrumented = row.get("eligible"), row.get("instrumented")
                if type(eligible) is not bool or type(instrumented) is not bool or (instrumented and not eligible):
                    raise ValueError("Invalid resQ coverage site instrumentation flags.")
                site = dict(site_id=site_id, kind=kind, path=path, function=_text(row.get("function"), "site function"),
                            # resQ stores byte offsets from the start of a line; Atlas columns start at one.
                            line=integer(row.get("line"), 0, "line"), column=1 + integer(row.get("column"), 0, "column"),
                            instrumented=instrumented, outcomes=[])
                if not instrumented:
                    site["reason"] = _text(row.get("fallbackReason", ""), "instrumentation fallback")
                edges = _rows(row.get("edges"), "branch edges") if kind == "branch" else [row]
                indices = set()
                for edge in edges:
                    index = integer(edge.get("index"), 0, "edge index") if kind == "branch" else -1
                    if index in indices:
                        raise ValueError("A resQ branch contains a repeated edge index.")
                    indices.add(index)
                    label = _id(edge.get("label"), "branch outcome") if kind == "branch" else "statement"
                    if kind == "branch" and (index not in (0, 1) or label != ("true", "false")[index]):
                        raise ValueError("Unexpected resQ branch outcome label or index.")
                    hits = integer(edge.get("hits"), 0, "hits")
                    metric_key = (path, kind, site_id, index)
                    unmatched.discard(metric_key)
                    per_test = attributed.get(metric_key, {})
                    if (hits and not instrumented) or any(count > hits for count in per_test.values()):
                        raise ValueError("Inconsistent resQ site instrumentation and hit counts.")
                    site["outcomes"].append(dict(label=label, hits=hits, test_ids=sorted(per_test)))
                    if (entered is not None and kind == "statement" and per_test and site["function"]
                            and row.get("lambdaDepth") == 0 and row.get("anonymous") is False):
                        entered.setdefault((path, site["function"]), set()).update(per_test)
                if kind == "branch" and indices != {0, 1}:
                    raise ValueError("A resQ branch requires true and false outcomes.")
                sites[identity] = site
    if unmatched:
        limitations.add("Some positive resQ context metrics have no matching site in the file inventory.")
    return sorted(sites.values(), key=lambda s: (s["path"], s["line"], s["column"], s["kind"], s["site_id"]))


def attach(changes, evidence):
    for side in ("base", "head"):
        run = evidence.get(side) or {}
        if run.get("revision_binding") not in {"ci-commit", "resq-commit"}:
            continue
        by_owner = defaultdict(list)
        for site in run.get("coverage_sites", ()):
            by_owner[site["path"], site["function"]].append(site)
        for change in changes:
            definition = change.get(side)
            edits = change["source_edits"]
            if (not definition or edits["coarse"] or definition.get("reassigned_in_file")
                    or definition.get("conditionally_reassigned")):
                continue
            records = by_owner.get((change["path"], change["name"]), ())
            if not records:
                continue
            lines = source_lines(definition)
            changed = {line for pair in edits["regions"] if side in pair
                       for line in range(pair[side]["line"], pair[side]["end_line"] + 1)}
            result = []
            for site in records:
                line, column = site["line"], site["column"]
                offset = line - definition["line"]
                if line not in changed or not 0 <= offset < len(lines):
                    continue
                first = definition.get("column", 1) if offset == 0 else 1
                if first <= column < first + len(lines[offset].encode("utf-8")):
                    result.append(site)
            if result:
                change.setdefault("changed_line_coverage", {})[side] = result


def annotations(change, side):
    from .render import _h
    by_line = defaultdict(list)
    for site in change.get("changed_line_coverage", {}).get(side, ()):
        if site["instrumented"]:
            readings = []
            for outcome in site["outcomes"]:
                amount = outcome["hits"]
                label = outcome["label"] if site["kind"] == "statement" else f'branch {outcome["label"]}'
                readings.append(f'{label} · {amount} hit' + ('' if amount == 1 else 's'))
            summary = ", ".join(readings)
        else:
            summary = f'{site["kind"]} · unmeasured ({site["reason"] or "no probe"})'
        by_line[site["line"]].append(f'<small class="resq-site" title="{_h(site["site_id"])}">'
                                     f' · resQ col {site["column"]} · {_h(summary)}</small>')
    return by_line
