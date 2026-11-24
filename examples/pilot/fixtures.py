"""Prepare original, source-bound review materials and replay their native q probes."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from grading import encode

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CASES = {
    "depth": (".depth.screen", "Quote eligibility on three symbols"),
    "availability": (".credit.available", "Available credit on three accounts"),
}


def source_files(case, side):
    directory = HERE / "cases" / case
    files = {p.name: p.read_bytes() for p in (directory / "common").glob("*.q")}
    files["probe.q"] = (directory / "probe.q").read_bytes()
    if side == "head":
        files["rule.q"] = (directory / "head/rule.q").read_bytes()
    return files


def measured(case, side, files):
    captured = json.loads((HERE / "cases" / case / "measured.json").read_bytes())[side]
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    if hashes != captured["sha256"]:
        raise ValueError(f"{case} {side} files differ from the native capture")
    return captured


def verify_native(q="q"):
    executable = shutil.which(q)
    if executable is None:
        raise ValueError("Provide a locally licensed q executable with --q.")
    for case in CASES:
        for side in ("base", "head"):
            files = source_files(case, side)
            expected = measured(case, side, files)["values"]
            with tempfile.TemporaryDirectory() as temp:
                for name, data in files.items():
                    (Path(temp) / name).write_bytes(data)
                proc = subprocess.run([executable, "probe.q", "-q"], cwd=temp, input="", text=True,
                                      capture_output=True, timeout=15, check=True)
            if proc.stderr or json.loads(proc.stdout) != expected:
                raise ValueError(f"Native capture mismatch at {case} {side}: {proc.stderr or proc.stdout}")
            print(f"{case} {side} matched")


def materials(case, work):
    repo = work / "repo"
    repo.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C")
    for role in ("AUTHOR", "COMMITTER"):
        for key, value in {"NAME": "Atlas pilot", "EMAIL": "pilot@example.invalid", "DATE": "2000-01-01T00:00:00Z"}.items():
            env[f"GIT_{role}_{key}"] = value

    def git(*args):
        return subprocess.check_output(["git", "-C", repo, "-c", "core.hooksPath=" + os.devnull,
                                       "-c", "pack.threads=1", *args], env=env)

    git("init", "-q", "--initial-branch=example", "--object-format=sha1", "--template=")
    function, scenario = CASES[case]
    raw = {"MATERIALS.md": (
        "Inspect changes.diff, base/, head/ and evidence/. The q probes are supplied as source. "
        "The state JSON files record the native observations on each side. "
        "To browse Git history, run `git clone project.bundle project`.\n"
    ).encode()}
    refs = {}
    manifest = encode({"schema_version": 1, "processes": {"Review service": ["*.q"]}})
    for side in ("base", "head"):
        files = source_files(case, side)
        captured = measured(case, side, files)
        for name, data in {**files, ".qatlas.json": manifest}.items():
            (repo / name).write_bytes(data)
            raw[f"{side}/{name}"] = data
        git("add", ".")
        git("commit", "-qm", side)
        refs[side] = git("rev-parse", "HEAD").decode().strip()
        state = {"schema_version": 1, "observations": [
            {"function": function, "path": "rule.q", "scenario": scenario,
             "source_sha256": captured["sha256"]["rule.q"], "values": captured["values"]}]}
        raw[f"evidence/{side}-state.json"] = encode(state)
        (work / f"{side}.json").write_bytes(encode(state))
    raw["changes.diff"] = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", refs["base"], refs["head"])
    raw["revisions.json"] = encode(refs)
    git("bundle", "create", str(work / "project.bundle"), "--all")
    raw["project.bundle"] = (work / "project.bundle").read_bytes()
    review = work / "atlas"
    subprocess.run([str(ROOT / "qatlas"), "bundle", "--repo", str(repo), "--base", refs["base"], "--head", refs["head"],
                    "--base-state", str(work / "base.json"), "--head-state", str(work / "head.json"),
                    "--out", str(review)], stdout=subprocess.DEVNULL, check=True)
    atlas = {f"atlas/{p.relative_to(review).as_posix()}": p.read_bytes() for p in review.rglob("*") if p.is_file()}
    return raw, atlas
