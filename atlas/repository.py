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


def source_skip_reason(entry):
    if entry.mode == "120000" or entry.size > 4 * 1024 * 1024:
        return "Symbolic link or source over 4 MiB. This file was skipped."
    return None


def decode_q_source(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if "\x00" in text else text


INVALID_SOURCE = "Source must have no NUL bytes and must be UTF-8 through the end of the script."


def command(repo, *args):
    # Do not fetch missing promised objects when reviewing a partial clone offline.
    # A caller in a Git hook may have GIT_DIR or GIT_OBJECT_DIRECTORY for a different repo.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    return {"args": ["git", "--no-replace-objects", "-C", str(repo), *args], "env": env}


def git(repo, *args):
    proc = subprocess.run(**command(repo, *args), capture_output=True)
    if proc.returncode:
        raise AtlasError(proc.stderr.decode(errors="replace").strip() or "Git object unavailable")
    return proc.stdout


def resolve(repo: Path, ref: str) -> str:
    proc = subprocess.run(**command(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"), capture_output=True)
    if proc.returncode:
        detail = proc.stderr.decode(errors="replace").strip()
        if "not a git repository" in detail:
            raise AtlasError(f"{repo} is not inside a Git repository. Pass the checkout with --repo.")
        hint = ""
        shallow = subprocess.run(**command(repo, "rev-parse", "--is-shallow-repository"), capture_output=True)
        if shallow.returncode == 0 and shallow.stdout.strip() == b"true":
            hint = " This is a shallow clone: fetch the commit first, for example with a full-depth CI checkout."
        raise AtlasError(f"Cannot resolve {ref!r} to a commit in {repo}.{hint}" + (f" Git said: {detail}" if detail else ""))
    return proc.stdout.decode().strip()


def merge_base(repo: Path, target: str, head: str) -> str:
    """Return the commit a branch review starts from: the best common ancestor of target and head."""
    commits = [resolve(repo, ref) for ref in (target, head)]
    proc = subprocess.run(**command(repo, "merge-base", *commits), capture_output=True)
    found = proc.stdout.decode().strip()
    if proc.returncode or not found:
        raise AtlasError(f"{target!r} and {head!r} have no common ancestor in {repo}. "
                         "Fetch the target branch's history or choose the base commit with --base.")
    return found


def entries(repo, revision):
    # A long ls-tree asks Git for the size of every file. Select the q paths
    # first so unrelated missing blobs in a partial clone need no transport.
    records = git(repo, "ls-tree", "-rz", "--full-tree", revision)
    selected = []
    for record in records.split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        if not (path.endswith(b".q") or path == b".qatlas.json"):
            continue
        mode, kind, oid = meta.split()
        if kind == b"blob":
            try:
                decoded = path.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AtlasError(f"Source path is not UTF-8: {path!r}") from exc
            selected.append((mode.decode(), oid.decode(), decoded))
    oids = sorted({oid for _, oid, _ in selected})
    if not oids:
        return []
    sizes = subprocess.run(**command(repo, "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)"),
                           input=("\n".join(oids) + "\n").encode("ascii"), capture_output=True)
    if sizes.returncode:
        raise AtlasError(sizes.stderr.decode(errors="replace").strip() or "Required q objects are unavailable locally")
    by_id = {}
    for row in sizes.stdout.splitlines():
        fields = row.split()
        if len(fields) != 3 or fields[1] != b"blob":
            raise AtlasError(f"Required Git blob unavailable locally: {row.decode(errors='replace')}")
        by_id[fields[0].decode()] = int(fields[2])
    return sorted((Entry(mode, oid, by_id[oid], path) for mode, oid, path in selected), key=lambda entry: entry.path)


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
        return {"processes": {}, "capabilities": {}, "catalog": {}, "tours": {}}
    try:
        obj = json.loads(data)
    except (ValueError, UnicodeError) as exc:
        raise AtlasError(f"Invalid .qatlas.json: {exc}") from exc
    if not isinstance(obj, dict) or type(obj.get("schema_version")) is not int or obj["schema_version"] != 1:
        raise AtlasError(".qatlas.json requires schema_version 1")
    sections = ("schema_version", "processes", "capabilities", "catalog", "tours", "deployment", "load_contexts", "release_inputs")
    if unknown := sorted(set(obj) - set(sections)):
        raise AtlasError(f"Unknown section in .qatlas.json: {unknown[0]!r}. The sections are {', '.join(sections[1:])}.")
    result = {}
    for key in ("processes", "capabilities"):
        rules = obj.get(key, {})
        if not isinstance(rules, dict):
            raise AtlasError(f"Each {key} entry in .qatlas.json needs a name and a list of patterns. {key} must be an object.")
        for name, patterns in rules.items():
            if not (name and isinstance(patterns, list) and patterns and all(isinstance(p, str) and p for p in patterns)):
                example = '{"RDB": ["src/*.q"]}' if key == "processes" else '{"Pricing": [".desk.*"]}'
                raise AtlasError(f"Each {key} entry in .qatlas.json needs a name and a list of patterns. "
                                 f"Check {name!r}. A valid entry looks like {example}.")
        result[key] = rules
    if "release_inputs" in obj:
        from .release_inputs import validate_inputs
        result["release_inputs"] = validate_inputs(obj["release_inputs"], result["processes"])
    if "load_contexts" in obj:
        from .load_context import validate_contexts
        result["load_contexts"] = validate_contexts(obj["load_contexts"], result["processes"])
    if "deployment" in obj:
        from .deployment import validate_deployment
        result["deployment"] = validate_deployment(obj["deployment"], result["processes"])
    if "catalog" in obj or "tours" in obj:
        from .guide import validate_guide
        result.update(validate_guide(obj))
    else:
        result.update(catalog={}, tours={})
    return result
