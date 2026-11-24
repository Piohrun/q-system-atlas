"""Validate an Atlas runtime capture and reconcile explicit IPC observations."""
from collections import defaultdict, deque
import json
from pathlib import Path, PurePosixPath
from typing import Optional
import re

from .repository import AtlasError, resolve
from .runtime_spans import reconcile_spans, span_fields

KINDS = {"subscribe", "unsubscribe", "filter", "send", "receive", "insert", "update", "call", "reject", "timer"}
SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")


def _object(value, field):
    if not isinstance(value, dict):
        raise AtlasError(f"{field} must be an object")
    return value


def _list(obj, field):
    rows = obj.get(field)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise AtlasError(f"{field} must be a list of records")
    return rows


def _text(obj, field, *, optional=False):
    value = obj.get(field)
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise AtlasError(f"{field} must be a nonempty printable string")
    return value


def _int(obj, field, minimum=0):
    n = obj.get(field)
    if type(n) is not int or n < minimum:
        raise AtlasError(f"{field} must be an integer >= {minimum}")
    return n


def _source_map(doc, revision, repo):
    sources, files = {}, {}
    for row in _list(doc, "sources"):
        key = _text(row, "id")
        path = _text(row, "path")
        scope = row.get("scope")
        digest = _text(row, "sha256")
        if key in sources or scope not in ("revision", "harness") or not DIGEST.fullmatch(digest):
            raise AtlasError("Invalid or repeated source descriptor")
        parts = PurePosixPath(path)
        if parts.is_absolute() or parts.as_posix() != path or not parts.parts or ".." in parts.parts or "\\" in path:
            raise AtlasError(f"Capture source must be a relative POSIX path: {path}")
        result = {"id": key, "scope": scope, "path": path, "sha256": digest, "verified": False}
        if scope == "revision" and repo is not None:
            from .capture_sources import inspect
            if path not in files:
                files[path] = inspect(repo, revision, path)
            actual, checked = files[path]
            if actual != digest:
                raise AtlasError(f"The source digest disagrees with {path} at {revision[:12]}")
            result.update(checked)
        sources[key] = result
    return sources


def _location(row, sources):
    key = _text(row, "source")
    line = _int(row, "line", 1)
    if key not in sources:
        raise AtlasError(f"Unknown capture source: {key}")
    if "lines" in sources[key] and line > sources[key]["lines"]:
        limit = " (the remaining footer was omitted)" if sources[key].get("partial_source") else ""
        raise AtlasError(f"Line {line} lies outside verified source {sources[key]['path']}{limit}")
    return dict(source=key, line=line)


