"""Check explicit cross-repository contract pins from locally supplied Atlas reviews."""
import json
from pathlib import Path

from .deployment_receipt import _hex
from .evidence import artifact_receipt
from .release_inputs import label, repo_path
from .repository import AtlasError


def validate(value):
    if not isinstance(value, dict):
        raise AtlasError("external_contracts must be an object of named pins.")
    result = {}
    for alias, pin in value.items():
        if (not label(alias) or not isinstance(pin, dict) or set(pin) != {"project", "process", "contract", "sha256"}
                or not all(label(pin[key]) for key in ("project", "process", "contract"))
                or not _hex(pin["sha256"], (64,))):
            raise AtlasError("Each external contract pin needs project, process, contract and sha256.")
        result[alias] = pin
    return result


def _read(project, path):
    raw = Path(path).read_bytes()
    doc = json.loads(raw)
    if (not isinstance(doc, dict) or not _hex(doc.get("head"), (40, 64))
            or not isinstance(doc.get("release_impact"), dict) or doc["release_impact"].get("head") != doc["head"]
            or not isinstance(doc["release_impact"].get("wire_artifacts"), dict)):
        raise AtlasError(f"Expected Atlas review JSON with a wire artifact inventory for {project!r}.")
    model = doc["release_impact"]["wire_artifacts"].get("head")
    if not isinstance(model, list):
        raise AtlasError("Upstream review must include its candidate wire artifacts.")
    entries = {}
    for row in model:
        if (not isinstance(row, dict) or not all(label(row.get(k)) for k in ("process", "contract"))
                or "sha256" not in row or (row["sha256"] is not None and not _hex(row["sha256"], (64,)))
                or ("path" in row and not repo_path(row["path"]))):
            raise AtlasError(f"Malformed wire artifact in upstream review for {project!r}.")
        key = row["process"], row["contract"]
        if key in entries:
            raise AtlasError(f"Duplicate wire artifact in upstream review for {project!r}.")
        entries[key] = {"sha256": row["sha256"], "path": row.get("path")}
    return dict(revision=doc["head"], artifact=artifact_receipt(raw), entries=entries)


def attach(report, snapshot, upstream):
    from .release_impact import flag_incomplete

    sources = {}
    for project, path in upstream:
        if not label(project) or project in sources:
            raise AtlasError("Supply each upstream project name once.")
        sources[project] = _read(project, path)
    checks = []
    for process, declaration in sorted(snapshot.config.get("release_inputs", {}).items()):
        for alias, pin in sorted(declaration.get("external_contracts", {}).items()):
            source = sources.get(pin["project"])
            key = pin["process"], pin["contract"]
            artifact = (source["entries"].get(key) or {}) if source else {}
            digest = artifact.get("sha256")
            if digest is None:
                status = "unverified"
                message = f'External contract {alias}: candidate artifact unavailable from {pin["project"]}.'
            elif digest == pin["sha256"]:
                status = "matches-pin"
                message = f'External contract {alias}: candidate artifact matches the pinned bytes.'
            else:
                status = "contract-review"
                message = f'External contract {alias}: candidate artifact differs from the pin. Check compatibility.'
            checks.append(dict(process=process, alias=alias, pin=pin, status=status, reason=message,
                               upstream_revision=source["revision"] if source else None,
                               upstream_sha256=digest, upstream_path=artifact.get("path")))
    if checks or sources:
        report["upstream_contracts"] = dict(checks=checks, upstream={project: dict(revision=source["revision"],
                                                    artifact=source["artifact"]) for project, source in sources.items()})
    by_process = {row["process"]: row for row in report["processes"]}
    for check in checks:
        if check["status"] == "matches-pin":
            continue
        row = by_process[check["process"]]
        row["reasons"].append(dict(kind="external-contract", message=check["reason"]))
        if check["status"] == "unverified":
            flag_incomplete(row, "Verify the upstream contract artifact before choosing a release action.")
        elif row["status"] in {"no-known-change", "layout-only", "reload-review", "uncertain"}:
            row["status"] = "contract-review"
            row["advice"] = "Check the upstream wire contract with the producer and coordinate rollout order."


def render(model):
    from .map_release_view import process_anchor
    from .render import _h
    rows = []
    for check in model["checks"][:100]:
        process = check["process"]
        link = f'<a href="#{process_anchor(process)}">{_h(process)}</a>'
        supplier = check["pin"]["project"] + " / " + check["pin"]["process"] + " / " + check["pin"]["contract"]
        revision = check["upstream_revision"]
        stamp = f' · upstream {_h(revision[:12])}' if revision else ''
        location = f' · <code>{_h(check["upstream_path"])}</code>' if check["upstream_path"] else ""
        rows.append(f'<li>{link} · {_h(supplier)} · {_h(check["reason"])}{stamp}{location}</li>')
    extra = '<p>Additional contracts are in the review JSON.</p>' if len(model["checks"]) > 100 else ""
    if not rows:
        return ""
    return '<section id="external-contracts"><h2>Cross-repository contract pins</h2><ul>' + "".join(rows) + '</ul>' + extra + '</section>'
