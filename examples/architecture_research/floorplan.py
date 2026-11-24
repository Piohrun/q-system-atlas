"""Run a pinned Floorplan scan, refresh, directed query and offline tour on the Atlas repricing fixture."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import socket
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from atlas.demo import EXAMPLES, fixture_git
from examples.browser_scale.firefox import launch

PIN = "94f81b463b7617e06d873ac71323ce71644c8399"


def run(*args, cwd):
    return subprocess.check_output(args, cwd=cwd, stderr=subprocess.PIPE)


def probe(upstream, atlas, browser):
    assert [name for _,name in socket.if_nameindex()] == ["lo"], "run in a loopback-only namespace"
    assert run("git","rev-parse","HEAD",cwd=upstream).decode().strip() == PIN
    assert not run("git","status","--porcelain","--untracked-files=no",cwd=upstream)
    scripts = upstream/"skills/floorplan/scripts"
    with TemporaryDirectory(prefix="atlas-floorplan-") as temp:
        repo = Path(temp,"app")
        git = fixture_git(repo)
        shutil.copytree(EXAMPLES/"pricing/common", repo, dirs_exist_ok=True)
        shutil.copyfile(EXAMPLES/"system/sources/.qatlas.json", repo/".qatlas.json")
        for directory in ("analytics", "gateway", "src"):
            shutil.copytree(EXAMPLES/"system/sources"/directory, repo/directory, dirs_exist_ok=True)
        revisions = []
        for side in ("base", "head"):
            shutil.copyfile(EXAMPLES/"pricing"/side/"pricing.q", repo/"src/pricing.q")
            git("add", ".")
            git("commit", "-qm", side)
            revisions.append(git("rev-parse", "HEAD"))
        base, head = revisions
        # Positive control in a supported language, co-located with the seven q files.
        (repo/"support").mkdir()
        (repo/"support/measure.py").write_text("def scale(price):\n    return 2 * price\n")
        (repo/"support/send.py").write_text("from .measure import scale\n\ndef publish(price):\n    return scale(price)\n")
        run("git","checkout","--quiet","--detach",base,cwd=repo)
        existing = repo/"floorplan"
        def script(name):
            return json.loads(run("node",scripts/(name+".mjs"),repo,"--json","--unattended",cwd=repo))
        summary = script("scan")
        scan = json.loads((existing/".cache/scan.json").read_bytes())
        qfiles = [r for r in scan["files"] if r["path"].endswith(".q")]
        assert len(qfiles) == 7 and all(r["category"] == "other" and not r.get("lang") and not r.get("symbols") for r in qfiles)
        assert summary["counts"]["importEdges"] == 1 and summary["counts"]["code"]["files"] == 2
        nodes = [("prices","Price updates","worker",["src/**"]),("risk","Risk reports","service",["analytics/**","risk/**"]),
                 ("tests","Tests","test",["tests/**"]),("support","Python support","library",["support/**"])]
        arch = dict(project=dict(name="Quote service", summary="Price and report intraday trades.",entrypoints=[]),audience="developers",
                    nodes=[dict(id=key,label=label,kind=kind,paths=paths,summary=label) for key,label,kind,paths in nodes],
                    edges=[{"from":"prices","to":"risk","kind":"data","label":"Declared price dependency"}],
                    tour=[dict(node=key,title=label,note=note) for key,label,note in
                          (("prices","Price update","Find the table writer."),("risk","Risk reports","Inspect its readers."),("tests","Checks","Compare what the tests observe."))])
        def build():
            (existing/"architecture.json").write_text(json.dumps(arch))
            assert script("build")["ok"]
            return json.loads((existing/"graph.json").read_bytes())
        default = build()
        assert {f["p"] for f in default["files"]} == {"support/send.py","support/measure.py"}
        arch["include"] = ["code","other"]
        graph = build()
        included = [f for f in graph["files"] if f["p"].endswith(".q")]
        assert len(included) == 7 and all(not f.get("h") and not f.get("s") for f in included)
        assert [(l["a"],l["b"]) for l in graph["links"] if l["k"]=="import"] == [("f:support/send.py","f:support/measure.py")]
        def path(a,b):
            return json.loads(run("node",existing/"query.mjs","path",a,b,cwd=repo))
        forward, reverse = path("prices","risk"), path("risk","prices")
        assert forward["found"] and [h["via"] for h in forward["hops"]] == ["data"] and not reverse["found"]
        run("git","checkout","--quiet","--detach",head,cwd=repo)
        before = run("git","show",base+":src/pricing.q",cwd=repo)
        after = run("git","show",head+":src/pricing.q",cwd=repo)
        assert before.replace(b"from trade;",b"from `trade;") == after and len(after)==len(before)+1
        refreshed = script("refresh")
        assert refreshed["ok"] and refreshed["changes"]["files"]["edited"] == 0
        # Exact same checkout with a supported language: a body edit is visible as a file edit.
        py = repo/"support/measure.py"
        py.write_bytes(py.read_bytes().replace(b"2 * price",b"3 * price"))
        python_refresh = script("refresh")
        assert python_refresh["changes"]["files"]["edited"] == 1
        review = json.loads(run(sys.executable,atlas/"qatlas","review","--repo",repo,"--base",base,"--head",head,"--format","json",cwd=repo))
        assert review["changed_files"] == [dict(path="src/pricing.q",status="modified")]
        writes = [f for c in review["changes"] if c["name"]==".desk.reprice" for f in c["added"]
                  if f["kind"]=="write-column-by-name" and f["target"]=="trade.px"]
        assert len(writes)==1 and writes[0]["line"] == 2
        readers = sorted({r["name"] for g in review["impact"]["groups"] for r in g["consumers"]})
        assert ".risk.exposure" in readers
        # Feed the viewer a real Atlas source finding without a model. Two different source
        # statements have different roles; copying both into Floorplan's "data" kind loses that distinction.
        reader, = [r for g in review["impact"]["groups"] for r in g["consumers"]
                   if r["name"]==".risk.exposure" and r["role"]=="value"]
        w = reader["write"]
        field = w["dataset"] + "." + w["field"]
        arch["nodes"].append(dict(id="field",label=field,kind="data",summary="Potential named-table target under the invocation namespace."))
        source_hops = [(w["path"],"field","possible write",w),("field",reader["path"],"possible reader",reader)]
        arch["edges"] = [{"from":src,"to":dst,"kind":"data","label":f"{role} at {loc['path']}:{loc['line']}:{loc['column']}"}
                         for src,dst,role,loc in source_hops]
        mapped = build()
        a,b=w["path"],reader["path"]
        projected = path("f:"+a,"f:"+b)
        assert projected["found"] and [h["via"] for h in projected["hops"]] == ["data","data"]
        assert not path("f:"+b,"f:"+a)["found"]
        assert all(set(h) == {"from","to","via"} for h in projected["hops"])
        labels = [l["labels"][0] for l in mapped["links"] if l["k"]=="data"]
        assert set(labels) == {e["label"] for e in arch["edges"]}
        exported = Path(temp,"shared.html")
        run("node",existing/"serve.mjs","--export",exported,"--include","flows",cwd=repo)
        titles = []
        if browser:
            with launch() as web:
                web.command("Navigate",{"url":exported.as_uri()})
                web.wait("document.querySelector('#tour-btn')")
                if not web.js("return !document.querySelector('#tour').hidden"):
                    web.click("#tour-btn")
                for _ in range(9):
                    web.wait("document.querySelector('#tour:not([hidden]) .tt')")
                    titles.append(web.js("return document.querySelector('#tour .tt').textContent"))
                    if titles[-1]=="Checks":
                        break
                    web.click("#tour [data-next]")
                assert all(t in titles for t in ("Price update","Risk reports","Checks")), titles
        licenses = ["LICENSE","skills/floorplan/assets/vendor/elkjs-LICENSE.md",
                    "skills/floorplan/assets/vendor/fonts/inter-LICENSE.txt","skills/floorplan/assets/vendor/fonts/jetbrains-mono-LICENSE.txt"]
        return dict(upstream_revision=PIN,node=run("node","--version",cwd=repo).decode().strip(),atlas=review["analyzer"],
                    base=base,head=head,q_files=len(qfiles),q_symbols_found=0,default_q_file_cards=0,opted_in_q_file_cards=len(included),
                    q_cards_with_fingerprints=0,resolved_python_imports=1,detected_edits=dict(q=0,python=1),
                    atlas_named_write=writes[0],atlas_possible_readers=readers,authored_path=forward["hops"],reverse_path_found=reverse["found"],
                    atlas_projection=dict(field=field, invocation_namespace=reader["invocation_namespace"],
                                         scope=reader["scope"], build_edge_labels=sorted(labels),
                                         path_kinds=[h["via"] for h in projected["hops"]],path_includes_edge_labels=False),
                    standalone_export_bytes=exported.stat().st_size,export_tour_stops=titles, agent_processes_requested=0,
                    asset_license_sha256={p:sha256((upstream/p).read_bytes()).hexdigest() for p in licenses})


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("--floorplan",type=Path,required=True)
    p.add_argument("--atlas",type=Path,default=ROOT)
    p.add_argument("--browser",action="store_true")
    args=p.parse_args()
    print(json.dumps(probe(args.floorplan.resolve(),args.atlas.resolve(),args.browser),indent=2,sort_keys=True))
