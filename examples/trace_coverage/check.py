"""Query closed, incomplete, conflicting and legacy recordings from a transferred, read-only SQLite store."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.demo import create_demo
from examples.reconnect.native import HERE as RECONNECT, fixture as reconnect_fixture
from examples.stack_routes.compare_store import detached_command
from examples.trace_coverage.baseline import call, counted, populate


def indexed(writer, db, project, repo, revision):
    doc = json.loads(call(writer/"qatlas", "index", "--repo",repo, "--ref",revision, "--store",db, "--project",project))
    item, = doc["indexed"]
    return item["rules"]


def attach(writer, db, project, repo, revision, capture, rules):
    args = ["attach", "--repo",repo, "--ref",revision, "--store",db, "--project",project, "--rules",rules, "--trace",capture]
    return json.loads(call(writer/"qatlas", *args))


def check(reader, rc1, rc2):
    with TemporaryDirectory(prefix="qatlas-recording-coverage-") as temp:
        root = Path(temp)
        src = root/"producer"
        src.mkdir()
        db = root/"writer.sqlite"
        revision, packets = populate(reader/"qatlas", src, db)
        repo = src/"app"
        current = indexed(reader, db, "booking", repo, revision)
        previous = indexed(rc2, db, "booking", repo, revision)
        for capture in packets[:2]:
            attach(rc2, db, "booking", repo, revision, capture, previous)
        # A second project receives precisely the same two native artifacts in the opposite order.
        reverse = indexed(reader, db, "reverse", repo, revision)
        for capture in reversed(packets[:2]):
            attach(reader, db, "reverse", repo, revision, capture, reverse)

        raw = json.loads((src/"lost-markers/manifest.json").read_bytes())
        conflict = src/"disagreement"
        conflict.mkdir()
        other = counted(conflict, raw, "lost-markers", 4)
        call(reader/"qatlas", "import-trace", other, "--repo",repo, "--output",src/"different.json")
        bad = indexed(reader, db, "disputed", repo, revision)
        for capture in (packets[2], src/"different.json"):
            attach(reader, db, "disputed", repo, revision, capture, bad)
        altered = json.loads(packets[2].read_bytes())
        altered["producer"] = "Another recording system"
        changed = src/"changed-producer.json"
        changed.write_text(json.dumps(altered), encoding="utf-8")
        conditions = indexed(reader, db, "conditions", repo, revision)
        for capture in (packets[2], changed):
            attach(reader, db, "conditions", repo, revision, capture, conditions)

        legacy = {}
        for version, writer in ((1,rc1), (2,rc2)):
            project = f"v{version}"
            app = src/project
            manifest = ROOT/"examples/replay/import/manifest.json" if version == 1 else RECONNECT/"recorded-v2/manifest.json"
            rev = create_demo(app,system=True)[1] if version == 1 else reconnect_fixture(app)
            raw_trace = src/f"v{version}.json"
            call(writer/"qatlas", "import-trace", manifest, "--repo",app, "--output",raw_trace)
            data = json.loads(raw_trace.read_bytes())
            assert data["schema_version"] == version
            rules = indexed(writer,db,project,app,rev)
            attach(writer,db,project,app,rev,raw_trace,rules)
            legacy[project] = (rev,rules,data["run_id"])

        transferred = root/"analyst.sqlite"
        shutil.copyfile(db, transferred)
        db.unlink()
        shutil.rmtree(src)
        transferred.chmod(0o444)
        original = sha256(transferred.read_bytes()).hexdigest()
        def lookup(project, run, rules=None, rev=revision, *more):
            args = ["trace-coverage",run,"--store","/evidence.sqlite","--project",project,"--revision",rev,
                    "--format","json",*more]
            if rules:
                args += ["--rules",rules]
            proc = detached_command(reader, transferred, args)
            if rules is None:
                assert proc.returncode and "Multiple analyzers" in proc.stderr
                return
            proc.check_returncode()
            return json.loads(proc.stdout)

        lookup("booking", "bounded-crash")
        native = lookup("booking", "bounded-crash", current)
        assert native["processes"] == lookup("reverse", "bounded-crash", reverse)["processes"]
        first, second = native["processes"]
        assert [s["totals"]["attempted"] for s in (first,second)] == [2,3]
        assert len(first["segments"]) == 1 and len(first["segments"][0]["attachment_ids"]) == 2
        assert second["totals"]["complete"] and not first["totals"]["complete"]
        empty = {name:lookup("booking",name,current)["processes"][0] for name in ("lost-markers","empty-checkpoint")}
        assert [(s["totals"]["attempted"], s["totals"]["recorded"], s["totals"]["reported_drops"])
                for s in empty.values()] == [(3,0,3),(0,0,0)]
        disputes = {}
        for project, rules in (("disputed",bad),("conditions",conditions)):
            item, = lookup(project,"lost-markers",rules)["processes"]
            assert item["totals"] is None
            disputes[project] = item
        assert disputes["disputed"]["conflict"]["segment"] == 1
        assert disputes["conditions"]["status"] == "incompatible recording conditions"

        old = lookup("booking", "bounded-crash", previous)
        assert all(not p["segments"] and p["status"] == "individual process summaries" for p in old["processes"])
        assert old["processes"][0]["totals"] is None and old["processes"][1]["totals"]["attempted"] == 3
        summaries = {}
        for label, (rev,rules,run_id) in legacy.items():
            prior = lookup(label,run_id,rules,rev)
            assert all(p["totals"] and not p["segments"] for p in prior["processes"])
            summaries[label] = {p["process"]:p["totals"] for p in prior["processes"]}
        assert sha256(transferred.read_bytes()).hexdigest() == original
        return dict(source_revision=revision, rules={"current":current,"rc2":previous},
                    native=native, no_events=empty, conflicts=disputes, legacy_reader=old["processes"],
                    genuine_single_file_summaries=summaries, reverse_arrival_identical=True,
                    transferred_database_unchanged=True, ambiguous_analyzer_refused=True)


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("--reader", type=Path, default=ROOT)
    p.add_argument("--rc1", type=Path, required=True)
    p.add_argument("--rc2", type=Path, required=True)
    args = p.parse_args()
    for cli, pin in ((args.rc1,"29e5b244a88a3b8eb024c696fad53d5d9ab02afa"),
                     (args.rc2,"8b5627a199e74aa9acb4ff172221be7389799d51")):
        assert subprocess.check_output(["git","-C",cli,"rev-parse","HEAD"],text=True).strip() == pin
    print(json.dumps(check(args.reader.resolve(),args.rc1.resolve(),args.rc2.resolve()),indent=2,sort_keys=True))
