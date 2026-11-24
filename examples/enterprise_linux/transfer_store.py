"""Build, extend or verify the preregistered cross-platform native q evidence store."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / "store-transfer.json").read_bytes())
CASES = PLAN["staged_runs"]


def invoke(atlas, args, *, detached=False):
    env = dict(os.environ, PATH="") if detached else os.environ
    return json.loads(subprocess.check_output([sys.executable, atlas/"qatlas", *args], env=env))


def write(atlas, store, create):
    sys.path.insert(0, str(atlas))
    from examples.stack_routes.capture import fixture
    if create == store.exists():
        raise ValueError("Create requires a new database. Extend requires an existing database.")
    with TemporaryDirectory(prefix="qatlas-transferred-writer-") as tmp:
        repo = Path(tmp, "app")
        revisions = fixture(repo)
        shared = ["--repo",repo,"--store",store,"--project","route-worker"]
        if create:
            invoke(atlas, ["index",*shared,"--ref",revisions["base"],"--ref",revisions["head"]])
        cases = ["route-base-1","route-head-1"] if create else ["route-head-2","route-head-2"]
        outcomes = []
        for case in cases:
            sample = atlas/"examples/stack_routes/recorded"/(case+".json")
            expected = CASES[case]
            result = invoke(atlas, ["attach",*shared,"--ref",expected["revision"],"--stack-samples",sample])
            assert result["receipts"]["stack_samples"]["sha256"] == expected["sha256"]
            outcomes.append(result["created"])
        assert outcomes == ([True,True] if create else [True,False])
        return dict(sqlite=sqlite3.sqlite_version, newly_attached=outcomes, revision=revisions)


def read(atlas, store, extended):
    before = sha256(store.read_bytes()).hexdigest()
    report = {}
    for side in ("base","head"):
        revision = CASES[f"route-{side}-1"]["revision"]
        query = ["evidence",".route.left","--project","route-worker","--revision",revision,"--store",store,"--format","json"]
        answers = invoke(atlas, query, detached=True)
        rows = [r for r in answers["observations"]["rows"] if r["kind"] == "sampled call"]
        expected = {name for name, data in CASES.items() if data["revision"] == revision and (extended or name!="route-head-2")}
        assert {r["details"]["run_id"] for r in rows} == expected and len(rows) == len(expected)
        receipts = answers["observations"]["attachments"]
        assert {r["receipts"]["stack_samples"]["sha256"] for r in receipts} == {CASES[n]["sha256"] for n in expected}
        for row in rows:
            d = row["details"]
            original = CASES[d["run_id"]]
            assert (d["caller"], d["callee"], row["process"]) == (".route.left", original["callee"], original["process"])
            assert (d["adjacent"], d["observed"]) == (PLAN["expected_adjacent_per_run"], PLAN["expected_observed_per_run"])
            assert d["caller_site"]["blob"] == d["callee_site"]["blob"] == original["git_blob"]
        canonical = json.dumps(answers, sort_keys=True, separators=(",",":"), ensure_ascii=True).encode("ascii")
        report[side] = dict(revision=revision, complete_answer_sha256=sha256(canonical).hexdigest(),
                            rows=len(rows), receipts=sorted(CASES[n]["sha256"] for n in expected))
    assert before == sha256(store.read_bytes()).hexdigest()
    return dict(sqlite=sqlite3.sqlite_version, answers=report, immutable_store_sha256=before)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",choices=("create","extend","read"))
    parser.add_argument("--store",type=Path,required=True)
    parser.add_argument("--atlas",type=Path,default=HERE.parent.parent)
    parser.add_argument("--extended",action="store_true",help="Expect the third capture when reading a transferred store.")
    args = parser.parse_args()
    if args.extended and args.step != "read":
        parser.error("--extended applies only when reading")
    result = read(args.atlas.resolve(), args.store, args.extended) if args.step=="read" else write(args.atlas.resolve(), args.store, args.step=="create")
    print(json.dumps(result,indent=2,sort_keys=True))
