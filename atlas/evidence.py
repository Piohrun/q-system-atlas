"""Project published resQ v2 artifacts into review evidence."""
import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Optional
import re


VERIFIED_RESQ_BINDINGS = {"resq-commit", "ci-commit"}
# A resQ test report counts untracked files, so an earlier run's report directory
# inside the checkout marks the next run dirty.
DIRTY_TREE_HINT = ("resQ counts untracked files as a dirty tree. Write reports outside the checkout "
                   "or list their directory in .gitignore before the first run.")
MAX_FAILURE_DETAILS = 32
MAX_ERROR_FRAMES = 40
MAX_DETAIL_TEXT = 2000
MAX_DIFF_TEXT = 4000
MAX_SKIP_REASON = 500


def _object(value, field):
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be a JSON object.")
    return value


def _rows(value, field):
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(f"{field} must be an array of objects.")
    return value


def _text(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text.")
    return value


def _id(value, field):
    value = _text(value, field)
    if not value.strip() or not value.isprintable():
        raise ValueError(f"{field} must be a nonblank printable identifier.")
    return value


def _display(value):
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())


def _clean_text(value, limit, *, multiline=False):
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    if not multiline:
        cleaned = _display(value)
    else:
        cleaned = "".join(c if c.isprintable() or c in "\n\t" else " " for c in value).strip("\n")
    if len(cleaned) > limit:
        return cleaned[:limit - 1].rstrip() + "…"
    return cleaned


def revision_binding_kind(run):
    if not run:
        return "absent"
    if "revision_binding" in run:
        return run["revision_binding"]
    # Older exported reviews predate the machine-readable binding. Keep their
    # recorded distinctions, including dirty evidence, when rendering them.
    label = run.get("binding", "")
    if "dirty" in label.lower() or any("dirty working tree" in item for item in run.get("limitations", [])):
        return "dirty"
    if label.startswith("User-assigned"):
        return "user-assigned"
    if label == "Commit recorded by resQ matches":
        return "resq-commit"
    if label == "CI-reported commit matches":
        return "ci-commit"
    return "legacy"


def hit_match(binding, definition, paths):
    """Match a reported hit to a body; old in-memory callers can supply only a symbol name."""
    if (definition.get("reassigned_in_file") or definition.get("conditionally_reassigned")
            or binding not in {"ci-commit", "resq-commit", "legacy"}):
        return None
    if definition["path"] in paths:
        return "file"
    if binding == "legacy" and not paths and not definition.get("ambiguous"):
        return "legacy-name"
    return None


def _load(path, label):
    raw = Path(path).read_bytes()
    document = _object(json.loads(raw.decode("utf-8")), label)
    if type(document.get("schemaVersion")) is not int or document.get("schemaVersion") != 2:
        raise ValueError(f"{label} requires resQ schemaVersion 2.")
    if document.get("framework") != "resQ":
        raise ValueError(f"{label} must identify resQ as its framework.")
    _id(document.get("frameworkVersion"), "frameworkVersion")
    return document, artifact_receipt(raw)


