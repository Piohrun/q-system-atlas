"""Assemble a replay from per-process probe output and a revision-bound site map."""
import json
from pathlib import Path

from .evidence import artifact_receipt
from .repository import AtlasError, resolve
from .runtime import validate_trace
from .trace_segments import records as segment_records, unique_fields


def _required(row, key, owner):
    if not isinstance(row, dict) or key not in row:
        raise AtlasError(f"{owner} is missing {key}")
    return row[key]


def _source_site(row, sites):
    key = _required(row, "site", "Probe record")
    if not isinstance(key, str) or key not in sites:
        raise AtlasError(f"Unknown probe site {key!r}")
    location = sites[key]
    return {k: _required(location, k, "Source site") for k in ("source", "line")}


def _log_records(path):
    with path.open(encoding="utf-8") as stream:
        for number, raw in enumerate(stream, 1):
            if raw.strip():
                try:
                    row = json.loads(raw)
                except ValueError as exc:
                    raise AtlasError(f"{path.name}:{number}: {exc}") from exc
                yield path, number, row


def _read_stream(path, pid, sites, *, version=1):
    return _read_records(_log_records(path), pid, sites, version)


def _read_records(records, pid, sites, version):
    events, profiles = [], []
    last, finish = 0, None
    for path, number, row in records:
        try:
            if finish is not None:
                raise AtlasError("Unexpected record after finish")
            kind = _required(row, "record", "Probe record")
            if kind == "finish":
                finish = {k: _required(row, k, "Finish") for k in ("last_seq", "dropped")}
            elif kind in ("event", "event-v2"):
                expected = "event-v2" if version == 2 else "event"
                if kind != expected:
                    raise AtlasError(f"Manifest schema_version {version} requires raw {expected} records.")
                if version == 1 and "connection" in row:
                    raise AtlasError("A raw connection generation requires a v2 manifest and event-v2 records.")
                event = {k: _required(row, k, "Event") for k in ("kind", "seq", "topic")}
                if type(event["seq"]) is not int or event["seq"] <= last:
                    raise AtlasError("Expected increasing positive process-local sequence numbers")
                last = event["seq"]
                for k in ("peer", "correlation", "rows", "span", "within", "dispatch_result_type", "timer"):
                    if row.get(k) is not None:
                        event[k] = row[k]
                if "connection" in row:
                    event["connection"] = row["connection"]
                loc = _source_site(row, sites)
                site = sites[row["site"]]
                if "write" in site:
                    event["write"] = site["write"]
                if "implementation" in site:
                    declared = site["implementation"]
                    event["implementation"] = {k: _required(declared, k, "Declared implementation")
                                               for k in ("source", "line")}
                    event["implementation"].update({k: declared[k] for k in ("name", "column") if k in declared})
                if "dispatch_site" in site:
                    declared = site["dispatch_site"]
                    if not isinstance(declared, dict) or "q_type" in declared:
                        raise AtlasError("The dispatch map declares a source anchor. Supply the observed q_type on the event.")
                    event["dispatch_site"] = dict(declared, q_type=_required(row, "q_type", "Dispatch event"))
                elif row.get("q_type") is not None:
                    raise AtlasError("A measured dispatch operand type needs a declared dispatch site.")
                events.append(dict(event, process=pid, **loc))
            elif kind == "profile":
                profile = {k: row[k] for k in ("method", "function", "count", "duration_ns", "clock",
                                                "samples_taken", "interval_ns") if k in row}
                profiles.append(dict(profile, process=pid, **_source_site(row, sites)))
            else:
                raise AtlasError(f"Unrecognized probe record {kind!r}")
        except ValueError as exc:
            raise AtlasError(f"{path.name}:{number}: {exc}") from exc
    return dict(complete=finish is not None, **(finish or {"last_seq": last, "dropped": 0})), events, profiles


def build_capture(spec_path, repo, revision, *, output=None):
    spec_path = Path(spec_path).resolve()
    raw_spec = spec_path.read_bytes()
    spec = json.loads(raw_spec, object_pairs_hook=unique_fields)
    version = spec.get("schema_version") if isinstance(spec, dict) else None
    if type(version) is not int or version not in (1, 2):
        raise AtlasError("The probe manifest requires schema_version 1 or 2.")
    capture = {k: _required(spec, k, "Probe manifest") for k in ("revision", "scenario", "runtime", "producer", "run_id", "sources")}
    capture.update(schema_version=version, kind="atlas-trace", processes=[], events=[], profiles=[])
    if "workload_sha256" in spec:
        capture["workload_sha256"] = spec["workload_sha256"]
    sites = _required(spec, "sites", "Probe manifest")
    streams = _required(spec, "streams", "Probe manifest")
    if not isinstance(sites, dict) or not isinstance(streams, list):
        raise AtlasError("The probe manifest requires a sites object and a streams array")
    occupied_paths, occupied_files = set(), set()

    def reserve(path):
        resolved = path.resolve()
        inode = None
        if resolved.exists():
            st = resolved.stat()
            inode = st.st_dev, st.st_ino
        if resolved in occupied_paths or (inode is not None and inode in occupied_files):
            raise AtlasError("Use distinct paths for the probe manifest, logs and capture output.")
        occupied_paths.add(resolved)
        if inode is not None:
            occupied_files.add(inode)
        return resolved

    reserve(spec_path)
    if output:
        reserve(Path(output))

    def log_path(item):
        log = _required(item, "log", "Recording file")
        if not isinstance(log, str) or not log:
            raise AtlasError("Each recording file needs a log filename.")
        return reserve(spec_path.parent / log)

    for stream in streams:
        pid, label = (_required(stream, k, "Stream") for k in ("id", "label"))
        if "segments" in stream:
            parts = stream["segments"]
            if version != 2 or "log" in stream or not isinstance(parts, list) or not parts:
                raise AtlasError("Supply either a single log or a nonempty segment list in a v2 probe manifest.")
            paths = [log_path(part) for part in parts]
            summaries = []
            rows = segment_records(parts, paths, pid, capture["run_id"], summaries)
            _, events, profiles = _read_records(rows, pid, sites, version)
            status = dict(complete=summaries[-1]["complete"], last_seq=summaries[-1]["last_seq"],
                          dropped=sum(s["dropped"] for s in summaries), segments=summaries)
            if "probe_manifest" not in capture:
                capture["probe_manifest"] = artifact_receipt(raw_spec)
        else:
            status, events, profiles = _read_stream(log_path(stream), pid, sites, version=version)
        capture["processes"].append(dict(status, id=pid, label=label))
        capture["events"].extend(events)
        capture["profiles"].extend(profiles)
    validate_trace(capture, revision, repo=repo)
    return capture


def command(args):
    from .cli import canonical, write_file
    capture = build_capture(args.manifest, args.repo, resolve(args.repo, args.ref), output=args.output)
    if args.output:
        write_file(args.output, canonical(capture))
    else:
        print(canonical(capture), end="")


def add_commands(sub):
    cmd = sub.add_parser("import-trace", help="Assemble per-process JSONL logs into a verified runtime capture.")
    cmd.add_argument("manifest", type=Path, help="Revision, source digests, site map and log files for this run.")
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--ref", default="HEAD")
    cmd.add_argument("--output", type=Path, help="Save the validated trace as JSON. Defaults to stdout.")
    cmd.set_defaults(action=command)
