"""Review resQ mutation and performance evidence without running the test framework."""
from collections import Counter, defaultdict
from html import escape
from pathlib import Path
import json
import math

from .evidence import _display, _id, _object, _path, _rows, _text, artifact_receipt
from .repository import AtlasError
from .deployment_receipt import _hex


OUTCOMES = {"killed", "timeout", "survived", "uncovered", "unloaded", "unmatched", "unapplied", "error"}


def _nat(value, field, minimum=0):
    if type(value) is not int or value < minimum:
        raise AtlasError(f"{field} needs an integer of at least {minimum}.")
    return value


def benchmark_analysis(value):
    analysis = _object(value, "benchmarkAnalysis")
    if analysis.get("enabled") is False:
        return None
    if (analysis.get("kind") != "resq-benchmark-analysis" or type(analysis.get("schemaVersion")) is not int
            or analysis["schemaVersion"] != 1 or analysis.get("enabled") is not True):
        raise AtlasError("Expected an enabled resq-benchmark-analysis version 1.")
    method = _object(analysis.get("method"), "benchmark method")
    gate = _object(analysis.get("gate"), "benchmark gate")
    if any(type(gate.get(field)) is not bool for field in ("enabled", "passed", "deferred")):
        raise AtlasError("Benchmark gate needs boolean enabled, passed and deferred.")
    reasons = gate.get("reasons")
    if not isinstance(reasons, list) or not all(isinstance(reason, str) for reason in reasons):
        raise AtlasError("Benchmark gate reasons must be text.")
    rows = {}
    for entry in _rows(analysis.get("comparisons"), "benchmark comparisons"):
        bid = _id(entry.get("benchmarkId"), "benchmarkId")
        if bid in rows:
            raise AtlasError("Duplicate resQ benchmarkId.")
        row = {field: _text(entry.get(field), field) for field in
               ("suite", "description", "unit", "classification", "reason", "testId")}
        row["path"] = _path(_text(entry.get("file"), "benchmark file"))
        if row["classification"] not in {"regressed", "improved", "stable", "inconclusive"}:
            raise AtlasError("Unknown resQ benchmark classification.")
        for field in ("comparable", "workloadMatch", "environmentMatch", "environmentAccepted"):
            if type(entry.get(field)) is not bool:
                raise AtlasError(f"Benchmark {field} must be boolean.")
            row[field] = entry[field]
        for field in ("baselineRuns", "currentRuns"):
            row[field] = _nat(entry.get(field), field)
        for field in ("baselineMedian", "currentMedian", "adjustedPValue", "relativeChangePercent", "practicalEffectPercent"):
            number = entry.get(field)
            if number is not None and (type(number) not in (int, float) or not math.isfinite(number)):
                raise AtlasError(f"Benchmark {field} must be finite or null.")
            row[field] = number
        rows[bid] = dict(row, id=bid)
    return dict(baseline_path=_text(analysis.get("baselinePath"), "benchmark baseline path"),
                baseline_status=_text(analysis.get("baselineStatus"), "benchmark baseline status"),
                method=_text(method.get("name"), "benchmark method name"),
                correction=_text(method.get("multipleComparison"), "benchmark correction"),
                gate={key: gate[key] for key in ("enabled", "passed", "deferred", "reasons")},
                comparisons=sorted(rows.values(), key=lambda row: (row["classification"] != "regressed", row["id"])))


def _mutation_receipt(receipt_path, run, snapshot):
    if receipt_path is None:
        return {}
    raw = Path(receipt_path).read_bytes()
    receipt = _object(json.loads(raw), "mutation receipt")
    if (type(receipt.get("schema_version")) is not int or receipt["schema_version"] != 1
            or receipt.get("kind") != "atlas-resq-mutation-receipt" or receipt.get("revision") != snapshot.revision
            or receipt.get("report_sha256") != run["artifact"]["sha256"] or receipt.get("clean_checkout") is not True):
        raise AtlasError("The mutation receipt must identify the supplied report, clean checkout and full review revision.")
    sources = _object(receipt.get("sources"), "mutation receipt sources")
    for path, digest in sources.items():
        if _path(path) != path or not _hex(digest, (64,)) or snapshot.hashes.get(path) != digest:
            raise AtlasError(f"Mutation receipt source does not match the reviewed Git blob: {path!r}")
    run["source_receipt"] = artifact_receipt(raw)
    return sources


def _located(run, path):
    """Name a path the report wrote relative to the directory resQ ran in as a repository path."""
    prefix = run.get("working_directory")
    return f"{prefix}/{path}" if prefix and path else path


def _run_directory(doc, run, snapshot):
    """A mutation run in a subdirectory of the repository names its files from that directory."""
    from .evidence import working_directory
    reported = set()
    sources = doc.get("sources")
    if isinstance(sources, dict):
        reported.update(path for path in sources if _path(path) == path)
    for key in ("mutants", "testFiles"):
        rows = doc.get(key)
        for row in rows if isinstance(rows, list) else ():
            if isinstance(row, dict) and isinstance(row.get("file"), str) and _path(row["file"]):
                reported.add(_path(row["file"]))
    vcs = doc.get("vcs")
    declared = vcs.get("pathBase") if isinstance(vcs, dict) and vcs.get("status") == "ok" else None
    prefix, note = working_directory(reported, set(snapshot.blobs), declared=declared)
    if prefix:
        run["working_directory"] = prefix
    if note:
        run["path_note"] = note