def artifact_receipt(raw):
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def working_directory(reported, tracked, cwd=None, declared=None):
    """Find the directory, relative to the Git root, that a producer's relative paths start from.

    resQ writes paths relative to its project directory. In a repository that
    keeps its q project in a subdirectory, none of them names a tracked file as
    written. Return (prefix, note): "" when the paths start at the Git root, the
    directory otherwise, or None with a reason. `declared` is the directory a
    report states (run.vcs.pathBase). Without one, the directory that accounts
    for most reported q files is used and the note says so.
    """
    reported = {path for path in reported if path and path.endswith(".q")}
    if declared is not None:
        if not isinstance(declared, str) or (declared and _path(declared) != declared):
            raise ValueError("vcs.pathBase must be a path below the repository root.")
        resolved = {f"{declared}/{path}" if declared else path for path in reported}
        if reported and not resolved & tracked:
            return None, (f"None of the {len(reported)} q files this run reports is tracked at the reviewed commit "
                          f"under the directory it records, for example {_display(min(resolved))[:200]}. "
                          "Its tests and hits could not be matched to source.")
        return declared, None
    at_root = len(reported & tracked)
    if not reported or at_root * 2 > len(reported):
        return "", None
    by_name = {}
    for path in tracked:
        by_name.setdefault(path.rsplit("/", 1)[-1], []).append(path)
    hits = {}
    for path in reported:
        for candidate in by_name.get(path.rsplit("/", 1)[-1], ()):
            if candidate.endswith("/" + path):
                prefix = candidate[:-len(path) - 1]
                hits[prefix] = hits.get(prefix, 0) + 1
    if isinstance(cwd, str) and cwd.startswith("/"):
        # resQ starts in its project directory or below it, so the directory
        # names of the project appear together in the recorded start directory.
        ran_in = PurePosixPath(cwd).parts

        def within(prefix):
            names = PurePosixPath(prefix).parts
            return any(ran_in[i:i + len(names)] == names for i in range(1, len(ran_in) - len(names) + 1))
        narrowed = {prefix: count for prefix, count in hits.items() if within(prefix)}
        hits = narrowed or hits
    best = max(hits.values(), default=0)
    example = _display(min(reported))[:160]
    if best <= at_root or best * 2 <= len(reported):
        if at_root:
            return "", None
        return None, (f"None of the {len(reported)} q files this run reports is tracked at the reviewed commit, "
                      f"for example {example}. Its tests and hits could not be matched to source.")
    top = sorted(prefix for prefix, count in hits.items() if count == best)
    if len(top) > 1:
        return None, ("The paths this run reports resolve under several directories of the repository ("
                      + ", ".join(_display(prefix)[:80] for prefix in top[:3]) + "). Its tests and hits were not matched to source.")
    return top[0], (f"resQ reported paths relative to {_display(top[0])[:160]}/, the directory it ran in. "
                    "Atlas matched them to the tracked files under that directory.")


def _rebase(tests, sites, prefix):
    """Rewrite run-relative paths as repository paths. Keep the reported test file for its identity."""
    for row in tests:
        if row.get("file"):
            if "resq_source" in row:
                row["resq_source"]["reported_file"] = row["file"]
            row["file"] = f'{prefix}/{row["file"]}'
        row["locations"] = {name: [f"{prefix}/{path}" for path in paths] for name, paths in row["locations"].items()}
        if detail := row.get("error_detail"):
            if detail.get("file"):
                detail["file"] = f'{prefix}/{detail["file"]}'
            for frame in detail.get("frames", ()):
                if frame.get("file"):
                    frame["file"] = f'{prefix}/{frame["file"]}'
    for site in sites:
        site["path"] = f'{prefix}/{site["path"]}'


def _source_differs(vcs, limitations):
    """Decide whether a dirty tree could have run q source other than the commit's.

    git calls a tree dirty for a changed source and for a report directory an
    earlier job step left behind alike. A resQ release after 2.4.1 says which it
    saw: whether a tracked file differed, and how many untracked q files there
    were. With neither, the q source the run loaded was the commit's.
    """
    tracked, untracked = vcs.get("trackedDirty"), vcs.get("untrackedSources")
    if tracked is not None and type(tracked) is not bool:
        raise ValueError("run.vcs.trackedDirty must be boolean.")
    if untracked is not None and (type(untracked) is not int or untracked < 0):
        raise ValueError("run.vcs.untrackedSources must be a nonnegative integer.")
    if tracked is False and untracked == 0:
        limitations.add("resQ recorded untracked files in the checkout, none of them q source. "
                        "Its tracked files matched the commit.")
        return False
    if tracked:
        reason = " A tracked file differed from the commit."
    elif untracked:
        reason = f" {untracked} q file(s) in the checkout were untracked."
    else:
        # An older resQ, or one whose untracked files git could not list.
        reason = " " + DIRTY_TREE_HINT
    limitations.add("resQ recorded a dirty working tree. The executed source may differ from the commit." + reason)
    return True


