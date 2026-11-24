"""Build and verify the predeclared wide change with new/used parse caches and Firefox."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import socket
from statistics import median
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from examples.bench_review import file_record, measure
from examples.change_navigator.generator import generate


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--work",type=Path,required=True,help="New temporary benchmark directory for repository, caches and final bundle.")
    args=cli.parse_args()
    if [name for _,name in socket.if_nameindex()]!=["lo"]:
        cli.error("Use a private network namespace with loopback enabled.")
    root=args.work.resolve()
    root.mkdir()
    repo=root/"project"
    commits=generate(repo)
    protocol=json.loads((HERE/"protocol.json").read_bytes())
    repeats=protocol["budgets"]["repetitions"]
    elapsed=[]
    expected=None
    for n in range(1,repeats+1):
        cache=root/f"cache-{n}.sqlite"
        for phase in ("empty","warm"):
            folder=root/"bundle"
            stats=measure([ROOT/"qatlas","--cache",cache,"bundle","--repo",repo,"--base",commits["base"],"--head",commits["head"],"--out",folder],root/"build.log")
            checksums={p.relative_to(folder).as_posix():file_record(p) for p in sorted(folder.rglob("*")) if p.is_file()}
            if expected is None:
                expected=checksums
            elif expected!=checksums:
                raise ValueError("Bundle outputs differ between repeated builds or parse cache states.")
            elapsed.append(dict(repetition=n,cache=phase,**stats))
            if phase!="warm" or n!=repeats:
                shutil.rmtree(folder)
    browser=json.loads(subprocess.check_output([sys.executable,HERE/"verify.py","--bundle",root/"bundle","--repo",repo,
                                               "--repetitions",str(repeats)]))
    med={phase:median(r["seconds"] for r in elapsed if r["cache"]==phase) for phase in ("empty","warm")}
    limits=protocol["budgets"]
    checks=dict(empty_build=med["empty"]<=limits["bundle_empty_cache_seconds"], warm_build=med["warm"]<=limits["bundle_warm_cache_seconds"],
                filter=browser["median_filter_ms"]<=limits["browser_filter_median_ms"],
                source=browser["median_source_jump_ms"]<=limits["browser_source_jump_median_ms"],
                visible=browser["max_visible_rows"]<=limits["visible_rows_max"])
    result=dict(protocol_sha256=sha256((HERE/"protocol.json").read_bytes()).hexdigest(),commits=commits,
                firefox=subprocess.check_output(["firefox","--version"],text=True).strip(),cli_samples=elapsed,median_seconds=med,
                bundle_outputs=expected,bundle_bytes=sum(v["bytes"] for v in expected.values()),checks=checks,browser=browser)
    print(json.dumps(result,sort_keys=True,indent=2))
    return int(not all(checks.values()))


if __name__=="__main__":
    raise SystemExit(main())
