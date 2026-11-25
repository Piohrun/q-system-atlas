"""Resolve the per-revision artifacts declared for an offline review."""
import json
from pathlib import Path

from .evidence import _id, _object, artifact_receipt
from .repository import AtlasError


SIDES = ("base", "head")
FLAG_FIELDS = ("report", "coverage", "junit", "mutation", "mutation_receipt", "state", "trace")


def _unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise AtlasError(f"Duplicate evidence manifest field {key!r}.")
        fields[key] = value
    return fields


def _check_keys(fields, allowed, location):
    if extra := sorted(fields.keys() - set(allowed)):
        raise AtlasError(f"Unknown evidence manifest field in {location}: {extra[0]!r}.")


def review_inputs(args):
    paths = {side: {key: path for key in FLAG_FIELDS
                    if (path := getattr(args, f"{side}_{key}", None)) is not None}
             for side in SIDES}
    path = getattr(args, "evidence_manifest", None)
    if path is None:
        return paths, None
    path = path.resolve()
    raw = path.read_bytes()
    document = _object(json.loads(raw, object_pairs_hook=_unique_fields), "evidence manifest")
    _check_keys(document, (*SIDES, "schema_version"), "root")
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise AtlasError("The evidence manifest requires schema_version 1.")
    for side in SIDES:
        fields = _object(document.get(side, {}), f"evidence manifest {side}")
        _check_keys(fields, (*FLAG_FIELDS, "benchmark_report"), side)
        for key, value in fields.items():
            label = f"{side}.{key}"
            if key in paths[side]:
                raise AtlasError(f"Set {label} in the evidence manifest or by flag once.")
            entry = Path(_id(value, label))
            paths[side][key] = path.parent / entry
    return paths, artifact_receipt(raw)
