"""Reconstruct the two synthetic route revisions and collect independent native stack samples."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from atlas.demo import fixture_git
from examples.stack_samples.capture import collect


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fixture(repo):
    git = fixture_git(repo)
    shutil.copyfile(HERE / "base.q", repo / "worker.q")
    shutil.copyfile(ROOT / "examples/stack_samples/sampler.q", repo / "sampler.q")
    git("add", ".")
    git("commit", "-qm", "Sample two routes under the same two input phases")
    base = git("rev-parse", "HEAD")
    source = (repo / "worker.q").read_text(encoding="utf-8")
    source = source.replace("3+.route.a x", "3+.route.b x").replace("4+.route.b x", "4+.route.a x")
    (repo / "worker.q").write_text(source, encoding="utf-8")
    git("commit", "-qam", "Swap the callee selected by each route")
    return {"base": base, "head": git("rev-parse", "HEAD")}


def measure(binary, out, repeat_numbers=range(5)):
    descriptor = json.loads((HERE / "workload.json").read_bytes())
    assert descriptor["sampler_sha256"] == digest(ROOT / "examples/stack_samples/sampler.q")
    out.mkdir()
    for repeat in repeat_numbers:
        for side in (("base", "head") if repeat % 2 == 0 else ("head", "base")):
            with TemporaryDirectory(prefix="qatlas-route-") as temp:
                repo = Path(temp, "application")
                revision = fixture(repo)[side]
                subprocess.run(["git", "-C", repo, "checkout", "--quiet", "--detach", revision], check=True)
                run_id = f"route-{side}-{repeat+1}"
                doc = collect(repo, binary, revision, run_id)
                pid = int((repo / "pid").read_text().strip())
                doc.update(process=f"worker@{pid}", label="route worker", scenario=descriptor["scenario"],
                           workload_sha256=digest(HERE / "workload.json"))
                (out / (run_id + ".json")).write_text(json.dumps(doc, sort_keys=True, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--repo", type=Path, help="Create the two revision Git fixture at a new path.")
    group.add_argument("--out", type=Path, help="Write ten fresh native captures into a new directory.")
    p.add_argument("--q", default="q")
    args = p.parse_args()
    if args.repo:
        print(json.dumps(fixture(args.repo), sort_keys=True))
    else:
        measure(args.q, args.out)