def _binding(report, run, revision, limitations):
    vcs = _object(run.get("vcs", {}), "run.vcs")
    ci = _object(run.get("ci", {}), "run.ci")
    manifest = _object(report.get("manifest", {}), "manifest")
    recorded = _object(manifest.get("revision", {}), "manifest.revision")
    fields = [("run.vcs.sha", vcs.get("sha", "")),
              ("manifest.revision.sha", recorded.get("sha", "")),
              ("run.ci.commitSha", ci.get("commitSha", ""))]
    if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", revision):
        raise ValueError("resQ evidence needs the resolved full Git revision.")
    matches = []
    for field, value in fields:
        sha = _text(value, field)
        if sha:
            if sha.lower() != revision.lower():
                raise ValueError(f"{field} differs from the requested Git revision. The report records "
                                 f"{_display(sha)[:64]} and this side of the review is {revision}.")
            matches.append(field)
    dirty = False
    for obj in (vcs, recorded):
        if "dirty" in obj and type(obj["dirty"]) is not bool:
            raise ValueError("The resQ dirty-tree indicator must be boolean.")
        dirty = dirty or obj.get("dirty", False)
    if dirty:
        dirty = _source_differs(vcs, limitations)
    if not matches:
        return "User-assigned revision (resQ supplied no commit)", "dirty" if dirty else "user-assigned"
    if dirty:
        return "Recorded commit matches; working tree was dirty", "dirty"
    if matches == ["run.ci.commitSha"]:
        return "CI-reported commit matches", "ci-commit"
    return "Commit recorded by resQ matches", "resq-commit"


def _failure_details(raw, limitations):
    if "failureDetails" not in raw:
        return None
    items = _rows(raw["failureDetails"], "failureDetails")
    if not items:
        return None
    details = []
    for item in items:
        assertion = _clean_text(_text(item.get("assertion"), "failureDetails.assertion"), 120)
        if not assertion:
            raise ValueError("failureDetails.assertion must be non-empty.")
        ordinal = item.get("ordinal")
        if type(ordinal) is not int or ordinal < 1:
            raise ValueError("failureDetails.ordinal must be a positive integer.")
        summary = _clean_text(_text(item.get("summary"), "failureDetails.summary"), MAX_DETAIL_TEXT, multiline=True)
        entry = {"assertion": assertion, "ordinal": ordinal, "summary": summary}
        for src, dst, limit, multiline in (
            ("expected", "expected", MAX_DETAIL_TEXT, True),
            ("actual", "actual", MAX_DETAIL_TEXT, True),
            ("expectedType", "expected_type", 64, False),
            ("actualType", "actual_type", 64, False),
            ("diff", "diff", MAX_DIFF_TEXT, True),
        ):
            if src in item:
                text = _clean_text(_text(item[src], f"failureDetails.{src}"), limit, multiline=multiline)
                if src in ("expected", "actual") or text:
                    entry[dst] = text
        if len(details) < MAX_FAILURE_DETAILS:
            details.append(entry)
    if len(items) > MAX_FAILURE_DETAILS:
        limitations.add(f"Some tests recorded more than {MAX_FAILURE_DETAILS} structured failure details; "
                        f"Atlas keeps the first {MAX_FAILURE_DETAILS} per test.")
    return details


def _strip_cwd(text, cwd):
    if not text or not isinstance(cwd, str):
        return text
    norm = cwd.replace("\\", "/").rstrip("/")
    if len(norm) > 1 and (norm.startswith("/") or re.match(r"^[a-zA-Z]:", norm)):
        text = text.replace(norm + "/", "")
    if "\\" in cwd:
        win = cwd.rstrip("\\")
        if len(win) > 2:
            text = text.replace(win + "\\", "")
    return text


