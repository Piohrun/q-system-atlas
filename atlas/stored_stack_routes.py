"""Read sampled-call evidence from two retained snapshots in one read-only SQLite transaction."""
from collections import Counter
import json
import re

from .evidence_store import open_store, select_snapshot
from .profile_runs import SIDES
from .repository import AtlasError
from .stack_routes import CONDITIONS, MAX_INPUT_BYTES, MAX_RUNS_PER_SIDE, compare_indexes


def read_index(conn, snapshot_id, attachment):
    meta = {k:attachment.get(k) for k in ("run_id","process",*CONDITIONS,"workload_sha256","observed","empty","missing")}
    meta.update(artifact=attachment["receipts"]["stack_samples"],failed=len(attachment["failed"]))
    counts, sites, uncertain = Counter(), {}, set()
    # Older snapshots kept the role on positive sampled calls only. Earlier still,
    # the store retained frame counts but no adjacency information at all.
    roles = {meta["label"]} if meta.get("label") else set()
    cursor = conn.execute("SELECT row_json FROM observed_rows WHERE snapshot_id=? AND attachment_id=? ORDER BY ordinal",
                          (snapshot_id, attachment["attachment_id"]))
    for record, in cursor:
        row = json.loads(record)
        detail = row["details"]
        if row["kind"] == "sampled frame":
            name = row["subject"]
            if row["site"] and row["basis"] == "matched literal q function":
                key = row["site"]["path"], name
                sites[key] = dict(line=detail["line"], column=detail["col"]+1, sha256=detail["text_sha256"])
            elif name != "(unnamed frame)":
                uncertain.add((detail.get("mapped_path"), name.removeprefix("..")))
        elif row["kind"] == "sampled call":
            caller = detail["caller_site"]["path"], detail["caller"]
            callee = detail["callee_site"]["path"], detail["callee"]
            counts[caller,callee] = detail["adjacent"]
            roles.add(detail["role"])
    if len(roles) > 1:
        raise AtlasError("One stored native capture reports conflicting process roles.")
    meta["label"] = next(iter(roles), None)
    available = attachment.get("stack_routes_version") == 1 or bool(counts)
    return dict(meta=meta, counts=counts, sites=sites, uncertain=uncertain, adjacency_recorded=available)


def select_runs(conn, snap, workload, role):
    selected, excluded, limits = [], Counter(), []
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='observed_artifacts'").fetchone():
        return selected, excluded, limits
    sql = "SELECT summary FROM observed_artifacts WHERE snapshot_id=? AND category='stack samples' ORDER BY attachment_id"
    size = 0
    for record, in conn.execute(sql, (snap["snapshot_id"],)):
        attachment = json.loads(record)
        if not attachment.get("workload_sha256"):
            excluded["unknown workload"] += 1
            continue
        if attachment["workload_sha256"] != workload:
            excluded["different workload"] += 1
            continue
        if role and attachment.get("label") and attachment["label"] != role:
            excluded["different role"] += 1
            continue
        receipt = attachment["receipts"]["stack_samples"]
        # Older writers only supplied the role on sampled-call rows. Read those
        # before role selection, but never expand an individually oversized capture.
        if receipt["bytes"] > MAX_INPUT_BYTES:
            raise AtlasError("A stored native capture exceeds 128 MiB.")
        run = read_index(conn, snap["snapshot_id"], attachment)
        recorded_role = run["meta"]["label"]
        if role and recorded_role != role:
            excluded["different role" if recorded_role else "unknown role"] += 1
            continue
        if not run["adjacency_recorded"]:
            limits.append(f'{attachment["run_id"]}: the stored capture has no verified record of adjacent-frame coverage.')
        if not recorded_role:
            limits.append(f'{attachment["run_id"]}: the stored capture has no verifiable process role.')
        selected.append(run)
        size += receipt["bytes"]
        if len(selected) > MAX_RUNS_PER_SIDE or size > MAX_INPUT_BYTES:
            raise AtlasError("The selected stored cohort exceeds the native stack comparison limits. Narrow the workload or role.")
    if excluded["unknown workload"] or excluded["unknown role"]:
        limits.append("Some stored native captures lack the workload or role needed to decide whether they belong to this cohort.")
    selected.sort(key=lambda r: (r["meta"]["run_id"], r["meta"]["process"], r["meta"]["artifact"]["sha256"]))
    return selected, excluded, sorted(limits)


def from_store(path, project, base, head, workload, *, role=None, base_rules=None, head_rules=None):
    if not isinstance(workload,str) or not re.fullmatch("[0-9a-f]{64}", workload):
        raise AtlasError("Use a full lowercase workload SHA-256 digest.")
    revisions = dict(base=base, head=head)
    runs, rules, exclusions, limits = {}, {}, {}, []
    with open_store(path) as conn:
        conn.execute("BEGIN")
        for side, fingerprint in zip(SIDES,(base_rules, head_rules)):
            snap = select_snapshot(conn, project, revisions[side], fingerprint)
            rules[side] = snap["rules"]
            runs[side], excluded, reasons = select_runs(conn, snap, workload, role)
            exclusions[side] = dict(excluded)
            limits.extend(f"{side.title()} · {reason}" for reason in reasons)
    if sum(r["meta"]["artifact"]["bytes"] for series in runs.values() for r in series) > MAX_INPUT_BYTES:
        raise AtlasError("Paired native stack inputs exceed 128 MiB.")
    if rules["base"] != rules["head"]:
        limits.append("The source snapshots use different analyzer rules.")
    model = compare_indexes(runs, revisions, workload, limits)
    model["store_selection"] = dict(project=project, rules=rules, role=role, excluded=exclusions)
    return model
