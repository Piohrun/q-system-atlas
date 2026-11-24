"""Recreate the synthetic Git project and optional process-local q recordings."""
import argparse
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from atlas.demo import fixture_git

SOURCE = "src/app.q"
COLLECTOR = "support/probe.q"
PROBES = {"desk":"trader.desk", "region":"trader.area.region", "minute":"ts.minute",
          "plain":"qty", "missing":"trader.missing"}
REBIND = ".fk.rows:update trader:`fkPeopleB$value trader from .fk.rows;"
RESTORE = ".fk.rows:update trader:`fkPeopleA$value trader from .fk.rows;"


def project(repo, *, git=None):
    if git is None:
        git = fixture_git(repo)
    for target, name in ((SOURCE, "app.q"), (COLLECTOR,"probe.q")):
        dest = repo / target
        dest.parent.mkdir()
        shutil.copyfile(HERE / name, dest)
    (repo / ".qatlas.json").write_text('{"schema_version":1,"processes":{"rdb":["src/*.q"]}}\n')
    git("add", ".")
    git("commit", "-qm", "Synthetic revision-bound q foreign-key observations")
    return git("rev-parse", "HEAD")


def hash_text(text):
    return sha256(text.encode()).hexdigest()


def invoke(name, before="{[]}", after="{[]}", *, probes=PROBES):
    return f".fkp.observe[`.fk.{name};`.fk.rows;`{probes[name]};`v;{before};{after}];"


def run(q, repo, run_id, *, repeat, probes=PROBES):
    commands = [r"\l src/app.q", r"\l support/probe.q", '-1 .j.j `runtime`instance!(string[.z.K]," ",string .z.k;.fkp.instance);']
    measure = partial(invoke,probes=probes)
    commands.extend(measure(name) for name in probes)
    if repeat:
        commands.extend([REBIND, measure("desk"), measure("region"), measure("desk",after="{[]" + RESTORE.rstrip(";") + "}")])
        commands.extend([
            measure("desk",before="{[]fkPeopleA::update desk:`other from fkPeopleA where id=9}"),
            ".fkp.saved:.fk.rows;", ".fk.rows:0#.fk.rows;", measure("desk"), ".fk.rows:.fkp.saved;",
            ".fk.rows:update trader:`fkPeopleA$9 0N from .fk.rows;", measure("desk")
        ])
    commands.append("exit 0")
    proc = subprocess.run([q, "-q"], input="\n".join(commands) + "\n", text=True, cwd=repo, capture_output=True,
                          env=dict(os.environ, ATLAS_FK_RUN=run_id, ATLAS_FK_ROLE="rdb"), timeout=20)
    if proc.returncode or proc.stderr:
        raise ValueError("Synthetic lookup capture failed: " + (proc.stderr or proc.stdout))
    records = [json.loads(line) for line in proc.stdout.splitlines() if line]
    if len(records) != 1 + len(probes) + (6 if repeat else 0):
        raise ValueError("Unexpected number of native events.")
    return dict(records[0], workload_sha256=hash_text("\n".join(commands) + "\n")), records[1:]


def capture(q, repo, revision, run_id, repeat, *, probes=PROBES):
    runtime, records = run(q, repo, run_id, repeat=repeat, probes=probes)
    source = (repo/SOURCE).read_bytes()
    source_lines = source.splitlines()
    schemas = {}
    windows = []
    for item in records:
        fn = item["query"]["fn"]
        line, = [i for i, raw in enumerate(source_lines, 1) if raw.startswith(fn.encode() + b":")]
        column = source_lines[line-1].index(b"v:" + item["selector"].encode()) + 3
        item["site"] = dict(path=SOURCE, source_sha256=sha256(source).hexdigest(), function=fn, line=line, column=column)
        for phase in ("before", "query", "after"):
            stamp = item[phase]
            stamp["body_sha256"] = hash_text(stamp.pop("body"))
            if phase != "query":
                schema = stamp.pop("tables")
                digest = hash_text(json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
                schemas[digest] = schema
                stamp["schema_sha256"] = digest
        windows.append(item)
    return dict(format="q-atlas-lookup-v1", run_id=run_id, process="rdb", instance=runtime["instance"],
                runtime=runtime["runtime"], workload_sha256=runtime["workload_sha256"], revision=revision,
                collector=dict(path=COLLECTOR,sha256=sha256((repo/COLLECTOR).read_bytes()).hexdigest()),
                schemas=schemas, windows=windows)


def control(q, repo):
    # Execute the application without loading the observation collector.
    queries = ['-1 .j.j (.fk.desk[])`v;', '-1 .j.j (.fk.region[])`v;']
    script = [r"\l src/app.q", *queries, REBIND, *queries, "exit 0"]
    proc = subprocess.run([q, "-q"], input="\n".join(script)+"\n", text=True, cwd=repo, capture_output=True, timeout=10)
    result = [json.loads(line) for line in proc.stdout.splitlines()]
    if proc.returncode or proc.stderr or result != [["fx","credit"],["SE","NE"],["rates","equity"],["NW","SW"]]:
        raise ValueError("Independent native outcomes disagreed: " + str((result,proc.stderr)))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,help="New directory for the deterministic synthetic Git repository.")
    parser.add_argument("--native-q",type=Path,help="Installed licensed q, used only for synthetic capture.")
    parser.add_argument("--out",type=Path,help="New directory for the two captured processes.")
    args=parser.parse_args()
    if bool(args.out)!=bool(args.native_q) or not (args.repo or args.out):
        parser.error("Provide --repo, or both --native-q and --out.")
    with TemporaryDirectory() as tmp:
        repo=(args.repo or Path(tmp,"repo")).resolve()
        rev=project(repo)
        if args.native_q:
            q=args.native_q.resolve()
            captures=[capture(q,repo,rev,"synthetic-intraday",True),capture(q,repo,rev,"synthetic-restart",False)]
            observed=control(q,repo)
            if captures[0]["instance"]==captures[1]["instance"]:
                raise ValueError("Expected independent native q instances.")
            args.out.mkdir()
            for result in captures:
                (args.out/(result["run_id"]+".json")).write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
            (args.out/"control.json").write_text(json.dumps(observed,indent=2)+"\n")
        print(rev)


if __name__=="__main__":
    main()
