"""Read q recording coverage from immutable attachments, including runs with no event rows."""
from collections import defaultdict
import json
from pathlib import Path

from .evidence_store import open_store, select_snapshot
from .repository import AtlasError

CONDITIONS = ("producer", "runtime", "scenario", "workload_sha256")


def totals(stream):
    return dict(attempted=stream["last_seq"], recorded=stream["last_seq"] - stream["missing"],
                missing=stream["missing"], reported_drops=stream["dropped"], complete=stream["complete"])


def process_coverage(pid, observations, limit, offset):
    labels = sorted({stream["label"] for _, stream in observations})
    reports = [dict(attachment_id=attachment["attachment_id"], totals=totals(stream),
                    indexed_segments=len(stream["segments"]) if "segments" in stream else None)
               for attachment, stream in observations]
    result = dict(process=pid, labels=labels, observations=reports, totals=None, segments=[], limitations=[])
    if len(labels) != 1 or len({tuple(a.get(key) for key in CONDITIONS) for a, _ in observations}) != 1:
        result["status"] = "incompatible recording conditions"
        result["limitations"].append("The process label or run conditions differ between these attachments.")
        return result
    segmented = [(a, s) for a, s in observations if "segments" in s]
    if not segmented:
        result["status"] = "individual process summaries"
        result["limitations"].append("Per-segment receipts are unavailable in these stored observations.")
        if len(observations) == 1:
            result["totals"] = totals(observations[0][1])
            if not observations[0][1]["complete"]:
                result["limitations"].append("Later attempts and losses are unknown.")
        return result
    if len(segmented) != len(observations):
        result["limitations"].append("Only the attachments with segment receipts contribute to the verified prefix.")
    # Choose the longest candidate then prove that each overlapping segment agrees with it.
    # No attachment order, system clock or artifact name supplies a temporal ordering.
    _, longest = max(segmented, key=lambda pair: len(pair[1]["segments"]))
    parts = longest["segments"]
    for _, stream in segmented:
        for ordinal, (candidate, reference) in enumerate(zip(stream["segments"], parts), 1):
            if candidate != reference:
                result["status"] = "conflicting segments"
                result["conflict"] = dict(segment=ordinal, claims=[
                    dict(attachment_id=a["attachment_id"], segment=s["segments"][ordinal-1])
                    for a, s in segmented if len(s["segments"]) >= ordinal])
                result["limitations"].append("Stored claims for an overlapping segment differ. Consult the individual raw receipts.")
                return result
    result.update(status="finished recording" if longest["complete"] else "checkpointed prefix",
                  totals=totals(longest), segment_count=len(parts), offset=offset, limit=limit)
    for part in parts[offset:offset + limit]:
        supporting = [a["attachment_id"] for a, s in segmented if len(s["segments"]) >= part["segment"]]
        result["segments"].append(dict(part, attachment_ids=supporting))
    if not longest["complete"]:
        result["limitations"].append("Later attempts and losses are unknown.")
    return result


def from_store(store, project, revision, run, *, rules=None, process=None, limit=50, offset=0):
    if not run or not 1 <= limit <= 500 or offset < 0:
        raise AtlasError("Supply a run ID, a segment page size from 1 to 500 and a nonnegative offset.")
    by_process = defaultdict(list)
    attachments = []
    with open_store(store) as conn:
        conn.execute("BEGIN")
        snap = select_snapshot(conn, project, revision, rules)
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='observed_artifacts'").fetchone():
            for row in conn.execute("SELECT summary FROM observed_artifacts WHERE snapshot_id=? AND category='trace' "
                                    "ORDER BY attachment_id", (snap["snapshot_id"],)):
                a = json.loads(row["summary"])
                if a.get("run_id") != run:
                    continue
                streams = [s for s in a["processes"] if process is None or s["id"] == process]
                if streams:
                    meta = {k: a[k] for k in ("attachment_id", "receipts", "probe_manifest", *CONDITIONS) if k in a}
                    attachments.append(meta)
                    for s in streams:
                        by_process[s["id"]].append((meta, s))
    return dict(schema_version=1, kind="atlas-trace-coverage", project=project, revision=revision,
                rules=snap["rules"], run_id=run, attachments=attachments,
                processes=[process_coverage(pid, by_process[pid], limit, offset) for pid in sorted(by_process)])


def format_text(data):
    lines = [f'{data["project"]} · {data["revision"]} · run {data["run_id"]}']
    if not data["processes"]:
        lines.append("No matching process recording in this source snapshot.")
    for p in data["processes"]:
        lines.append(f'{p["process"]} · {p["status"]} · {len(p["observations"])} attachment(s)')
        if p["totals"]:
            t = p["totals"]
            lines.append(f'  {t["attempted"]} attempts, {t["recorded"]} events recorded, {t["missing"]} missing, '
                         f'{t["reported_drops"]} producer-reported drops. Finalized: {t["complete"]}.')
        for part in p["segments"]:
            lo, hi = part["first_seq"], part["last_seq"]
            positions = f'attempts {lo}–{hi}' if lo <= hi else f'no attempts after {hi}'
            lines.append(f'  Segment {part["segment"]} · {positions} · SHA-256 {part["artifact"]["sha256"]}')
        if p.get("segment_count", 0) > len(p["segments"]):
            lines.append(f'  Showing {len(p["segments"])} of {p["segment_count"]} verified segments from offset {p["offset"]}.')
        if "conflict" in p:
            lines.append(f'  Conflicting claims at segment {p["conflict"]["segment"]}.')
        lines.extend("  " + message for message in p["limitations"])
    return "\n".join(lines)


def command(args):
    from .cli import canonical
    from .render import safe_text
    data = from_store(args.store, args.project, args.revision, args.run, rules=args.rules,
                      process=args.process, limit=args.limit, offset=args.offset)
    if args.format == "json":
        print(canonical(data), end="")
    else:
        print(safe_text(format_text(data)))


def add_commands(sub):
    cmd = sub.add_parser("trace-coverage", help="Find a stored run and reconcile overlapping q checkpoint receipts.")
    cmd.add_argument("run", help="Exact recorded run ID.")
    cmd.add_argument("--store", required=True, type=Path)
    cmd.add_argument("--project", required=True)
    cmd.add_argument("--revision", required=True, help="Full indexed Git revision.")
    cmd.add_argument("--rules", help="Select a rules fingerprint for a revision indexed more than once.")
    cmd.add_argument("--process", help="Restrict to one exact q process instance.")
    cmd.add_argument("--limit", type=int, default=50, help="Segment receipts per process, up to 500.")
    cmd.add_argument("--offset", type=int, default=0)
    cmd.add_argument("--format", choices=("text", "json"), default="text")
    cmd.set_defaults(action=command)
