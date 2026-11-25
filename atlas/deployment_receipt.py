"""Compare an offline operator-supplied deployment receipt to the two modeled releases."""
from datetime import datetime
import json
from pathlib import Path
import re

from .evidence import artifact_receipt
from .release_inputs import label, repo_path
from .repository import AtlasError


def _hex(value, lengths):
    return isinstance(value, str) and len(value) in lengths and bool(re.fullmatch(r"[0-9a-f]+", value))


def _match(instance, row):
    digest = instance["release_sha256"]
    candidates = {side: row.get(side) for side in ("base", "head")}
    matches = [side for side, model in candidates.items()
               if model and model.get("complete") and digest == model.get("release_sha256")]
    for model in candidates.values():
        if (model and model.get("complete") and instance["build_revision"] == model["revision"]
                and model["release_sha256"] != digest):
            return "unverified", "The reported digest disagrees with the modeled inputs for the recorded build revision."
    if not instance["reload_history_complete"]:
        return "unverified", "The producer did not confirm a complete history of reloads since startup."
    if instance["reloads"]:
        return "unverified", "The producer recorded reloads after startup. The build digest alone cannot identify current q bindings."
    if matches:
        scope = "both Git endpoints" if len(matches) == 2 else "the " + matches[0] + " endpoint"
        return ("both" if len(matches) == 2 else matches[0]), f"The reported build digest matches the declared inputs at {scope}."
    if not all(model is None or model.get("complete") for model in candidates.values()):
        return "unverified", "Inventory gaps prevent a full comparison with the reported build."
    return "neither", "The reported build digest matches neither modeled release."


def attach(report, path):
    raw = Path(path).read_bytes()
    doc = json.loads(raw)
    if (not isinstance(doc, dict) or type(doc.get("schema_version")) is not int or doc["schema_version"] != 1
            or doc.get("kind") != "atlas-deployment-receipt"):
        raise AtlasError("Expected an atlas-deployment-receipt with schema_version 1.")
    when = doc.get("captured_at")
    try:
        if not isinstance(when, str) or "T" not in when or datetime.fromisoformat(when.replace("Z", "+00:00")).utcoffset() is None:
            raise ValueError
    except ValueError:
        raise AtlasError("Deployment receipt captured_at needs an ISO timestamp with a time zone.") from None
    entries = doc.get("instances")
    if not isinstance(entries, list) or not entries:
        raise AtlasError("A deployment receipt needs a nonempty list of instances.")
    by_process = {row["process"]: row for row in report["processes"]}
    seen = set()
    rows = []
    for item in entries:
        if not isinstance(item, dict) or not all(label(item.get(key)) for key in ("process", "instance")):
            raise AtlasError("Each deployment receipt entry needs a process and an instance.")
        process, instance = item["process"], item["instance"]
        if process not in by_process:
            raise AtlasError(f"Deployment receipt process {process!r} is absent from both revisions.")
        if (process, instance) in seen:
            raise AtlasError(f"Duplicate deployment receipt instance {instance!r} in {process!r}.")
        seen.add((process, instance))
        if not _hex(item.get("build_revision"), (40, 64)) or not _hex(item.get("release_sha256"), (64,)):
            raise AtlasError("Each receipt instance needs a full build_revision and release_sha256.")
        reloads = item.get("reloads")
        if (type(item.get("reload_history_complete")) is not bool or not isinstance(reloads, list)
                or not all(isinstance(r, dict) and repo_path(r.get("path")) and _hex(r.get("sha256"), (64,)) for r in reloads)):
            raise AtlasError("Each instance needs reload_history_complete and ordered reloads with path and sha256.")
        row = dict(instance=instance, captured_at=when, build_revision=item["build_revision"],
                   release_sha256=item["release_sha256"], reload_history_complete=item["reload_history_complete"],
                   reloads=[dict(path=r["path"], sha256=r["sha256"]) for r in reloads])
        row["match"], row["reason"] = _match(row, by_process[process])
        rows.append((process, instance, row))
    for process, instance, row in sorted(rows):
        by_process[process].setdefault("deployed", []).append(row)
    for process in by_process.values():
        instances = process.get("deployed", [])
        unresolved = [r["instance"] for r in instances if r["match"] in {"neither", "unverified"}]
        if unresolved:
            process["status"] = "uncertain"
            process["reasons"].append(dict(kind="instance-evidence", message=(
                f"The receipt leaves {len(unresolved)} of {len(instances)} reported instances outside a verified build comparison.")))
            process["advice"] = ("Review the recorded instance history, declared inputs and live bindings before "
                                 "choosing any restart or reload. The Git findings still apply to the compared source.")
        elif {"head", "base"} <= {r["match"] for r in instances}:
            process["reasons"].append(dict(kind="mixed-instance-builds", message="Reported instances match different release endpoints."))
            process["advice"] += " Review each instance separately during this mixed rollout."
    report["deployment_receipt"] = dict(captured_at=when, **artifact_receipt(raw))
