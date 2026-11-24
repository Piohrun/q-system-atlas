"""Compare real stores from three Atlas writers with the original ten native q captures."""
from argparse import ArgumentParser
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
from examples.stack_routes.capture import fixture


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def canonical_digest(doc):
    return sha256(json.dumps(doc, sort_keys=True, separators=(",",":")).encode()).hexdigest()


def run(atlas, args):
    return json.loads(subprocess.check_output([sys.executable, atlas/"qatlas", *args]))


def populate(writer, db, repo, revisions):
    args = ["--repo", repo, "--store", db, "--project", "routes"]
    indexed = run(writer, ["index", *args, "--ref", revisions["base"], "--ref", revisions["head"]])
    rules, = {row["rules"] for row in indexed["indexed"]}
    for side, revision in revisions.items():
        for path in sorted((HERE/"recorded").glob(f"route-{side}-*.json")):
            result = run(writer, ["attach", *args, "--rules", rules, "--ref", revision, "--stack-samples", path])
            assert result["created"] and result["receipts"]["stack_samples"]["sha256"] == digest(path)
    return rules


def detached_command(reader, db, args):
    # The analyst can see one binary, Python's system libraries, the Atlas modules and one database.
    # In particular neither the reader's fixtures directory nor the caller's working directory is mounted.
    command = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--setenv", "PATH", "",
               "--setenv", "PYTHONDONTWRITEBYTECODE", "1", "--proc","/proc","--dev","/dev","--tmpfs","/tmp",
               "--dir","/usr/bin","--ro-bind",Path(sys.executable).resolve(),"/usr/bin/python3"]
    for path in (Path("/usr/lib"), Path("/usr/lib64")):
        if path.is_dir():
            command.extend(["--ro-bind", path, path, "--symlink", str(path)[1:], "/"+path.name])
    command.extend(["--ro-bind",reader/"qatlas","/app/qatlas","--ro-bind",reader/"atlas","/app/atlas",
                    "--ro-bind",db,"/evidence.sqlite","/usr/bin/python3","/app/qatlas",*args])
    return subprocess.run(command, capture_output=True, text=True)


def detached(reader, db, args, *, fail=False):
    process = detached_command(reader, db, ["stack-routes", "--store", "/evidence.sqlite", "--project", "routes", *args])
    if fail:
        assert process.returncode and "Multiple analyzers" in process.stderr, process.stderr
        return
    if process.returncode:
        raise RuntimeError(process.stderr)
    return json.loads(process.stdout)


def check(reader, rc1, rc2):
    writers = {"rc1":rc1, "rc2":rc2, "current":reader}
    commits = {key:subprocess.check_output(["git","-C",path,"rev-parse","HEAD"],text=True).strip() for key,path in writers.items()}
    assert commits["rc1"] == "29e5b244a88a3b8eb024c696fad53d5d9ab02afa"
    assert commits["rc2"] == "8b5627a199e74aa9acb4ff172221be7389799d51"
    with TemporaryDirectory(prefix="qatlas-stored-cohort-") as root:
        temp = Path(root)
        repo = temp/"app"
        revisions = fixture(repo)
        base_head = ["--base",revisions["base"],"--head",revisions["head"]]
        raw_args = ["stack-routes","--repo",repo,*base_head,"--workload",HERE/"workload.json","--format","json"]
        for side in revisions:
            raw_args.extend([f"--{side}-run",*sorted((HERE/"recorded").glob(f"route-{side}-*.json"))])
        reference = run(reader, raw_args)
        assert sorted(r["difference_pp"] for r in reference["routes"]) == [-50,-50,0,0,50,50]
        db = temp/"combined.sqlite"
        rules = {label:populate(writer, db, repo, revisions) for label,writer in writers.items()}
        assert len(set(rules.values())) == 3
        transferred = temp/"analyst.sqlite"
        shutil.copyfile(db, transferred)
        db.unlink()
        shutil.rmtree(repo)
        transferred.chmod(0o444)
        before = digest(transferred)
        shared = [*base_head,"--workload-sha256",digest(HERE/"workload.json"),"--format","json"]
        def query(base, head, *rest):
            return detached(reader, transferred, [*shared,"--base-rules",rules[base],"--head-rules",rules[head],*rest])

        detached(reader, transferred, shared, fail=True)
        summaries = {}
        for label in writers:
            report = query(label, label)
            selection = report.pop("store_selection")
            assert selection["excluded"] == {s:{} for s in revisions}
            assert all(len(report["runs"][s]) == 5 for s in revisions)
            assert all([r["artifact"] for r in report["runs"][s]] == [r["artifact"] for r in reference["runs"][s]] for s in revisions)
            scoped = query(label, label, "--role", "route worker")
            if label == "rc1":
                assert report["routes"] == [] and all(r["label"] is None for series in report["runs"].values() for r in series)
                assert sum("adjacent-frame coverage" in text for text in report["limitations"]) == 10
                assert scoped["store_selection"]["excluded"] == {s:{"unknown role":5} for s in revisions}
            else:
                assert report == reference
                scoped.pop("store_selection")
                assert scoped == reference
            summaries[label] = dict(routes=len(report["routes"]), report_sha256=canonical_digest(report),
                                    limitations=report["limitations"], retained_captures=sum(map(len, report["runs"].values())))
        mixed = query("rc2","current")
        assert mixed["limitations"] == ["The source snapshots use different analyzer rules."]
        assert all(row["difference_pp"] is None for row in mixed["routes"])
        legacy = query("rc1","current")
        assert all(row["median_share"]["base"] is None and row["difference_pp"] is None for row in legacy["routes"])
        assert all(reading["adjacent"] is None for row in legacy["routes"] for reading in row["readings"]["base"])
        assert digest(transferred) == before
        return dict(writer_revisions=commits, writer_rules=rules, source_revisions=revisions, workload_sha256=digest(HERE/"workload.json"),
                    sqlite_bytes=transferred.stat().st_size, sqlite_sha256=before, analyst_store_read_only=True,
                    analyst_path="", analyst_application_binary="/usr/bin/python3", checkout_and_captures_mounted=False,
                    raw_report_sha256=canonical_digest(reference), distinct_native_processes=len({r["process"] for rs in reference["runs"].values() for r in rs}),
                    sampled_snapshots=sum(r["observed"] for rs in reference["runs"].values() for r in rs),
                    writer_results=summaries, ambiguous_rules_rejected=True, mixed_rules_withheld=True,
                    legacy_frame_counts_only_withheld=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--atlas", type=Path, default=HERE.parents[1])
    parser.add_argument("--rc1", type=Path, required=True)
    parser.add_argument("--rc2", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.atlas.resolve(), args.rc1.resolve(), args.rc2.resolve()), indent=2,sort_keys=True))