def _streams(doc, sources, limitations):
    streams, seen = {}, defaultdict(set)
    segment_indexes = {}
    for row in _list(doc, "processes"):
        pid = _text(row, "id")
        if pid in streams or type(row.get("complete")) is not bool:
            raise AtlasError("Capture needs distinct process instances and a completion flag per instance")
        streams[pid] = dict(id=pid, label=_text(row, "label"), last_seq=_int(row, "last_seq"),
                            dropped=_int(row, "dropped"), complete=row["complete"])
        if "segments" in row:
            segment_indexes[pid] = row["segments"]
    if not streams:
        raise AtlasError("Capture needs at least one process instance")
    events = []
    for row in _list(doc, "events"):
        pid, kind = _text(row, "process"), _text(row, "kind")
        n = _int(row, "seq", 1)
        if kind not in KINDS or pid not in streams or n in seen[pid] or n > streams[pid]["last_seq"]:
            raise AtlasError(f"Invalid kind, process or sequence at {pid} #{n}")
        seen[pid].add(n)
        event = dict(process=pid, seq=n, kind=kind, topic=_text(row, "topic"),
                     peer=_text(row, "peer", optional=True),
                     correlation=_text(row, "correlation", optional=True), **_location(row, sources))
        if "connection" in row:
            if doc["schema_version"] != 2:
                raise AtlasError("A connection generation requires atlas-trace schema_version 2.")
            if kind not in {"send", "receive", "filter", "reject", "insert", "update"}:
                raise AtlasError("A connection generation belongs to a message or subscriber outcome marker.")
            event["connection"] = _text(row, "connection")
        if row.get("rows") is not None:
            event["rows"] = _int(row, "rows")
        if "write" in row:
            write = _object(row["write"], "Write observation")
            if kind not in {"insert", "update"} or set(write) - {"phase", "statement"} or write.get("phase") not in ("after-success", "before-operation"):
                raise AtlasError("Write metadata requires an insert/update event and a declared probe phase.")
            event["write"] = {"phase": write["phase"]}
            if "statement" in write:
                raw_site = _object(write["statement"], "Declared q write statement")
                stmt = _location(raw_site, sources)
                if sources[stmt["source"]]["scope"] != "revision":
                    raise AtlasError("A declared q write statement requires revision-scoped source.")
                event["write"]["statement"] = dict(stmt, column=_int(raw_site, "column", 1))
        event.update(span_fields(row))
        if "timer" in row or kind == "timer":
            from .timer_delivery import boundary
            event["timer"] = boundary(row, event, sources, _location)
        if "implementation" in row:
            if event.get("span", {}).get("phase") != "enter":
                raise AtlasError("A declared implementation belongs to a span entry")
            raw_impl = _object(row["implementation"], "Declared implementation")
            impl = _location(raw_impl, sources)
            if "name" in raw_impl:
                impl["name"] = _text(raw_impl, "name")
            if "column" in raw_impl:
                impl["column"] = _int(raw_impl, "column", 1)
            if sources[impl["source"]]["scope"] != "revision":
                raise AtlasError("A declared implementation must reference revision-scoped source")
            event["implementation"] = impl
        if "dispatch_result_type" in row:
            typ = row["dispatch_result_type"]
            if event.get("span", {}).get("phase") != "return" or type(typ) is not int or not -32768 <= typ <= 32767:
                raise AtlasError("A dispatch result type must be a signed q type on a span return.")
            event["dispatch_result_type"] = typ
        if "dispatch_site" in row:
            from .dispatch import CALL_RULES
            if event.get("span", {}).get("phase") != "enter":
                raise AtlasError("A dispatch site belongs to a span entry.")
            site = _object(row["dispatch_site"], "Dispatch site")
            if set(site) - {"source", "line", "column", "rule", "owner", "subject", "q_type"}:
                raise AtlasError("Unsupported dispatch site metadata.")
            loc = _location(site, sources)
            if sources[loc["source"]]["scope"] != "revision" or _text(site, "rule") not in CALL_RULES:
                raise AtlasError("A dispatch site requires revision-scoped source and a compatible application gap rule.")
            typ = site.get("q_type")
            if type(typ) is not int or not -32768 <= typ <= 32767:
                raise AtlasError("A dispatch site requires the signed q type code observed on its operand.")
            names = {k: _text(site, k) for k in ("owner", "subject") if k in site}
            if any(len(value.encode()) > 512 for value in names.values()):
                raise AtlasError("Dispatch owner and subject are limited to 512 UTF-8 bytes each.")
            event["dispatch_site"] = dict(loc, column=_int(site, "column", 1), rule=site["rule"], q_type=typ, **names)
        events.append(event)
    if bool(segment_indexes) != ("probe_manifest" in doc):
        raise AtlasError("A segmented trace must retain its raw probe manifest receipt and process segment index.")
    if segment_indexes:
        from .trace_segments import receipt, validate_index
        receipt(doc["probe_manifest"])
        artifacts = set()
        for pid, rows in segment_indexes.items():
            stream = streams[pid]
            stream["segments"] = validate_index(rows, stream, seen[pid], doc["schema_version"])
            for segment in stream["segments"]:
                digest = segment["artifact"]["sha256"]
                if digest in artifacts:
                    raise AtlasError("The same raw segment cannot close two distinct sequence intervals or processes.")
                artifacts.add(digest)
            if not stream["complete"]:
                last_segment = stream["segments"][-1]["segment"]
                limitations.add(f"{pid} ends at checkpoint {last_segment} (last attempted sequence {stream['last_seq']}). "
                                "Later attempts and losses are unknown.")
    for pid, stream in streams.items():
        stream["missing"] = stream["last_seq"] - len(seen[pid])
        if stream["dropped"] > stream["missing"]:
            raise AtlasError(f"{pid} reports more dropped events than missing sequence positions")
        if stream["missing"] or not stream["complete"]:
            limitations.add(f"{pid} has {stream['missing']} missing sequence positions and "
                            f"{stream['dropped']} producer-reported drops. Capture finalized: {stream['complete']}.")
    return streams, sorted(events, key=lambda r: (r["process"], r["seq"]))


