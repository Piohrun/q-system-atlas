"""Attach immutable recorded evidence to an existing indexed revision."""
from hashlib import sha256
import json
from pathlib import Path

from .evidence import hit_match, load_evidence, load_junit
from .repository import AtlasError, resolve

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS observed_artifacts(
       snapshot_id TEXT NOT NULL REFERENCES atlas_snapshots(snapshot_id),
       attachment_id TEXT NOT NULL, category TEXT NOT NULL, summary TEXT NOT NULL,
       PRIMARY KEY(snapshot_id,attachment_id))""",
    """CREATE TABLE IF NOT EXISTS observed_rows(
       snapshot_id TEXT NOT NULL, attachment_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
       process TEXT, row_json TEXT NOT NULL, PRIMARY KEY(snapshot_id,attachment_id,ordinal),
       FOREIGN KEY(snapshot_id,attachment_id) REFERENCES observed_artifacts)""",
    """CREATE TABLE IF NOT EXISTS observed_terms(
       snapshot_id TEXT NOT NULL, term TEXT NOT NULL, attachment_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
       PRIMARY KEY(snapshot_id,term,attachment_id,ordinal),
       FOREIGN KEY(snapshot_id,attachment_id,ordinal) REFERENCES observed_rows)""",
)


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def source_anchor(snap, definition):
    path = definition["path"]
    return dict(scope="revision", path=path, blob=snap.blobs[path], sha256=snap.hashes[path],
                **{k: definition[k] for k in ("line", "column", "end_line", "end_column")})


def row(kind, subject, basis, details, *, site=None, process=None, terms=()):
    data = dict(kind=kind, subject=subject, basis=basis, details=details, site=site, process=process)
    return data, sorted({s for s in (subject, *terms) if isinstance(s, str) and s})


def test_rows(snap, run):
    binding = run["revision_binding"]
    for test in run["tests"]:
        details = {k: v for k, v in test.items() if k not in {"functions", "locations"}}
        terms = [test.get("test_id"), test["label"]]
        for item in test.get("failure_details", ()):
            terms.append(item.get("assertion"))
        if err := test.get("error_detail"):
            terms.append(err.get("signal"))
            terms.extend(frame.get("function") for frame in err.get("frames", ()))
        yield row("test outcome", test["id"], binding, details, terms=terms)
        for name in test["functions"]:
            paths = test["locations"].get(name, [])
            matches = [d for d in snap.groups.get(name, []) if hit_match(binding, d, paths)]
            if matches:
                for definition in matches:
                    yield row("attributed test hit", name, "reported file and commit match", details,
                              site=source_anchor(snap, definition), terms=(test["id"],))
            else:
                yield row("reported test hit", name, "body unresolved", dict(details, reported_paths=paths), terms=(test["id"],))


def trace_rows(snap, trace):
    sources = {s["id"]: s for s in trace["sources"]}

    def anchor(loc):
        source = sources[loc["source"]]
        path = source["path"]
        result = dict(scope=source["scope"], path=path, sha256=source["sha256"], line=loc["line"], verified=source["verified"])
        if source["verified"]:
            result["blob"] = snap.blobs.get(path)
        return result

    if trace.get("timer_delivery"):
        yield from timer_rows(snap, trace)
    for event in trace["events"]:
        fields = {k: v for k, v in event.items() if k not in {"source", "line", "process"}}
        yield row("event " + event.get("boundary", event["kind"]), event["topic"], "producer marker", fields,
                  site=anchor(event), process=event["process"], terms=(event.get("correlation"), event.get("peer"), event.get("connection")))
    from .dispatch import correlate
    for observation in correlate(trace, snap)["observations"]:
        gap = observation["gap"]
        impl = observation["implementation"]
        terms = [observation["run_id"]]
        if gap:
            terms.extend([gap["id"], gap["name"], gap["target"]])
        if observation["selection"] == "function":
            terms.append(impl["name"])
        yield row("dispatch observation", gap["id"] if gap else observation["declared_rule"],
                  observation["basis"], observation, site=observation["caller"], process=observation["process"], terms=terms)
    for delivery in trace["deliveries"]:
        yield row("IPC delivery", delivery["topic"], "matched send and receive", delivery, process=delivery["recipient"],
                  terms=(delivery["correlation"], delivery["sender"], delivery["recipient"], delivery.get("connection")))
    if trace["deliveries"] and any(w["statement"] and w["phase"] == "after-success" for w in trace["write_observations"]):
        from .runtime_activity import compare_writes
        comparison = compare_writes(trace, snap)
        for path in comparison["message_paths"]["paths"]:
            delivery = path["delivery"]
            for write in path["writes"]:
                if not write["delivery_match"]:
                    continue
                source = comparison["sites"][write["site"]]
                scope = source["path"]
                site = dict(scope="revision", path=scope, blob=snap.blobs[scope], sha256=snap.hashes[scope],
                            line=source["line"], column=source["column"], verified=True)
                detail = dict(delivery, write_seq=write["seq"], phase=write["phase"],
                              function=source["function"], operation=source["operation"])
                terms = (delivery["correlation"], delivery["sender"], delivery["recipient"], delivery.get("connection"),
                         source["function"], source["input"]["name"])
                yield row("IPC subscriber write", delivery["topic"], "matched delivery and later source-matched write marker",
                          detail, site=site, process=delivery["recipient"], terms=terms)
    for measurement in trace["profiles"]:
        fields = {k: v for k, v in measurement.items() if k not in {"source", "line", "process", "function"}}
        site = anchor(measurement)
        definition = snap.definitions.get((site["path"], measurement["function"])) if site["verified"] else None
        bound = bool(definition and definition["line"] == site["line"] and not definition.get("reassigned_in_file")
                     and not definition.get("conditionally_reassigned"))
        yield row("profile " + measurement["method"], measurement["function"],
                  "reported function location matches source" if bound else "reported measurement site",
                  fields, site=site, process=measurement["process"])


def timer_rows(snap, trace):
    from .timer_delivery import match_source
    match_source(trace, snap)
    model = trace["timer_delivery"]

    def anchor(point):
        if not point or not point["matched"]:
            return None
        return dict(scope="revision", **{k:point[k] for k in ("path","blob","sha256","line","column") if point.get(k) is not None})

    for window in model["windows"]:
        handlers = sorted({e["handler"] for e in window["entries"]})
        params = dict(process=window["process"], terms=(trace["run_id"], ".z.ts", *handlers))
        summary = {k:v for k,v in window.items() if k != "entries"}
        summary.update(run_id=trace["run_id"], handlers=handlers, missed_ticks=model["missed_ticks"], coverage=model["coverage"])
        yield row("timer observation window", ".z.ts", "recorded settings and callback markers", summary,
                  site=anchor(window.get("source_setting")), **params)
        for entry in window["entries"]:
            point = entry.get("source_body")
            body = anchor(point)
            detail = dict(entry, run_id=trace["run_id"], window_begin_seq=window["begin_seq"],
                          window_end_seq=window["end_seq"], limitations=window["limitations"])
            basis = "recorded callback and matching body location" if body else "reported callback entry"
            yield row("timer callback entry", entry["handler"], basis, detail, site=body,
                      process=window["process"], terms=(trace["run_id"], ".z.ts"))


def stack_rows(snap, report):
    mappings = {s["file"]:s["path"] for s in report["sources"]}
    for frame in report["frames"]:
        name = frame.get("function") or frame["name"] or "(unnamed frame)"
        site = None
        if frame.get("path"):
            site = source_anchor(snap, snap.definitions[frame["path"], name])
        common = dict(process=report["process"], terms=(report["run_id"],))
        detail = {k: frame[k] for k in ("file", "line", "col", "text_sha256", "self", "inclusive", "status")}
        detail["mapped_path"] = mappings.get(frame["file"])
        yield row("sampled frame", name, frame["status"], detail, site=site, **common)
        for caret in frame["positions"]:
            anchor = None
            if site and "line" in caret:
                anchor = {k: site[k] for k in ("scope", "path", "blob", "sha256")}
                anchor.update(line=caret["line"], column=caret["column"])
            yield row("sampled execution position", name, caret["status"], caret, site=anchor, **common)

    from .stack_routes import index_run
    run = index_run(report)
    for (caller, callee), count in sorted(run["counts"].items()):
        caller_site = source_anchor(snap, snap.definitions[caller])
        callee_site = source_anchor(snap, snap.definitions[callee])
        detail = dict(caller=caller[1], callee=callee[1], caller_site=caller_site, callee_site=callee_site,
                      adjacent=count, observed=report["observed"], requested=report["requested"],
                      failed=len(report["failed"]), missing=report["missing"], empty=report["empty"],
                      run_id=report["run_id"], role=report["label"], interval_ns=report["interval_ns"])
        yield row("sampled call", caller[1], "adjacent source-matched native frames", detail,
                  site=caller_site, process=report["process"], terms=(callee[1], report["run_id"]))


def lookup_rows(capture):
    from .lookup_observations import lookup_terms
    for window in capture["windows"]:
        site = window["site"]
        anchor = dict(scope="revision", path=site["path"], blob=site["blob"], sha256=site["source_sha256"],
                      line=site["line"], column=site["column"])
        yield row("foreign-key observation", site["function"], window["status"], window,
                  site=anchor, process=capture["instance"], terms=(*lookup_terms(window), capture["run_id"]))


def collect(snap, repo, *, report=None, coverage=None, junit=None, state=None, trace=None, stack_samples=None, lookup_observation=None):
    if sum(p is not None for p in (report, junit, state, trace, stack_samples, lookup_observation)) != 1 or (coverage and not report):
        raise AtlasError("Attach one test report, JUnit file, state file, trace, native stack capture or foreign-key observation. Coverage belongs with a resQ report.")
    receipts = {}
    if report or junit:
        run = load_evidence(report, coverage, snap.revision, set(snap.blobs)) if report else load_junit(junit, snap.revision)
        rows = list(test_rows(snap, run))
        summary = {k: run[k] for k in ("run_id", "revision_binding", "binding", "limitations", "diagnostics")}
        receipts = run["artifacts"]
        category = "resq" if report else "junit"
    elif state:
        from .review import observations
        states = observations(state, snap, receipts=receipts)
        rows = []
        for key, values in sorted(states.items()):
            path, name, scenario = key
            evidence = dict(scenario=scenario, values=values, input_sha256=states.input_digests.get(key))
            rows.append(row("scenario measurement", name, "function and source digest match", evidence,
                            site=source_anchor(snap, snap.definitions[path, name]), terms=(scenario,)))
        summary = dict(limitations=["State describes the supplied scenarios and captured measurements."])
        category = "state"
    elif lookup_observation:
        from .lookup_observations import read_capture
        capture = read_capture(lookup_observation, snap)
        rows = list(lookup_rows(capture))
        summary = {k: capture[k] for k in ("run_id", "instance", "process", "runtime", "workload_sha256", "collector")}
        receipts = {"lookup_observation": capture["receipt"]}
        category = "foreign-key lookup"
    elif stack_samples:
        from .stack_samples import load_stack_report
        capture = load_stack_report(stack_samples, snap)
        rows = list(stack_rows(snap, capture))
        summary = {k: capture[k] for k in ("producer", "runtime", "run_id", "scenario", "process", "interval_ns",
                                           "requested", "observed", "empty", "failed", "missing", "workload_sha256") if k in capture}
        summary.update(stack_routes_version=1, label=capture["label"])
        receipts = {"stack_samples": capture["artifact"]}
        category = "stack samples"
    else:
        from .runtime import load_trace
        capture = load_trace(trace, snap.revision, repo=repo, receipts=receipts)
        rows = list(trace_rows(snap, capture))
        summary = {k: capture[k] for k in ("producer", "runtime", "run_id", "scenario", "limitations", "processes")}
        if "probe_manifest" in capture:
            summary["probe_manifest"] = capture["probe_manifest"]
        if "trace_schema_version" in capture:
            summary["trace_schema_version"] = capture["trace_schema_version"]
        if "workload_sha256" in capture:
            summary["workload_sha256"] = capture["workload_sha256"]
        category = "trace"
    attachment_id = sha256(encoded([category, receipts]).encode()).hexdigest()
    return dict(attachment_id=attachment_id, category=category, receipts=receipts, **summary), rows


def reserve_lookup_windows(conn, snapshot_id, attachment, rows):
    """Keep one consistent process timeline even when separate producers attach concurrently."""
    conn.execute("""CREATE TABLE IF NOT EXISTS observed_lookup_windows(
        snapshot_id TEXT NOT NULL, instance TEXT NOT NULL, run_id TEXT NOT NULL, window INTEGER NOT NULL,
        start TEXT NOT NULL, end TEXT NOT NULL, stream_sha256 TEXT NOT NULL, window_sha256 TEXT NOT NULL,
        attachment_id TEXT NOT NULL, PRIMARY KEY(snapshot_id,instance,run_id,window),
        FOREIGN KEY(snapshot_id,attachment_id) REFERENCES observed_artifacts) WITHOUT ROWID""")
    key = snapshot_id, attachment["instance"], attachment["run_id"]
    stream = sha256(encoded([attachment[k] for k in ("process", "runtime", "workload_sha256", "collector")]).encode()).hexdigest()
    scan = " FROM observed_lookup_windows WHERE snapshot_id=? AND instance=? AND run_id=?"
    existing = conn.execute("SELECT stream_sha256" + scan + " LIMIT 1", key).fetchone()
    if existing and existing[0] != stream:
        raise AtlasError("Conflicting process role, runtime, workload or collector for this lookup run and instance.")
    for data, _ in rows:
        w = data["details"]
        position = (*key, w["window"])
        digest = sha256(encoded(w).encode()).hexdigest()
        previous = conn.execute("SELECT window_sha256" + scan + " AND window=?", position).fetchone()
        if previous:
            if previous[0] != digest:
                raise AtlasError("Conflicting foreign-key observations for the same run, instance and window.")
            continue
        prev_end = conn.execute("SELECT end" + scan + " AND window<? ORDER BY window DESC LIMIT 1", position).fetchone()
        next_start = conn.execute("SELECT start" + scan + " AND window>? ORDER BY window ASC LIMIT 1", position).fetchone()
        if (prev_end and prev_end[0] > w["start"]) or (next_start and w["end"] > next_start[0]):
            raise AtlasError("Foreign-key observation overlaps or is out of order with a stored window.")
        conn.execute("INSERT INTO observed_lookup_windows VALUES (?,?,?,?,?,?,?,?,?)",
                     (*position, w["start"], w["end"], stream, digest, attachment["attachment_id"]))


def persist(conn, snapshot_id, attachment, rows):
    aid = attachment["attachment_id"]
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for statement in SCHEMA:
            conn.execute(statement)
        exists = conn.execute("SELECT 1 FROM observed_artifacts WHERE snapshot_id=? AND attachment_id=?", (snapshot_id, aid)).fetchone()
        if exists:
            return False
        conn.execute("INSERT INTO observed_artifacts VALUES (?,?,?,?)",
                     (snapshot_id, aid, attachment["category"], encoded(attachment)))
        if attachment["category"] == "foreign-key lookup":
            reserve_lookup_windows(conn, snapshot_id, attachment, rows)
        for index, (data, terms) in enumerate(rows):
            conn.execute("INSERT INTO observed_rows VALUES (?,?,?,?,?)", (snapshot_id, aid, index, data["process"], encoded(data)))
            conn.executemany("INSERT INTO observed_terms VALUES (?,?,?,?)", ((snapshot_id, term, aid, index) for term in terms))
    return True


def lookup_observed(conn, snapshot_id, target, *, process=None, limit=100, offset=0):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='observed_artifacts'").fetchone():
        return dict(total=0, rows=[], attachments=[])
    joins = """FROM observed_terms t JOIN observed_rows r USING(snapshot_id,attachment_id,ordinal)
               WHERE t.snapshot_id=? AND t.term=?"""
    args = [snapshot_id, target]
    if process is not None:
        joins += " AND r.process=?"
        args.append(process)
    count = conn.execute("SELECT COUNT(*) " + joins, args).fetchone()[0]
    selected = conn.execute("SELECT r.attachment_id,r.row_json " + joins +
                            " ORDER BY r.attachment_id,r.ordinal LIMIT ? OFFSET ?", (*args, limit, offset))
    rows = [dict(json.loads(data), attachment_id=aid, evidence_class="observed") for aid, data in selected]
    attachments = []
    for aid in sorted({item["attachment_id"] for item in rows}):
        raw = conn.execute("SELECT summary FROM observed_artifacts WHERE snapshot_id=? AND attachment_id=?", (snapshot_id, aid)).fetchone()[0]
        attachments.append(json.loads(raw))
    return dict(total=count, rows=rows, attachments=attachments)


def command(args):
    from .cli import canonical
    from .evidence_store import open_store, select_snapshot
    from .workspace import snapshot
    inputs = [p for p in (args.report, args.coverage, args.junit, args.state, args.trace, args.stack_samples, args.lookup_observation) if p is not None]
    paths = [args.store, *([args.cache] if args.cache else []), *inputs]
    resolved = [p.resolve() for p in paths]
    inodes = [(s.st_dev, s.st_ino) for p in paths if p.exists() for s in [p.stat()]]
    if len(set(resolved)) != len(resolved) or len(set(inodes)) != len(inodes):
        raise AtlasError("Choose distinct files for the evidence store, parser cache and source artifacts.")
    rev = resolve(args.repo, args.ref)
    with open_store(args.store) as conn:
        stored = select_snapshot(conn, args.project, rev, args.rules)
    snap = snapshot(args.repo, rev, args.cache)
    if stored["rules"] != snap.analyzer["rules_sha256"]:
        raise AtlasError("The installed analysis rules differ from this stored snapshot. Index the revision with the installed Atlas version.")
    metadata, rows = collect(snap, args.repo, **{k: getattr(args, k) for k in ("report", "coverage", "junit", "state", "trace", "stack_samples", "lookup_observation")})
    with open_store(args.store, write=True) as conn:
        stored = select_snapshot(conn, args.project, rev, stored["rules"])
        created = persist(conn, stored["snapshot_id"], metadata, rows)
    print(canonical(dict(project=args.project, revision=rev, created=created, row_count=len(rows), **metadata)), end="")


def add_commands(sub):
    cmd = sub.add_parser("attach", help="Keep original evidence digests and recorded observations beside an indexed revision.")
    cmd.add_argument("--project", required=True)
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--ref", default="HEAD")
    cmd.add_argument("--store", type=Path, required=True)
    cmd.add_argument("--rules", help="Full rules fingerprint when several source indexes exist for this revision.")
    category = cmd.add_mutually_exclusive_group(required=True)
    for name in ("report", "junit", "state", "trace", "stack-samples", "lookup-observation"):
        category.add_argument("--"+name, type=Path)
    cmd.add_argument("--coverage", type=Path, help="Optional coverage from the same resQ report.")
    cmd.set_defaults(action=command)
