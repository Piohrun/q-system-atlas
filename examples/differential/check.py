"""Capture matching, divergent and type-only q behavior across two immutable synthetic revisions."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import fixture_git


def digest(data):
    return hashlib.sha256(data).hexdigest()


def create_fixture(repo):
    git = fixture_git(repo)
    shutil.copyfile(HERE / "cases.q", repo / "cases.q")
    refs = {}
    for side in ("base", "head"):
        shutil.copyfile(HERE / f"mark.{side}.q", repo / "mark.q")
        git("add", "mark.q", "cases.q")
        git("commit", "-qm", side)
        refs[side] = git("rev-parse", "HEAD")
    return refs


def capture(q, repo, revision):
    subprocess.run(["git", "-C", repo, "checkout", "--quiet", "--detach", revision], check=True)
    harness = (repo / "cases.q").read_bytes()
    source = (repo / "mark.q").read_bytes()
    # q reads the versioned source followed by the exact same driver on each side.
    out = subprocess.run([q, "mark.q", "-q"], cwd=repo, input=b"\\l cases.q\n", capture_output=True, timeout=10, check=True)
    if out.stderr:
        raise ValueError(out.stderr.decode())
    raw = [json.loads(line) for line in out.stdout.splitlines() if line.strip()]
    observations = []
    for row in raw:
        workload = b"\x00".join((b"atlas-native-case-v1", harness, row["function"].encode(), row["input"].encode()))
        observations.append(dict(function=row["function"], path="mark.q", scenario=row["scenario"],
                                 input_sha256=digest(workload), source_sha256=digest(source), values=row["values"]))
    return dict(schema_version=1, revision=revision, observations=observations)


def execute(q, out):
    repo = out / "repo"
    refs = create_fixture(repo)
    for side, rev in refs.items():
        captured = capture(q, repo, rev)
        if len(captured["observations"]) != 3:
            raise ValueError(f"Missing native scenario at {side}")
        (out / (side + ".json")).write_text(json.dumps(captured, sort_keys=True, indent=2) + "\n")
    cmd = [HERE.parents[1] / "qatlas", "review", "--repo", repo, "--base", refs["base"], "--head", refs["head"],
           "--base-state", out / "base.json", "--head-state", out / "head.json", "--format", "json",
           "--html", out / "review.html"]
    raw = subprocess.check_output(cmd)
    result = json.loads(raw)
    support = result["scenario_support"]
    if (support["total"], support["digest_matched"], support["matching"], support["different"]) != (3, 3, 1, 2):
        raise ValueError(f"Unexpected comparison counts: {support}")
    changes = {(c["scenario"], c["measurement"]): (c["base"], c["head"]) for c in result["measurement_changes"]}
    if changes != {("Negative price", "returned"): (-10, 10), ("Negative price", "stored"): (-10, 10),
                   ("Size type", "returnType"): (-7, -6)}:
        raise ValueError(f"Unexpected captured outcomes: {changes}")
    (out / "review.json").write_bytes(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--q", default="q")
    args = parser.parse_args()
    target = args.out.resolve()
    if target.exists():
        parser.error("Choose a new destination")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "result"
        stage.mkdir()
        execute(args.q, stage)
        stage.rename(target)
    print("Three source- and input-bound cases checked.")
