"""Build the launch-order fixture and compare four real q return values with the modeled sources."""
import argparse
import json
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import fixture_git
from atlas.workspace import snapshots


def create_fixture(repo):
    git = fixture_git(repo)
    (repo / "rules").mkdir()
    for name in ("rules/common.q", "rules/override.q", "day.q"):
        copyfile(HERE / name, repo / name)
    copyfile(HERE / "manifest.json", repo / ".qatlas.json")
    revisions = []
    for side in ("base", "head"):
        copyfile(HERE / f"night.{side}.q", repo / "night.q")
        git("add", ".")
        git("commit", "-qm", side)
        revisions.append(git("rev-parse", "HEAD"))
    return revisions


def run(repo, q):
    refs = create_fixture(repo)
    rows = []
    for side, snap in zip(("base", "head"), snapshots(repo, refs)):
        # A disposable checkout binds the script handed to q to the exact revision.
        subprocess.run(["git", "-C", repo, "checkout", "--quiet", "--detach", snap.revision], check=True)
        for process, expected in (("Day", 11), ("Night", 110 if side == "base" else 11)):
            name = process.lower()
            ctx = snap.load_contexts[process]
            if not ctx["complete"]:
                raise ValueError(ctx["gaps"])
            target, = next(b for b in ctx["bindings"] if b["name"] == f".{name}.quote")["applications"]
            expected_path = "rules/override.q" if expected == 110 else "rules/common.q"
            if target["declared_target"]["path"] != expected_path:
                raise ValueError(f"Wrong modeled target at {side} in {process}")
            args = [q, "../" + ctx["config"]["entrypoint"], "-q"]
            result = subprocess.run(args, cwd=repo / ctx["config"]["cwd"], text=True, capture_output=True, check=True,
                                    input=f'-1 .j.j .{name}.quote 10;\nexit 0\n', timeout=10)
            if result.stderr or json.loads(result.stdout) != expected:
                raise ValueError(f"Unexpected native result: {result.stderr or result.stdout}")
            rows.append(dict(revision=snap.revision, process=process, caller=f".{name}.quote", input=10,
                             predicted_source=expected_path, observed_value=expected))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q", default="q")
    parser.add_argument("--keep-repo", type=Path, help="Create the synthetic Git history at a new location")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="atlas-launch-") as tmp:
        repo = args.keep_repo.resolve() if args.keep_repo else Path(tmp) / "repo"
        print(json.dumps(run(repo, args.q), indent=2, sort_keys=True))
