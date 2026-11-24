"""Check which real TorQ q changes Floorplan can identify from file inventory alone."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory

from floorplan import PIN, run

REVISIONS = (
    "d6e83d8a55eb3c8aaa997e792bf92fdbf1a780c4",
    "7e77714a62fb49dc42b11500a96bcfa535ce9a19",
    "4be4fc3457bf1a838e976ff2e9892b2babe8c1c3",
    "6097ce59849b786252738fa032e439e17879009f",
)


def check(upstream, donor):
    assert [n for _,n in socket.if_nameindex()] == ["lo"]
    assert run("git","rev-parse","HEAD",cwd=upstream).decode().strip()==PIN
    assert not run("git","status","--porcelain","--untracked-files=no",cwd=upstream)
    scripts = upstream/"skills/floorplan/scripts"
    with TemporaryDirectory(prefix="atlas-floorplan-public-") as tmp:
        app = Path(tmp,"app")
        subprocess.run(["git","clone","--quiet","--no-checkout","--no-hardlinks","--template=",donor,app],check=True)
        def checkout(rev):
            run("git","-c","core.hooksPath=/dev/null","checkout","--quiet","--detach",rev,cwd=app)
        def invoke(cmd):
            return json.loads(run("node",scripts/(cmd+".mjs"),app,"--json","--unattended",cwd=app))
        def scan_data():
            s=json.loads((app/"floorplan/.cache/scan.json").read_bytes())
            entries = {f["path"]:f for f in s["files"] if f["path"].endswith(".q")}
            actual = set(run("git","ls-files","*.q",cwd=app).decode().splitlines())
            return dict(q_files_in_git=len(actual), q_files_listed=len(entries), omitted_q_paths=sorted(actual-entries.keys()),
                        q_files_classed_as_other=sum(f["category"]=="other" for f in entries.values()),
                        q_files_with_symbols=sum(bool(f.get("symbols")) for f in entries.values()),
                        q_files_with_fingerprints=sum(bool(f.get("h")) for f in entries.values()))
        checkout(REVISIONS[0])
        assert invoke("scan")["ok"]
        initial = scan_data()
        arch = dict(project=dict(name="TorQ source inventory",summary="Check which tracked q files change."),audience="developers",
                    include=["code","other"],nodes=[dict(id="code",label="q application files",kind="service",paths=["code/**"]),
                                                   dict(id="tests",label="Tests",kind="test",paths=["tests/**"])])
        (app/"floorplan/architecture.json").write_text(json.dumps(arch))
        assert invoke("build")["ok"]
        steps=[]
        for base,head in zip(REVISIONS,REVISIONS[1:]):
            assert run("git","rev-parse",head+"^",cwd=app).decode().strip()==base
            raw=run("git","diff","--name-status",base,head,"--","*.q",cwd=app)
            changes={p:k for k,p in (line.split("\t") for line in raw.decode().splitlines())}
            checkout(head)
            assert invoke("refresh")["ok"]
            refreshed=json.loads((app/"floorplan/.cache/changes.json").read_bytes())["files"]
            steps.append(dict(base=base,head=head,git_changes=changes,
                              floorplan_new_q=sorted(p for p in refreshed["new"] if p.endswith(".q")),
                              floorplan_edited_q=sorted(p for p in refreshed["edited"] if p.endswith(".q")),
                              scan=scan_data()))
        fix, docs, added = steps
        assert fix["git_changes"]=={"code/common/dbwriteutils.q":"M"} and not fix["floorplan_edited_q"]
        assert not docs["git_changes"] and not docs["floorplan_edited_q"]
        assert len(added["git_changes"])==4 and set(added["git_changes"].values())=={"A"}
        assert added["floorplan_new_q"]==sorted(added["git_changes"])
        assert added["scan"]["q_files_in_git"]==218
        assert all(s["scan"]["q_files_with_symbols"]==s["scan"]["q_files_with_fingerprints"]==0 for s in steps)
        source=run("git","show",REVISIONS[1]+":code/common/dbwriteutils.q",cwd=app)
        assert b'postreplay:@[value;`postreplay;{[d;p] }]' in source
        return dict(floorplan_commit=PIN,initial=initial,transitions=steps,source_change=dict(
            revision=REVISIONS[1],path="code/common/dbwriteutils.q",sha256=sha256(source).hexdigest()),
            public_q_code_executed=False,architecture="explicitly included other",network_interfaces=["lo"])


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--floorplan",type=Path,required=True)
    p.add_argument("--torq",type=Path,required=True)
    args=p.parse_args()
    print(json.dumps(check(args.floorplan.resolve(),args.torq.resolve()),sort_keys=True,indent=2))
