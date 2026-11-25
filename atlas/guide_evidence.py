"""Check which offline explanations still match their reviewed process inputs."""
import json
from pathlib import Path

from .deployment_receipt import _hex
from .evidence import artifact_receipt
from .release_inputs import label, repo_path
from .repository import AtlasError


LAYERS = {"topology": "topology_sha256", "syntax": "semantic_sha256", "contract": "contract_sha256"}


def check(path, review):
    raw = Path(path).read_bytes()
    doc = json.loads(raw)
    if (not isinstance(doc, dict) or type(doc.get("schema_version")) is not int or doc["schema_version"] != 1
            or doc.get("kind") != "atlas-guide-evidence" or not isinstance(doc.get("guides"), list)):
        raise AtlasError("Expected atlas-guide-evidence version 1 with a guides array.")
    release = review["release_impact"]
    versions = {name: release["algorithm"] for name in LAYERS}
    versions["topology"] = review["map_delta"]["algorithm"]
    process_models = {row["process"]: row for row in release["processes"]}
    scopes = {row["name"]: row for row in review["map_delta"]["scopes"] if row["scope_kind"] == "process"}
    results = {}
    for entry in doc["guides"]:
        if (not isinstance(entry, dict) or not all(label(entry.get(k)) for k in ("id", "process", "algorithm"))
                or not isinstance(entry.get("layer"), str) or entry["layer"] not in LAYERS
                or not repo_path(entry.get("path")) or not _hex(entry.get("sha256"), (64,))
                or not _hex(entry.get("reviewed_revision"), (40, 64))):
            raise AtlasError("Guide needs id, path, process, layer, algorithm, reviewed_revision and sha256.")
        ident, process, layer = entry["id"], entry["process"], entry["layer"]
        if ident in results:
            raise AtlasError(f"Duplicate guide id {ident!r}.")
        endpoint = process_models.get(process, {}).get("head")
        fingerprint = endpoint.get(LAYERS[layer]) if endpoint else None
        if layer == "topology":
            scope = scopes.get(process, {}).get("head") or {}
            incomplete = bool(scope.get("gap_count") or scope.get("limited") or not scope.get("present"))
        else:
            incomplete = not endpoint or not endpoint["complete"] or bool(endpoint.get("analysis_gap_count"))
        if not endpoint:
            status, reason = "needs-review", "The process is absent from the candidate revision."
        elif entry["algorithm"] != versions[layer]:
            status, reason = "unverified", "The saved fingerprint uses a different analysis algorithm."
        elif not fingerprint:
            status, reason = "unverified", "No fingerprint is available for this scope."
        elif fingerprint != entry["sha256"]:
            status, reason = "needs-review", f"The {layer} fingerprint differs from the reviewed one."
        elif incomplete:
            status, reason = "unverified", "The known fingerprint matches. The candidate still has evidence gaps."
        else:
            status, reason = "match", "The reviewed fingerprint matches the candidate."
        results[ident] = dict(id=ident, path=entry["path"], process=process, layer=layer,
                              reviewed_revision=entry["reviewed_revision"], reviewed_sha256=entry["sha256"],
                              candidate_sha256=fingerprint, status=status, reason=reason,
                              evidence_incomplete=incomplete)
    return dict(schema_version=1, revision=review["head"], artifact=artifact_receipt(raw),
                guides=sorted(results.values(), key=lambda row: (row["status"] == "match", row["id"])))


def render(model):
    from .map_release_view import process_anchor
    from .render import _h
    rows = []
    for row in model["guides"][:100]:
        process = _h(row["process"])
        if row["candidate_sha256"]:
            process = f'<a href="#{process_anchor(row["process"])}">{process}</a>'
        rows.append(f'<li><strong>{_h(row["id"])}</strong> · <code>{_h(row["path"])}</code>'
                    f' · {process} · {_h(row["reason"])} '
                    f'<small>Reviewed at {_h(row["reviewed_revision"][:12])}</small></li>')
    extra = f'<p>Showing 100 of {len(model["guides"])} guides. All are in the review JSON.</p>' if len(model["guides"]) > 100 else ""
    return '<section id="guide-evidence"><h2>Guide freshness</h2><ul>' + "".join(rows) + '</ul>' + extra + '</section>'