def _recorded_provenance(doc, run, snapshot):
    """Check the commit and source digests resQ records before it runs a mutant.

    A report from an older resQ has neither field and stays caller-assigned.
    A recorded commit other than the reviewed one is the wrong artifact for
    this revision. A dirty tree or a differing file leaves survivors unlinked.
    """
    if "vcs" not in doc:
        return {}
    vcs = _object(doc["vcs"], "mutation report vcs")
    sha = _text(vcs.get("sha", ""), "mutation report vcs.sha")
    if vcs.get("status") != "ok" or not sha:
        return {}
    if sha.lower() != snapshot.revision.lower():
        raise AtlasError(f"The mutation report records commit {_display(sha)[:64]}. "
                         f"This side of the review is {snapshot.revision}.")
    if type(vcs.get("dirty")) is not bool:
        raise AtlasError("The mutation report's dirty-tree indicator must be boolean.")
    if vcs["dirty"]:
        run["binding"] = "dirty"
        return {}
    run["binding"] = "resq-commit"
    verified, differing = {}, []
    for path, digest in _object(doc.get("sources", {}), "mutation report sources").items():
        located = _located(run, path) if _path(path) == path else None
        if located and _hex(digest, (64,)) and snapshot.hashes.get(located) == digest:
            verified[located] = digest
        else:
            differing.append(_display(path)[:240])
    if differing:
        run["source_mismatches"] = sorted(differing)
    return verified


def mutations(path, receipt_path, snapshot, changes, side):
    raw = Path(path).read_bytes()
    doc = _object(json.loads(raw), "mutation report")
    if (doc.get("kind") != "resq-mutation-report" or type(doc.get("schemaVersion")) is not int
            or doc["schemaVersion"] != 1 or doc.get("framework", "resQ") != "resQ"):
        raise AtlasError("Expected a resq-mutation-report version 1.")
    changed = {(row["path"], row["name"]): i for i, row in enumerate(changes) if row.get(side)}
    run = dict(artifact=artifact_receipt(raw), revision=snapshot.revision, binding="user-assigned",
               counts={}, rows=[], filesystem_changes=[])
    _run_directory(doc, run, snapshot)
    inventory = _recorded_provenance(doc, run, snapshot)
    if receipt_path is not None:
        # A CI receipt remains the stricter, independent statement about a clean checkout.
        inventory = {**inventory, **_mutation_receipt(receipt_path, run, snapshot)}
        run["binding"] = "receipt"
    for record in _rows(doc.get("filesChanged", []), "mutation filesChanged"):
        file = _path(_text(record.get("path"), "mutation changed file"))
        if file:
            run["filesystem_changes"].append(dict(path=file, change=_id(record.get("change"), "mutation file change")))
    seen = set()
    counts = Counter()
    for entry in _rows(doc.get("mutants"), "mutants"):
        ident = _nat(entry.get("id"), "mutant ID")
        status = _id(entry.get("status"), "mutation outcome")
        if ident in seen or status not in OUTCOMES:
            raise AtlasError("Duplicate mutant ID or unknown mutation outcome.")
        counts[status] += 1
        seen.add(ident)
        if status != "survived":
            continue
        file = _located(run, _path(_text(entry.get("file"), "mutation file")))
        function = _id(entry.get("function"), "mutation function")
        line = _nat(entry.get("line"), "mutation line", 1)
        column = _nat(entry.get("column"), "mutation column", 1)
        row = dict(id=ident, path=file, function=function, line=line, column=column,
                   mutator=_id(entry.get("mutator"), "mutator"), description=_text(entry.get("description"), "mutation description"))
        definition = snapshot.definitions.get((file, function))
        lines = snapshot.source_lines.get(file, ())
        coordinate = (line, column)
        if (file in inventory and not run["filesystem_changes"] and not doc.get("filesChanged") and definition
                and not (definition.get("reassigned_in_file") or definition.get("conditionally_reassigned"))
                and (definition["line"], definition["column"]) <= coordinate
                < (definition["end_line"], definition["end_column"])
                and line <= len(lines) and column <= len(lines[line-1].encode("utf-8"))):
            row["source_verified"] = True
            if (file, function) in changed:
                row["change_index"] = changed[file, function]
        run["rows"].append(row)
    run["counts"] = dict(sorted(counts.items()))
    run["rows"].sort(key=lambda row: ("change_index" not in row, row["path"] or "", row["line"], row["column"], row["id"]))
    return run


def mutation_binding_note(run):
    note = _binding_note(run)
    return note + " " + run["path_note"] if run.get("path_note") else note