def _error_detail(raw, cwd=None):
    if "errorDetail" not in raw:
        return None
    detail = _object(raw["errorDetail"], "errorDetail")
    if not detail:
        return None
    signal = _clean_text(_text(detail.get("signal"), "errorDetail.signal"), 500)
    phase = _clean_text(_text(detail.get("phase"), "errorDetail.phase"), 120)
    file_raw = _text(detail.get("file"), "errorDetail.file")
    _text(detail.get("suite"), "errorDetail.suite")
    _text(detail.get("test"), "errorDetail.test")
    omitted_runner = detail.get("omittedRunnerFrames")
    if type(omitted_runner) is not int or omitted_runner < 0:
        raise ValueError("errorDetail.omittedRunnerFrames must be a nonnegative integer.")
    omitted_middle = detail.get("omittedMiddleFrames")
    if type(omitted_middle) is not int or omitted_middle < 0:
        raise ValueError("errorDetail.omittedMiddleFrames must be a nonnegative integer.")
    raw_frames = _rows(detail.get("frames"), "errorDetail.frames")
    frames = []
    for frame in raw_frames:
        index = frame.get("index")
        if index is not None and (type(index) is not int or index < 0):
            raise ValueError("errorDetail.frames.index must be a nonnegative integer or null.")
        line = frame.get("line")
        if line is not None and (type(line) is not int or line < 0):
            raise ValueError("errorDetail.frames.line must be a nonnegative integer or null.")
        frame_file = _text(frame.get("file"), "errorDetail.frames.file")
        function = _clean_text(_text(frame.get("function"), "errorDetail.frames.function"), 200)
        code = _clean_text(_strip_cwd(_text(frame.get("code"), "errorDetail.frames.code"), cwd), 1000, multiline=True)
        # Validate raw for schema fidelity, but omit it from stored evidence so
        # absolute host paths in raw q backtrace lines never leak into reviews.
        _text(frame.get("raw"), "errorDetail.frames.raw")
        if len(frames) >= MAX_ERROR_FRAMES:
            continue
        parsed = {}
        if index is not None:
            parsed["index"] = index
        safe_frame_file = _path(frame_file) if frame_file else None
        if safe_frame_file:
            parsed["file"] = safe_frame_file
        if line is not None and line > 0:
            parsed["line"] = line
        if function:
            parsed["function"] = function
        if code:
            parsed["code"] = code
        frames.append(parsed)
    entry = {
        "signal": signal,
        "phase": phase,
        "frames": frames,
        "omitted_runner_frames": omitted_runner,
        "omitted_middle_frames": omitted_middle,
    }
    safe_file = _path(file_raw) if file_raw else None
    if safe_file:
        entry["file"] = safe_file
    if len(raw_frames) > MAX_ERROR_FRAMES:
        entry["frames_omitted"] = len(raw_frames) - MAX_ERROR_FRAMES
    return entry


def _skip_reason(raw):
    if "skipReason" not in raw:
        return None
    reason = _clean_text(_text(raw["skipReason"], "skipReason"), MAX_SKIP_REASON)
    return reason or None


def _tests(report, limitations=None):
    result = {}
    parent_ids = {}
    allowed = {"pass", "fail", "error", "skip", "pending"}
    notes = limitations if limitations is not None else set()
    run_obj = report.get("run")
    cwd = run_obj.get("cwd") if isinstance(run_obj, dict) else None
    # A full-profile report names the identity algorithm behind its test IDs.
    manifest = report.get("manifest")
    algorithm = manifest.get("identityAlgorithm") if isinstance(manifest, dict) else None
    for raw in _rows(report.get("tests"), "tests"):
        test_id = _id(raw.get("testId"), "testId")
        case_id = _text(raw.get("caseId", ""), "caseId")
        execution = _id(case_id, "caseId") if case_id else test_id
        if execution in result:
            raise ValueError("The resQ report contains a duplicate execution ID.")
        status = _text(raw.get("status"), "test status")
        if status not in allowed:
            raise ValueError("Unsupported resQ test status.")
        label = " / ".join(_display(_text(raw.get(k), k)) for k in ("suite", "description"))
        result[execution] = {"id": execution, "label": label, "status": status, "functions": [], "locations": {}}
        # Preserve original identity components: a display label can collapse whitespace
        # or contain the separator inside either title. Source matching needs the originals.
        source = dict(suite=raw["suite"], description=raw["description"], parameter_case=bool(case_id),
                      framework_version=report["frameworkVersion"], test_id=test_id)
        if isinstance(algorithm, str):
            source["identity_algorithm"] = algorithm
        if isinstance(raw.get("kind"), str):
            source["kind"] = raw["kind"]
        reported_line = raw.get("line")
        if reported_line is not None:
            if type(reported_line) is int and reported_line > 0:
                source["line"] = reported_line
            else:
                source["invalid_line"] = True
        if type(raw.get("assertsRun")) is int and raw["assertsRun"] >= 0:
            source["asserts_run"] = raw["assertsRun"]
        result[execution]["resq_source"] = source
        if execution != test_id:
            result[execution]["test_id"] = test_id
        file = raw.get("file")
        if isinstance(file, str) and _path(file):
            result[execution]["file"] = _path(file)
        if failure_details := _failure_details(raw, notes):
            result[execution]["failure_details"] = failure_details
        if error_detail := _error_detail(raw, cwd=cwd):
            result[execution]["error_detail"] = error_detail
        if skip_reason := _skip_reason(raw):
            result[execution]["skip_reason"] = skip_reason
        parent_ids[execution] = test_id
    return result, parent_ids


