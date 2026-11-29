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


# The names a resQ run writes into its -outDir.
RESULT_FILES = (("report", "test-results.json"), ("coverage", "coverage.json"), ("mutation", "mutation-report.json"))


def _results_directory(side, directory, fields):
    """Use the artifacts present in one resQ output directory for a revision."""
    directory = Path(directory)
    if not directory.is_dir():
        raise AtlasError(f"The {side} results directory does not exist: {directory}")
    found = {key: directory / name for key, name in RESULT_FILES if (directory / name).is_file()}
    if not found:
        raise AtlasError(f"The {side} results directory {directory} holds none of "
                         + ", ".join(name for _, name in RESULT_FILES) + ".")
    if "coverage" in found and "report" not in found:
        raise AtlasError(f"{found['coverage']} needs the test-results.json from the same resQ run beside it.")
    for key, path in found.items():
        if key in fields:
            raise AtlasError(f"Set the {side} {key} with --{side}-results or its own flag once.")
        fields[key] = path


def review_inputs(args):
    paths = {side: {key: path for key in FLAG_FIELDS
                    if (path := getattr(args, f"{side}_{key}", None)) is not None}
             for side in SIDES}
    for side in SIDES:
        if (directory := getattr(args, f"{side}_results", None)) is not None:
            _results_directory(side, directory, paths[side])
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
