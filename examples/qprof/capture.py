"""Generate two immutable application revisions and optional native qprof data on a synthetic workload."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import fixture_git

PROFILER = "4d48be20f093337f0d88f842a0b1565b8abbb95c"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fixture(repo):
    git = fixture_git(repo)
    source = repo/"worker.q"
    shutil.copyfile(HERE/"worker.q", source)
    git("add",".")
    git("commit","-qm","Calculate the synthetic quote")
    base = git("rev-parse","HEAD")
    source.write_bytes(source.read_bytes().replace(b"if[p<0;", b"if[p<3;"))
    git("commit","-qam","Apply the early return to small positive quotes")
    return dict(base=base, head=git("rev-parse","HEAD"))


def capture(binary, upstream, dest, label):
    upstream_bytes = subprocess.check_output(["git","-C",upstream,"show",PROFILER+":prof.q"])
    dest.mkdir()
    with TemporaryDirectory(prefix="qatlas-qprof-") as tmp:
        repo = Path(tmp,"fixture")
        revisions = fixture(repo)
        profiler = Path(tmp,"prof.q")
        profiler.write_bytes(upstream_bytes)
        shutil.copyfile(HERE/"observe.q", repo/"observe.q")
        for side, rev in revisions.items():
            subprocess.run(["git","-C",repo,"checkout","--quiet","--detach",rev], check=True)
            result = subprocess.run([binary,profiler,"-q"],cwd=repo, input=b'system "l observe.q";\nexit 1\n',
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=30)
            if result.stderr or len(result.stdout.splitlines()) != 1:
                raise RuntimeError((result.stderr+result.stdout).decode(errors="replace"))
            raw = json.loads(result.stdout)
            assert raw["restored"] and raw["before"] == raw["during"] == raw["after"]
            assert raw["after"] == ([[0,25,27],[2,3]] if side == "base" else [[0,0,27],[2,3]])
            prefix = dest/side
            prefix.mkdir()
            (prefix/"native.json").write_bytes(result.stdout)
            data = prefix/"rows.json"
            shutil.copyfile(repo/"rows.json",data)
            identities = [{**{k:v for k,v in f.items() if k!="text"}, "text_sha256":sha256(f["text"].encode()).hexdigest()}
                          for f in raw["identities"]]
            meta = dict(kind="atlas-qprof", schema_version=1, revision=rev, data_sha256=digest(data), profiler_revision=PROFILER,
                        scenario="three quotes and two constant-guard calls", run_id=f"quotes-{side}-{label}",
                        process="quote worker", runtime=f'q {raw["runtime"]} {raw["release"]}', display_limit=raw["displayLimit"],
                        sources=[dict(file="worker.q",path="worker.q",sha256=digest(repo/"worker.q"))], functions=identities)
            (prefix/"capture.json").write_text(json.dumps(meta,sort_keys=True,indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture", type=Path)
    group.add_argument("--out", type=Path)
    cli.add_argument("--profiler-repo", type=Path, help="Locally staged public qprof repository")
    cli.add_argument("--q", default="q")
    cli.add_argument("--label", default="first")
    args = cli.parse_args()
    if args.fixture:
        print(json.dumps(fixture(args.fixture), sort_keys=True))
    elif args.profiler_repo:
        capture(args.q, args.profiler_repo.resolve(), args.out, args.label)
    else:
        cli.error("--out requires --profiler-repo")