def _path(value):
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or re.match(r"^[a-zA-Z]:", value):
        return None
    return path.as_posix() if path.parts and value.isprintable() else None


def _attribute(measurement, tests, parents, limitations, site_hits, unentered):
    if measurement is None:
        limitations.add("No per-test coverage contexts were supplied.")
        return
    _object(measurement, "contextMeasurement")
    if type(measurement.get("schemaVersion")) is not int or measurement["schemaVersion"] != 1:
        raise ValueError("Unsupported resQ coverage context schema.")
    if type(measurement.get("enabled")) is not bool:
        raise ValueError("contextMeasurement.enabled must be boolean.")
    contexts = _rows(measurement.get("contexts"), "contextMeasurement.contexts")
    if not measurement["enabled"]:
        if contexts:
            raise ValueError("Disabled coverage contexts contain observations.")
        limitations.add("Per-test coverage collection was disabled.")
        return
    summary = _object(measurement.get("summary"), "contextMeasurement.summary")
    if summary.get("truncated") is not False or summary.get("overflowActivations") or summary.get("droppedMetricHits"):
        limitations.add("Coverage contexts were truncated or their completeness could not be confirmed.")
    if summary.get("unattributedHits"):
        limitations.add("Some coverage hits occurred outside a test context.")
    executions_by_parent = {}
    for execution, parent in parents.items():
        executions_by_parent.setdefault(parent, []).append(execution)
    seen_contexts = set()
    covered_executions = set()
    recorded_hit = False
    for ctx in contexts:
        kind = ctx.get("kind")
        context_id = _id(ctx.get("contextId"), "coverage contextId")
        if context_id in seen_contexts:
            raise ValueError("Duplicate coverage context ID.")
        seen_contexts.add(context_id)
        if kind in ("unattributed", "overflow"):
            limitations.add("Some coverage hits could not be assigned to an individual test.")
            continue
        parent = _id(ctx.get("testId"), "coverage context testId")
        if kind == "test":
            execution = context_id
        elif kind == "attempt":
            candidates = executions_by_parent.get(parent, [])
            if len(candidates) > 1:
                limitations.add("Attempt contexts shared a parent test ID across cases. Their function hits were withheld.")
                continue
            execution = candidates[0] if candidates else None
        else:
            raise ValueError("Unsupported resQ coverage context kind.")
        if parents.get(execution) != parent:
            raise ValueError("A coverage context references a different test or case.")
        covered_executions.add(execution)
        matches = tests[execution]["locations"]
        for metric in _rows(ctx.get("metrics"), "coverage context metrics"):
            if metric.get("contextId") != context_id:
                raise ValueError("A coverage metric references a different context.")
            if metric.get("kind") in {"branch", "statement"}:
                from .resq_sites import integer
                hits = integer(metric.get("hits"), 0, "metric hits")
                file = _path(_text(metric.get("file"), "coverage site file"))
                if file and hits:
                    recorded_hit = True
                    site_id = _id(metric.get("siteId"), "coverage site ID")
                    edge = integer(metric.get("edgeIndex"), 0, "edge index") if metric["kind"] == "branch" else -1
                    if metric["kind"] == "branch" and (edge not in (0, 1) or metric.get("edgeLabel") != ("true", "false")[edge]):
                        raise ValueError("A resQ context branch label disagrees with its edge index.")
                    per_test = site_hits.setdefault((file, metric["kind"], site_id, edge), {})
                    # Test and attempt contexts can cover overlapping executions.
                    per_test[execution] = max(hits, per_test.get(execution, 0))
                continue
            if metric.get("kind") != "function":
                continue
            hits = metric.get("hits")
            if type(hits) is not int or hits < 0:
                raise ValueError("Function coverage hits must be a nonnegative integer.")
            if hits == 0:
                # An explicit zero is the producer's statement that this context never entered the function.
                if isinstance(metric.get("function"), str) and isinstance(metric.get("file"), str):
                    unentered.add((execution, metric["function"], _path(metric["file"])))
                continue
            name = _id(metric.get("function"), "covered function")
            file = _path(_text(metric.get("file"), "coverage file"))
            if file is None:
                limitations.add("Function hits with non-repository-relative source paths were withheld.")
                continue
            matches.setdefault(name, set()).add(file)
            recorded_hit = True
    if set(tests) != covered_executions:
        limitations.add("Some reported test executions have no attributable coverage context.")
    if covered_executions and not recorded_hit:
        limitations.add("No test context recorded a coverage hit, so no test is attributed to a function. With "
                        "function-only coverage this happens when a later test file loads the same source again. "
                        "A run with -cov-statements keeps statement hits.")