def _deliveries(events, streams, limitations, *, require_connection):
    groups = defaultdict(lambda: {"send": [], "receive": []})
    for event in events:
        k = event["kind"]
        if k not in ("send", "receive"):
            continue
        p, peer, token = event["process"], event["peer"], event["correlation"]
        if not token or peer not in streams:
            limitations.add(f"{p} #{event['seq']} has no known peer or propagated correlation ID.")
            continue
        sender, recipient = (p, peer) if k == "send" else (peer, p)
        groups[(sender, recipient, token, event.get("connection", ""))][k].append(event)
    missing = {(s, r, t) for s, r, t, c in groups if not c and require_connection}
    rows = []
    for (sender, recipient, token, connection), group in sorted(groups.items()):
        sent, received = group["send"], group["receive"]
        label = f"{sender} → {recipient}, ID {token}"
        if connection:
            label += f", connection {connection}"
        if (sender, recipient, token) in missing:
            limitations.add(f"{sender} → {recipient}, ID {token} has a missing connection generation on this peer pair. Its endpoints are ambiguous.")
        elif len(sent) > 1 or len(received) > 1:
            limitations.add(f"{label} has a reused message identity; its endpoints are ambiguous.")
        elif not sent or not received:
            limitations.add(f"{label} has an unmatched {'send' if sent else 'receive'}.")
        elif sent[0]["topic"] != received[0]["topic"]:
            limitations.add(f"{label} has inconsistent topics.")
        elif any(streams[p]["missing"] or not streams[p]["complete"] for p in (sender, recipient)):
            limitations.add(f"{label} cannot be uniquely correlated across incomplete process streams.")
        elif sender == recipient and sent[0]["seq"] >= received[0]["seq"]:
            limitations.add(f"{label} contradicts its local sequence order.")
        else:
            rows.append(dict(sender=sender, recipient=recipient, correlation=token, topic=sent[0]["topic"],
                             send_seq=sent[0]["seq"], receive_seq=received[0]["seq"],
                             **({"connection": connection} if connection else {})))
    # Local sequences and cross-process deliveries must admit a causal order.
    # Kahn's remainder may include downstream sites as well as the cycle itself.
    outgoing = defaultdict(list)
    indegree = {(e["process"], e["seq"]): 0 for e in events}
    previous = {}

    def edge(a, b):
        outgoing[a].append(b)
        indegree[b] += 1

    for event in events:
        pid, seq = event["process"], event["seq"]
        if pid in previous:
            edge((pid, previous[pid]), (pid, seq))
        previous[pid] = seq
    for row in rows:
        edge((row["sender"], row["send_seq"]), (row["recipient"], row["receive_seq"]))
    ready = deque(key for key in indegree if indegree[key] == 0)
    while ready:
        for child in outgoing[ready.popleft()]:
            indegree[child] -= 1
            if not indegree[child]:
                ready.append(child)
    if any(indegree.values()):
        limitations.add("Correlations conflict with local event order. Cyclic and downstream delivery links were withheld.")
        rows = [row for row in rows if not indegree[(row["recipient"], row["receive_seq"])]]
    return rows


def _profiles(doc, sources, streams):
    rows, keys = [], set()
    for profile in _list(doc, "profiles"):
        pid, method = _text(profile, "process"), _text(profile, "method")
        function = _text(profile, "function")
        if pid not in streams or method not in {"timed-calls", "call-count", "stack-samples"}:
            raise AtlasError("Unsupported profiling method or process")
        loc = _location(profile, sources)
        key = (pid, function, method, loc["source"], loc["line"])
        if key in keys:
            raise AtlasError("Repeated profile summary for the same method and site")
        keys.add(key)
        row = dict(process=pid, function=function, method=method, count=_int(profile, "count"), **loc)
        if method == "timed-calls":
            row.update(duration_ns=_int(profile, "duration_ns"), clock=_text(profile, "clock"))
            if row["count"] == 0 and row["duration_ns"]:
                raise AtlasError("Elapsed call duration requires a measured invocation")
        else:
            if "duration_ns" in profile:
                raise AtlasError("Only timed-calls can carry an elapsed duration")
            if method == "stack-samples":
                row.update(samples_taken=_int(profile, "samples_taken", 1), interval_ns=_int(profile, "interval_ns", 1))
                if row["count"] > row["samples_taken"]:
                    raise AtlasError("A frame can appear in at most one count per snapshot")
        rows.append(row)
    return sorted(rows, key=lambda r: (r["process"], r["function"], r["method"], r["source"], r["line"]))


def load_trace(path: Path, revision: str, *, repo: Optional[Path] = None, receipts=None) -> dict:
    """Read one run. With repo, also verify revision-scoped source bytes and line bounds."""
    from .evidence import artifact_receipt
    raw = Path(path).read_bytes()
    result = validate_trace(json.loads(raw), revision, repo=repo)
    if "timer_delivery" in result:
        result["timer_delivery"]["artifact"] = artifact_receipt(raw)
    has_dispatch = any("dispatch_site" in e for e in result["events"])
    if has_dispatch or receipts is not None:
        receipt = artifact_receipt(raw)
        if has_dispatch:
            result["dispatch_artifact"] = receipt
        if receipts is not None:
            receipts["trace"] = receipt
    return result


