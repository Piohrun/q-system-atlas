"""Capture a bounded synthetic child or reconstruct the Git tree for a saved capture."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import fixture_git
from atlas.stack_samples import build_stack_report
from atlas.workspace import snapshot


def make_repo(repo, positions=False):
    git = fixture_git(repo)
    for name in ("worker.q", "sampler.q"):
        src = HERE / "positions" / name if positions and name == "worker.q" else HERE / name
        shutil.copyfile(src, repo / name)
    git("add", ".")
    git("commit", "-qm", "Observe carets at two UTF-8 caller sites" if positions else "Native stack sample workload")
    return git("rev-parse", "HEAD")


def collect(repo, q, revision, run_id, positions=False):
    q = shutil.which(q)
    if not q:
        raise ValueError("The synthetic collector requires a locally licensed Linux q binary.")
    q = str(Path(q).absolute())
    # The synthetic child starts via system "q ...". Give the parent and
    # child the same selected launcher, including a caller-supplied --q alias.
    with TemporaryDirectory() as bin_dir:
        (Path(bin_dir) / "q").symlink_to(q)
        env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ.get("PATH", ""))
        proc = subprocess.run([q, "sampler.q", "-q"], cwd=repo, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, text=True)
    if proc.returncode or proc.stderr:
        raise ValueError(f"Native sampling failed (exit {proc.returncode}): {proc.stderr.strip()}")
    rows = [json.loads(line) for line in proc.stdout.splitlines()]
    if len(rows) != 10:
        raise ValueError("Expected ten native snapshots.")
    worker = repo.resolve() / "worker.q"
    samples = []
    for seq, stack in enumerate(rows, 1):
        frames = []
        for row in stack:
            native = row["file"]
            if native == str(worker):
                file = "/fixture/worker.q"
            elif native in {"<load>", ""}:
                file = native
            elif Path(native).name == "q.k":
                file = "<q-runtime>/q.k"
            else:
                raise ValueError("Unexpected file in bounded synthetic native sample")
            frame = dict(name=row["name"], file=file, line=row["line"], col=row["col"], pos=row["pos"])
            if file == "/fixture/worker.q":
                frame["text_sha256"] = sha256(row["text"].encode()).hexdigest()
            frames.append(frame)
        samples.append(dict(seq=seq, frames=frames))
    version = subprocess.run([q, "-q"], input='-1 string[.z.K]," ",string .z.k;exit 0\n', capture_output=True,
                             text=True, check=True, timeout=5).stdout.strip()
    digest = sha256(worker.read_bytes()).hexdigest()
    return dict(kind="atlas-q-stacks", schema_version=1, revision=revision, run_id=run_id,
                scenario="Two call sites in a UTF-8 q function" if positions else "Two callers share a q workload", runtime="q " + version, producer="Atlas synthetic .Q.prf0 sampler",
                process="worker-1", label="synthetic-worker", workload_sha256=digest, requested=10, interval_ns=10_000_000,
                sources=[dict(file="/fixture/worker.q", path="worker.q", sha256=digest)], samples=samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Fresh output directory.")
    parser.add_argument("--fixture-only", action="store_true", help="Only reconstruct the committed q source for offline analysis.")
    parser.add_argument("--q", default="q")
    parser.add_argument("--run-id", default="native-stack-fixture-1", help="Distinct run identity for repeated captures.")
    parser.add_argument("--positions", action="store_true", help="Sample two call sites in one multibyte source file.")
    args = parser.parse_args()
    args.out.mkdir()
    repo = args.out / "repo"
    rev = make_repo(repo, args.positions)
    if args.fixture_only:
        print(rev)
    else:
        capture = collect(repo, args.q, rev, args.run_id, args.positions)
        report = build_stack_report(capture, snapshot(repo,rev))
        verified = {f["function"] for f in report["frames"] if f.get("function")}
        if not {".sample.left", ".sample.right", ".sample.spin"} <= verified:
            raise ValueError(f"Expected both distinct callers and their shared callee in the native stacks: {verified}")
        output = args.out / "native.json"
        output.write_text(json.dumps(capture, indent=2, sort_keys=True) + "\n")
        print(f"{report['observed']} native snapshots at {rev}. Saved {output}.")