def _entered_from_sites(entered, unentered, tests, limitations):
    """Keep a test's function hit when resQ recorded its statements and no function-entry metric.

    A source file loaded again by a later test file loses resQ's function probes
    while its statement probes remain. A top-level statement of a named function
    body runs only inside a call of that function in the same test context.
    """
    added = set()
    for (path, name), executions in entered.items():
        for execution in executions:
            if (execution, name, path) in unentered:
                continue
            paths = tests[execution]["locations"].setdefault(name, set())
            if path not in paths:
                paths.add(path)
                added.add((path, name))
    if added:
        limitations.add(f"resQ recorded statement hits and no function-entry metric for {len(added)} function(s). "
                        "Their test hits come from statements directly in the function body.")


def _finish_locations(tests):
    for row in tests.values():
        row["locations"] = {name: sorted(paths) for name, paths in sorted(row["locations"].items())}
        row["functions"] = list(row["locations"])


def _run_provenance(report, revision):
    run = _object(report.get("run"), "run")
    run_id = _id(run.get("id"), "run.id")
    limitations = set()
    binding, revision_binding = _binding(report, run, revision, limitations)
    if _object(run.get("completion", {}), "run.completion").get("complete") is False:
        limitations.add("resQ reported an incomplete test run.")
    if _object(report.get("completeness", {}), "completeness").get("evidenceComplete") is False:
        limitations.add("The resQ report profile omitted some evidence.")
    return dict(binding=binding, revision_binding=revision_binding, run_id=run_id), limitations


def load_benchmark_evidence(path: Path, revision: str) -> dict:
    """Check a dedicated resQ benchmark report against an immutable Git revision."""
    from .resq_quality import benchmark_analysis

    report, receipt = _load(path, "benchmark test-results.json")
    provenance, limitations = _run_provenance(report, revision)
    if provenance["revision_binding"] not in VERIFIED_RESQ_BINDINGS:
        raise ValueError("A separate benchmark run must report the matching Git commit without a dirty-tree flag. "
                         + DIRTY_TREE_HINT)
    analysis = benchmark_analysis(report.get("benchmarkAnalysis", {"enabled": False}))
    if analysis is None:
        raise ValueError("A separate benchmark run requires enabled benchmarkAnalysis in its resQ report.")
    return dict(provenance, revision=revision, framework_version=report["frameworkVersion"],
                artifact=receipt, benchmark_analysis=analysis, limitations=sorted(limitations))


