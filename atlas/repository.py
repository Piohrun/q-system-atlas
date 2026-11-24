"""Read committed blobs without checking out a revision or loading a q program."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess


class AtlasError(ValueError):
    """A user-facing input or tooling error."""


@dataclass(frozen=True)
class Entry:
    mode: str
    oid: str
    size: int
    path: str


def command(repo, *args):
    # Do not fetch missing promised objects when reviewing a partial clone offline.
    # A caller in a Git hook may have GIT_DIR or GIT_OBJECT_DIRECTORY for a different repo.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    return {"args": ["git", "--no-replace-objects", "-C", str(repo), *args], "env": env}


def git(repo, *args):
    proc = subprocess.run(**command(repo, *args), capture_output=True)
    if proc.returncode:
        raise AtlasError(proc.stderr.decode(errors="replace").strip() or "Git object unavailable")
    return proc.stdout


def resolve(repo: Path, ref: str) -> str:
    return git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def entries(repo, revision):
    records = git(repo, "ls-tree", "-lrz", "--full-tree", revision)
    result = []
    for record in records.split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        if not (path.endswith(b".q") or path == b".qatlas.json"):
            continue
        mode, kind, oid, size = meta.split()
        if kind == b"blob":
            try:
                decoded = path.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AtlasError(f"Source path is not UTF-8: {path!r}") from exc
            result.append(Entry(mode.decode(), oid.decode(), int(size), decoded))
    return sorted(result, key=lambda entry: entry.path)


@contextmanager
def blob_reader(repo):
    with subprocess.Popen(**command(repo, "cat-file", "--batch"), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        def read(oid):
            proc.stdin.write((oid + "\n").encode("ascii"))
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[:2] != [oid.encode(), b"blob"]:
                raise AtlasError(f"Git blob {oid} is unavailable locally")
            data = proc.stdout.read(int(header[2]))
            if len(data) != int(header[2]) or proc.stdout.read(1) != b"\n":
                raise AtlasError(f"Incomplete Git blob {oid}")
            return data
        try:
            yield read
        finally:
            proc.stdin.close()


def manifest(data):
    if data is None:
        return {"processes": {}, "capabilities": {}}
    try:
        obj = json.loads(data)
    except (ValueError, UnicodeError) as exc:
        raise AtlasError(f"Invalid .qatlas.json: {exc}") from exc
    if not isinstance(obj, dict) or type(obj.get("schema_version")) is not int or obj["schema_version"] != 1:
        raise AtlasError(".qatlas.json requires schema_version 1")
    if set(obj) - {"schema_version", "processes", "capabilities"}:
        raise AtlasError("Unknown section in .qatlas.json")
    result = {}
    for key in ("processes", "capabilities"):
        rules = obj.get(key, {})
        if not isinstance(rules, dict) or not all(
            name and isinstance(patterns, list) and patterns and
            all(isinstance(p, str) and p for p in patterns) for name, patterns in rules.items()
        ):
            raise AtlasError(f"Each {key} entry in .qatlas.json needs a name and a list of patterns")
        result[key] = rules
    return result
