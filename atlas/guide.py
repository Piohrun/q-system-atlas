"""Validate the authored catalogue and walkthrough sections of .qatlas.json."""
from pathlib import PurePosixPath
import re

from .repository import AtlasError


def _text(value, where):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise AtlasError(f"{where} needs nonblank printable text")
    return value


def _object(value, allowed, where):
    if not isinstance(value, dict) or set(value) - allowed:
        raise AtlasError(f"Unexpected fields or object type in {where}")
    return value


def _list(value, where):
    if not isinstance(value, list):
        raise AtlasError(f"{where} must be an array")
    return [_text(x, where) for x in value]


def validate_guide(obj):
    result = {}
    for section in ("catalog", "tours"):
        values = obj.get(section, {})
        if not isinstance(values, dict):
            raise AtlasError(f"{section} must be an object in .qatlas.json")
        selected = {}
        for label, row in sorted(values.items()):
            where = f".qatlas.json {section}[{label!r}]"
            _text(label, where)
            if section == "catalog":
                _object(row, {"description", "owner", "aliases", "tests"}, where)
                selected[label] = {
                    k: _text(row[k], where) for k in ("description", "owner") if k in row
                }
                for k in ("aliases", "tests"):
                    selected[label][k] = sorted(set(_list(row.get(k, []), where + "." + k)))
            else:
                _object(row, {"description", "steps"}, where)
                if not isinstance(row.get("steps"), list) or not row["steps"]:
                    raise AtlasError(f"{where} needs at least one step")
                tour = {"steps": []}
                if "description" in row:
                    tour["description"] = _text(row["description"], where)
                for i, step in enumerate(row["steps"], 1):
                    field = f"{where} step {i}"
                    _object(step, {"path", "symbol", "description", "title"}, field)
                    normalized = {k: _text(step.get(k), field + "." + k) for k in ("path", "symbol", "description")}
                    path = PurePosixPath(normalized["path"])
                    if (path.is_absolute() or re.match(r"^[A-Za-z]:", normalized["path"]) or str(path) != normalized["path"] or ".." in path.parts
                            or "\\" in normalized["path"] or not normalized["path"].endswith(".q")):
                        raise AtlasError(f"{field} requires a repository-relative .q path")
                    if "title" in step:
                        normalized["title"] = _text(step["title"], field + ".title")
                    tour["steps"].append(normalized)
                selected[label] = tour
        result[section] = selected
    return result