def load_evidence(report_path: Path, coverage_path: Optional[Path], revision: str, tracked=None) -> dict:
    """Read report fields needed for review, checking provenance before attribution.

    `tracked` holds the q paths of the reviewed commit. With it, a run made in a
    subdirectory of the repository has its relative paths matched to that directory.
    """
    report, receipt = _load(report_path, "test-results.json")
    artifacts = {"resq_report": receipt}
    provenance, limitations = _run_provenance(report, revision)
    tests, parents = _tests(report, limitations)
    details = {}
    if "benchmarkAnalysis" in report:
        from .resq_quality import benchmark_analysis
        if benchmark := benchmark_analysis(report["benchmarkAnalysis"]):
            details["benchmark_analysis"] = benchmark
    if coverage_path is None:
        limitations.add("No coverage artifact was supplied.")
    else:
        coverage, artifacts["resq_coverage"] = _load(coverage_path, "coverage.json")
        if coverage.get("kind") != "resq-coverage":
            raise ValueError("Expected a resq-coverage artifact.")
        if coverage.get("runId") != provenance["run_id"]:
            raise ValueError("The report and coverage run IDs differ.")
        if coverage.get("frameworkVersion") != report.get("frameworkVersion"):
            raise ValueError("The report and coverage framework versions differ.")
        summary = _object(coverage.get("summary", {}), "coverage.summary")
        if summary.get("statementMode") and summary.get("statementSiteInstrumentationComplete") is False:
            limitations.add("Some statement sites were outside this run’s instrumentation.")
        site_hits, unentered = {}, set()
        _attribute(coverage.get("contextMeasurement"), tests, parents, limitations, site_hits, unentered)
        if "files" in coverage:
            from .resq_sites import collect
            entered = {}
            details["coverage_sites"] = collect(coverage["files"], site_hits, limitations, entered)
            _entered_from_sites(entered, unentered, tests, limitations)
        elif site_hits:
            limitations.add("resQ supplied site hits without a file-level location inventory.")
        _finish_locations(tests)
    if tracked is not None:
        rows, sites = list(tests.values()), details.get("coverage_sites", [])
        reported = ({row["file"] for row in rows if row.get("file")} | {site["path"] for site in sites}
                    | {path for row in rows for paths in row["locations"].values() for path in paths})
        recorded = _object(report["run"].get("vcs", {}), "run.vcs")
        prefix, note = working_directory(reported, tracked, report["run"].get("cwd"),
                                         recorded.get("pathBase") if recorded.get("status") == "ok" else None)
        if note:
            limitations.add(note)
        if prefix:
            _rebase(rows, sites, prefix)
            details["working_directory"] = prefix
    diagnostics = []
    for raw in _rows(report.get("diagnostics", []), "diagnostics"):
        message = _display(_text(raw.get("message"), "diagnostic message"))
        labels = [_display(_text(raw[key], key)) for key in ("severity", "phase") if key in raw]
        diagnostics.append(" · ".join([*labels, message]))
    return {**details, **provenance, "artifacts": artifacts,
            "tests": [tests[k] for k in sorted(tests)],
            "diagnostics": diagnostics, "limitations": sorted(limitations)}


def load_junit(path: Path, revision: str) -> dict:
    """Read ordinary JUnit suite verdicts. JUnit has no standard test-to-q-symbol attribution."""
    from collections import Counter
    import xml.etree.ElementTree as ET
    raw = Path(path).read_bytes()
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid JUnit XML: {exc}") from exc
    tag = lambda elem: elem.tag.rsplit("}", 1)[-1]
    if tag(root) not in {"testsuite", "testsuites"}:
        raise ValueError("JUnit requires a testsuite or testsuites root")
    tests, occurrences = [], Counter()

    def visit(suite, parents):
        names = parents + ([suite.get("name", "")] if tag(suite) == "testsuite" else [])
        for case in suite:
            if tag(case) in {"testsuite", "testsuites"}:
                visit(case, names)
            elif tag(case) == "testcase":
                name = _id(case.get("name"), "JUnit testcase name")
                cls = case.get("classname", "")
                identity = json.dumps([names, cls, name], separators=(",", ":"))
                occurrences[identity] += 1
                digest = hashlib.sha256(identity.encode()).hexdigest()[:24]
                suffix = f'-{occurrences[identity]}' if occurrences[identity] > 1 else ""
                flags = {tag(node) for node in case}
                status = next((value for flag, value in [("error", "error"), ("failure", "fail"), ("skipped", "skip")]
                               if flag in flags), "pass")
                tests.append(dict(id="junit-" + digest + suffix,
                                  label=" / ".join(_display(x) for x in [*names, cls, name] if x),
                                  status=status, functions=[], locations={}))
    visit(root, [])
    return dict(binding="User-assigned revision " + revision[:12] + " (JUnit)", revision_binding="user-assigned",
                run_id=None, tests=tests, artifacts={"junit": artifact_receipt(raw)},
                diagnostics=[], limitations=["JUnit supplies case outcomes without q function coverage."])