def validate_trace(document, revision, *, repo=None):
    doc = _object(document, "capture")
    version = doc.get("schema_version")
    if doc.get("kind") != "atlas-trace" or type(version) is not int or version not in (1, 2):
        raise AtlasError("Expected an atlas-trace capture with schema_version 1 or 2.")
    if not SHA.fullmatch(revision) or _text(doc, "revision") != revision:
        raise AtlasError("Trace revision differs from the selected full Git revision")
    sources = _source_map(doc, revision, repo)
    limitations = {f'{s["path"]} · {s["verification_note"]}' for s in sources.values() if "verification_note" in s}
    streams, events = _streams(doc, sources, limitations)
    deliveries = _deliveries(events, streams, limitations, require_connection=version == 2)
    spans = reconcile_spans(events, streams, limitations)
    applications = {(s["process"], s["id"]) for s in spans if "dispatch_site" in s}
    for event in events:
        if "span" in event and (event["process"], event["span"]["id"]) in applications:
            event["boundary"] = "dynamic application"
    if "workload_sha256" in doc and (not isinstance(doc["workload_sha256"], str) or not DIGEST.fullmatch(doc["workload_sha256"])):
        raise AtlasError("workload_sha256 must be a lowercase SHA-256 digest")
    from .timer_delivery import summarize
    timer_observations = summarize(events, spans, streams)
    from .runtime_activity import subscription_activity, write_observations
    return dict(subscriptions=subscription_activity(events, streams), write_observations=write_observations(events),
                schema_version=1, kind="atlas-runtime-view", revision=revision, scenario=_text(doc, "scenario"),
                producer=_text(doc, "producer"), runtime=_text(doc, "runtime"), run_id=_text(doc, "run_id"),
                sources=[sources[k] for k in sorted(sources)], processes=[streams[k] for k in sorted(streams)],
                events=events, deliveries=deliveries, profiles=_profiles(doc, sources, streams),
                **({"trace_schema_version": 2} if version == 2 else {}),
                **({"probe_manifest": {k:doc["probe_manifest"][k] for k in ("sha256","bytes")}} if "probe_manifest" in doc else {}),
                **({"spans": spans} if spans else {}),
                **({"timer_delivery": timer_observations} if timer_observations is not None else {}),
                **({"workload_sha256": doc["workload_sha256"]} if "workload_sha256" in doc else {}),
                limitations=sorted(limitations))


def command(args):
    from .cli import canonical, write_file
    from .runtime_view import render_runtime_document, render_runtime_text
    paths = [p for p in (args.file, args.html, args.cache) if p is not None]
    inodes = [(p.stat().st_dev, p.stat().st_ino) for p in paths if p.exists()]
    if len({p.resolve() for p in paths}) != len(paths) or len(set(inodes)) != len(inodes):
        raise AtlasError("Use different files for input capture, cache and output HTML.")
    revision = resolve(args.repo, args.ref)
    receipts = {}
    data = load_trace(args.file, revision, repo=args.repo, receipts=receipts)
    if args.compare_dispatch:
        data["dispatch_artifact"] = receipts["trace"]
    if args.compare_writes or args.compare_dispatch or getattr(args, "compare_timers", False):
        from .workspace import snapshot
        snap = snapshot(args.repo, revision, args.cache)
        if getattr(args, "compare_timers", False):
            from .timer_delivery import match_source
            match_source(data, snap)
        if args.compare_writes:
            from .runtime_activity import compare_writes
            data["write_comparison"] = compare_writes(data, snap)
        if args.compare_dispatch:
            from .dispatch import correlate
            data["dispatch"] = correlate(data, snap)
    if args.html:
        write_file(args.html, render_runtime_document(data))
    if args.format == "json":
        print(canonical(data), end="")
    elif args.format == "html":
        print(render_runtime_document(data), end="")
    else:
        print(render_runtime_text(data), end="")


def add_commands(sub):
    trace = sub.add_parser("trace", help="Inspect recorded IPC deliveries and per-process profiling measurements.")
    trace.add_argument("file", type=Path, help="Atlas runtime capture in JSON.")
    trace.add_argument("--repo", type=Path, default=Path("."))
    trace.add_argument("--ref", default="HEAD")
    trace.add_argument("--format", choices=("text", "json", "html"), default="text")
    trace.add_argument("--html", type=Path, metavar="FILE")
    trace.add_argument("--compare-dispatch", action="store_true", help="Match declared dispatch sites and implementations against this revision.")
    trace.add_argument("--compare-timers", action="store_true", help="Compare recorded timer settings and callback declarations with this Git revision.")
    trace.add_argument("--compare-writes", action="store_true", help="Compare reported write markers with recognized q statements in cited Git source.")
    trace.set_defaults(action=command)