def _binding_note(run):
    # A review exported before the binding was recorded carries only the optional receipt.
    binding = run.get("binding") or ("receipt" if run.get("source_receipt") else "user-assigned")
    if binding == "dirty":
        return ("resQ recorded a tracked file that differed from the commit when the mutants were made. "
                "Survivors are listed without links to committed q.")
    if binding == "user-assigned":
        return ("Revision supplied by the caller. resQ records the commit and source digests in reports written "
                "inside a Git checkout by releases after 2.4.1; a source receipt serves an older report.")
    if run["filesystem_changes"]:
        return "resQ reported working-tree changes during mutation. Source attribution was withheld."
    basis = "the receipt" if binding == "receipt" else "the commit and source digests recorded by resQ"
    note = f"Atlas links survivors when {basis} and the source coordinates match the reviewed commit."
    if run.get("source_mismatches"):
        note += (f' {len(run["source_mismatches"])} recorded source digest(s) differ from the reviewed Git blob, '
                 "for example after a line-ending conversion at checkout. Survivors in those files stay unlinked.")
    return note


def mutation_cards(survivors, index):
    from .render import _h, _where
    rows = []
    for side, row in survivors[:40]:
        link = _where(index, side, row["path"], row["line"], row["column"], row["function"])
        rows.append(f'<li>{side.title()} · {link} · {_h(row["description"])} · mutant {row["id"]}</li>')
    extra = '<p>More survivors are listed in the review JSON.</p>' if len(survivors) > 40 else ""
    return '<ul>' + "".join(rows) + '</ul>' + extra


def benchmark_runs(review, side):
    for key in ("evidence", "benchmark_evidence"):
        run = review.get(key, {}).get(side)
        if run and run.get("benchmark_analysis"):
            yield run, key == "benchmark_evidence"


def benchmark_gate_status(gate):
    if gate["deferred"]:
        return "deferred"
    if not gate["enabled"]:
        return "disabled"
    return "passed" if gate["passed"] else "failed"


def render_quality(review):
    from .render import _h
    from .source_browser import citation
    sections = []
    for side in ("base", "head"):
        if run := review.get("mutation", {}).get(side):
            counts = " · ".join(f"{n} {status}" for status, n in run["counts"].items()) or "No mutants reported."
            note = mutation_binding_note(run)
            rows = []
            for row in run["rows"][:100]:
                path = row["path"]
                location = (_h(f'{path}:{row["line"]}:{row["column"]}') if path else "Path unavailable")
                if row.get("source_verified"):
                    location = citation(side, path, row["line"], f'{path}:{row["line"]}:{row["column"]}', column=row["column"])
                rows.append(f'<li>{location} · <code>{_h(row["function"])}</code> · {_h(row["description"])} · mutant {row["id"]}</li>')
            extra = (f'<p>Showing 100 of {len(run["rows"])} survivors. All are in the review JSON.</p>'
                     if len(run["rows"]) > 100 else "")
            sections.append(f'<h3>{side.title()} mutation results</h3><p>{_h(counts)}</p><p>{note}</p><ul>{"".join(rows)}</ul>{extra}')
        for run, separate in benchmark_runs(review, side):
            bench = run["benchmark_analysis"]
            gate = bench["gate"]
            title = "separate benchmark run" if separate else "performance verdicts"
            run_label = f'Run <code>{_h(run["run_id"])}</code>. ' if run.get("run_id") else ""
            sections.append(f'<h3>{side.title()} {title}</h3><p>{run_label}Revision binding · {_h(run["binding"])}. '
                            f'Compared with its configured baseline <code>{_h(bench["baseline_path"])}</code> '
                            f'({_h(bench["baseline_status"])}). Its gate was {benchmark_gate_status(gate)}. '
                            f'{_h(bench["method"])} with {_h(bench["correction"])} correction.</p>')
            if separate and run["limitations"]:
                sections.append(f'<p>{_h(" ".join(run["limitations"]))}</p>')
            if gate["reasons"]:
                sections.append(f'<p>Gate reasons · {_h(", ".join(gate["reasons"]))}</p>')
            rows = []
            for row in bench["comparisons"][:100]:
                effect = "unavailable" if row["relativeChangePercent"] is None else f'{row["relativeChangePercent"]:+.2f}%'
                p_value = "unavailable" if row["adjustedPValue"] is None else f'{row["adjustedPValue"]:.3g}'
                title = _h(row["suite"] + " / " + row["description"])
                context = _h(row["reason"] or ("Environment override accepted." if row["environmentAccepted"] else ""))
                rows.append(f'<li><strong>{_h(row["classification"])}</strong> · {title} · median change {effect} · '
                            f'adjusted p {p_value} · {row["baselineRuns"]} baseline / {row["currentRuns"]} current samples'
                            + (f' · {context}' if context else "") + "</li>")
            sections.append("<ul>" + "".join(rows) + "</ul>")
            if len(bench["comparisons"]) > 100:
                sections.append(f'<p>Showing 100 of {len(bench["comparisons"])} benchmarks. All are in the review JSON.</p>')
    return '<section id="test-quality"><h2>Mutation and benchmark evidence</h2>' + "".join(sections) + '</section>' if sections else ""
