"""Read declared deployment inputs from immutable Git trees without executing them."""
from fnmatch import fnmatchcase
import hashlib
from pathlib import PurePosixPath
import subprocess

from .repository import AtlasError, command, git


def label(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def repo_path(value):
    if not label(value) or "\\" in value or ":" in value:
        return False
    path = PurePosixPath(value)
    return bool(path.parts) and not path.is_absolute() and ".." not in path.parts and str(path) == value


def _contracts(value, processes):
    if not isinstance(value, dict):
        raise AtlasError("release_inputs.contracts must map contract names to declarations.")
    declarations = {}
    for name, spec in value.items():
        if (not label(name) or not isinstance(spec, dict) or set(spec) != {"path", "consumers"}
                or not repo_path(spec["path"])):
            raise AtlasError("Each release contract needs a name, a committed artifact path and named consumers.")
        consumers = spec["consumers"]
        if not isinstance(consumers, list) or not all(isinstance(c, str) and c in processes for c in consumers):
            raise AtlasError(f"Release contract {name} references an unknown consumer.")
        declarations[name] = dict(path=spec["path"], consumers=sorted(set(consumers)))
    return declarations


def validate_inputs(value, processes):
    if not isinstance(value, dict) or set(value) - processes.keys():
        raise AtlasError("release_inputs must map declared process names to input inventories.")
    result = {}
    for process, entry in value.items():
        if not isinstance(entry, dict) or set(entry) - {"files", "launch_flags", "runtime_id", "complete", "contracts", "external_contracts"}:
            raise AtlasError(f"Unexpected release_inputs fields for {process}.")
        files = entry.get("files", [])
        flags = entry.get("launch_flags", [])
        runtime = entry.get("runtime_id")
        complete = entry.get("complete", False)
        if not isinstance(files, list) or not all(repo_path(p) for p in files):
            raise AtlasError(f"release_inputs.files for {process} requires repository-relative path patterns.")
        if not isinstance(flags, list) or not all(label(flag) for flag in flags):
            raise AtlasError(f"release_inputs.launch_flags for {process} requires an ordered list of arguments.")
        if type(complete) is not bool or (runtime is not None and not label(runtime)) or (complete and not runtime):
            raise AtlasError(f"release_inputs for {process} needs a boolean complete and a runtime_id for a complete declaration.")
        from .contract_pins import validate as validate_pins
        result[process] = dict(files=sorted(set(files)), launch_flags=flags, runtime_id=runtime, complete=complete,
                               contracts=_contracts(entry.get("contracts", {}), processes),
                               external_contracts=validate_pins(entry.get("external_contracts", {})))
    return result


def _digests(repo, oids):
    """Stream selected blobs, including native libraries; a missing promised object stays unknown."""
    result = {}
    if not oids:
        return result
    with subprocess.Popen(**command(repo, "cat-file", "--batch"), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            for oid in sorted(oids):
                key = oid.encode("ascii")
                proc.stdin.write(key + b"\n")
                proc.stdin.flush()
                header = proc.stdout.readline().split()
                if header == [key, b"missing"]:
                    result[oid] = (None, "Declared Git object is unavailable locally.")
                    continue
                if len(header) != 3 or header[:2] != [key, b"blob"]:
                    raise AtlasError("Unexpected Git object while hashing a release input.")
                remaining = int(header[2])
                sha = hashlib.sha256()
                prefix = b""
                while remaining:
                    chunk = proc.stdout.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise AtlasError("Incomplete Git blob while hashing a release input.")
                    if not prefix:
                        prefix = chunk[:100]
                    remaining -= len(chunk)
                    sha.update(chunk)
                if proc.stdout.read(1) != b"\n":
                    raise AtlasError("Incomplete Git response while hashing a release input.")
                if prefix.startswith(b"version https://git-lfs.github.com/spec/v1\n") or prefix.startswith(b"version https://git-lfs.github.com/spec/v1\r\n"):
                    result[oid] = (None, "Git LFS pointer; the deployed asset bytes are outside this tree.")
                else:
                    result[oid] = (sha.hexdigest(), None)
        finally:
            proc.stdin.close()
    return result


def inventory(repo, snapshot, digest_cache):
    declarations = snapshot.config.get("release_inputs", {})
    result = {process: dict(assets={}, launch_flags=entry["launch_flags"], runtime_id=entry["runtime_id"],
                            declared_complete=entry["complete"], contracts={}, gaps=[])
              for process, entry in sorted(declarations.items())}
    patterns = sorted({pattern for entry in declarations.values() for pattern in entry["files"]})
    contract_paths = {c["path"] for entry in declarations.values() for c in entry["contracts"].values()}
    if not patterns and not contract_paths:
        return result
    matches = {pattern: [] for pattern in patterns}
    found_contracts = {}
    for record in git(repo, "ls-tree", "-rz", "--full-tree", snapshot.revision).split(b"\0"):
        if not record:
            continue
        meta, path_bytes = record.split(b"\t", 1)
        path = path_bytes.decode("utf-8", errors="surrogateescape")
        mode, kind, oid = meta.decode("ascii").split()
        if path in contract_paths:
            found_contracts[path] = (path, mode, oid)
        for pattern in patterns:
            if fnmatchcase(path, pattern):
                matches[pattern].append((path, mode, oid))
    selected_files = set(found_contracts.values())
    for rows in matches.values():
        selected_files.update(rows)
    regular = {oid for path, mode, oid in selected_files if mode in {"100644", "100755"} and repo_path(path)}
    digest_cache.update(_digests(repo, regular - digest_cache.keys()))
    for process, decl in declarations.items():
        entry = result[process]
        files = set()
        for pattern in decl["files"]:
            if not matches[pattern]:
                entry["gaps"].append(dict(path=pattern, reason="Declared release pattern matched no committed input."))
            files.update(matches[pattern])
        for spec in decl["contracts"].values():
            path = spec["path"]
            if path in found_contracts:
                files.add(found_contracts[path])
            else:
                entry["gaps"].append(dict(path=path, reason="Declared contract artifact is missing from the Git tree."))
        for path, mode, oid in sorted(files):
            if not repo_path(path):
                entry["gaps"].append(dict(reason="A matched release input has an unsupported path."))
            elif mode not in {"100644", "100755"}:
                entry["gaps"].append(dict(path=path, reason="Declared input is a symlink or gitlink; target bytes are unverified."))
            else:
                sha, reason = digest_cache[oid]
                if reason is None:
                    entry["assets"][path] = dict(sha256=sha, mode=mode)
                else:
                    entry["gaps"].append(dict(path=path, reason=reason))
        for name, spec in decl["contracts"].items():
            asset = entry["assets"].get(spec["path"], {})
            entry["contracts"][name] = dict(spec, sha256=asset.get("sha256"))
    return result
