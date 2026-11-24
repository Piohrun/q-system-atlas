#!/usr/bin/env python3
"""Build deterministic, inspectable Atlas distribution archives from one trusted local Git commit."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from atlas.repository import blob_reader, git, resolve


def tracked_sources(repo, revision, stage):
    """Populate a clean tree using only regular Git blobs. Preserve executable modes explicitly."""
    entries = []
    with blob_reader(repo) as read:
        for record in git(repo, "ls-tree", "-rz", "--full-tree", revision).split(b"\0"):
            if not record:
                continue
            meta, raw_path = record.split(b"\t", 1)
            mode, kind, oid = meta.decode("ascii").split()
            name = raw_path.decode("utf-8")
            path = PurePosixPath(name)
            if (kind != "blob" or mode not in {"100644", "100755"} or path.is_absolute() or str(path) != name
                    or ".git" in path.parts or ".." in path.parts or "\\" in name):
                raise ValueError(f"Unsupported distribution entry {name!r}")
            destination = stage / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(read(oid))
            permissions = 0o755 if mode == "100755" else 0o644
            destination.chmod(permissions)
            entries.append((name, destination, permissions))
    return entries


def archive(output, entries, prefix=""):
    with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=9) as bundle:
        for name, path, mode in sorted(entries):
            info = ZipInfo(prefix + name, date_time=(2000, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100000 | mode) << 16
            bundle.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)


def file_digest(path):
    return {"bytes": path.stat().st_size, "sha256": sha256(path.read_bytes()).hexdigest()}


def package(ref, destination):
    revision = resolve(PROJECT, ref)
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("Choose a new output directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".atlas-distribution-", dir=destination.parent) as tmp:
        tmp = Path(tmp)
        stage, out, parser, demo = (tmp / n for n in ("source", "out", "parser", "demo"))
        out.mkdir()
        entries = tracked_sources(PROJECT, revision, stage)
        archive(out / "source.zip", entries, "q-system-atlas/")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "QATLAS_", "PYTHON"))}
        env.update(PYTHONDONTWRITEBYTECODE="1", TZ="UTC", LC_ALL="C")
        # Run the selected, trusted Atlas revision's own build and verification commands.
        subprocess.run([sys.executable, "-B", "-m", "atlas", "prepare-parser", "--out", parser],
                       cwd=stage, env=env, check=True, stdout=subprocess.DEVNULL)
        prepared = json.loads((parser / "manifest.json").read_bytes())
        archive(out / "parser.zip", [(p.name, p, 0o644) for p in parser.iterdir()])
        env["QATLAS_PARSER_DIR"] = str(parser)
        subprocess.run([sys.executable, "-B", "-m", "atlas", "system-demo", "--out", demo],
                       cwd=stage, env=env, check=True, stdout=subprocess.DEVNULL)
        demo_entries = [(p.relative_to(demo).as_posix(), p, 0o644) for p in demo.rglob("*") if p.is_file()]
        demo_entries.append(("LICENSE", stage / "LICENSE", 0o644))
        archive(out / "demo.zip", demo_entries)
        report = json.loads((demo / "data/review.json").read_bytes())
        manifest = dict(kind="qatlas-distribution", schema_version=1, revision=revision, analyzer=report["analyzer"],
                        source_entries=len(entries), demo_license="LICENSE", parser_platform=prepared["platform"],
                        python=platform.python_version(), compiler=prepared["compiler"],
                        artifacts={p.name: file_digest(p) for p in sorted(out.iterdir())})
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        sums = "".join(f'{file_digest(p)["sha256"]}  {p.name}\n' for p in sorted(out.iterdir()))
        (out / "SHA256SUMS").write_text(sums, encoding="ascii")
        if destination.exists() or destination.is_symlink():
            raise ValueError("A distribution already exists at the destination")
        out.rename(destination)
    return revision


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--ref", default="HEAD", help="Trusted local Atlas revision to build")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        ref = package(args.ref, args.out)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        cli.exit(1, str(error) + "\n")
    print(f"Built {ref} at {args.out}")
