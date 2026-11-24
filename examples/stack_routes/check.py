"""Check a paired stack bundle against the ten native q captures and open both verified Git sources."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from examples.browser_scale.firefox import launch
from examples.stack_routes.capture import fixture


def check(atlas, browser):
    with TemporaryDirectory(prefix="qatlas-stack-routes-") as temp:
        repo, bundle = Path(temp, "repo"), Path(temp, "review")
        revisions = fixture(repo)
        args = [sys.executable, atlas/"qatlas", "bundle", "--repo", repo, "--base", revisions["base"], "--head", revisions["head"],
                "--out", bundle, "--stack-workload", HERE/"workload.json"]
        for side in ("base","head"):
            for file in sorted((HERE/"recorded").glob(f"route-{side}-*.json")):
                args.extend([f"--{side}-stack-samples", file])
        subprocess.run(args, stdout=subprocess.DEVNULL, check=True)
        model = json.loads((bundle/"data/stack-routes.json").read_bytes())
        assert model["revisions"] == revisions
        assert model["limitations"] == [] and len(model["routes"]) == 6
        assert all(r["observed"] == r["requested"] == 10 for side in revisions for r in model["runs"][side])
        deltas = {r["caller"]["name"] + " to " + r["callee"]["name"]:r["difference_pp"] for r in model["routes"]}
        assert deltas == {".route.left to .route.a":-50, ".route.right to .route.b":-50,
                          ".route.left to .route.b":50, ".route.right to .route.a":50,
                          ".route.a to .sample.spin":0, ".route.b to .sample.spin":0}
        review = json.loads((bundle/"data/review.json").read_bytes())
        assert all(len(review["artifacts"][side]) == 5 for side in revisions)
        for side in revisions:
            for series in model["runs"][side]:
                artifact = HERE/"recorded"/(series["run_id"]+".json")
                assert series["artifact"]["sha256"] == sha256(artifact.read_bytes()).hexdigest()
                assert series["artifact"] in review["artifacts"][side].values()
        destinations = []
        i = next(i for i, r in enumerate(model["routes"],1) if r["caller"]["name"]==".route.left" and r["callee"]["name"]==".route.a")
        sel = f'#route-{i}'
        if browser:
            if [name for _,name in socket.if_nameindex()] != ["lo"]:
                raise ValueError("The browser qualification requires a loopback-only network namespace.")
            with launch() as web:
                web.command("Navigate", {"url":(bundle/"review.html").as_uri()})
                web.click(f'a[href="stack-routes.html{sel}"]')
                web.wait("location.hash===arguments[0] && document.querySelector(':target h2')", [sel])
                for side,revision in revisions.items():
                    web.click(f'{sel} a[href*="side={side}"][href*="line=10&"]')
                    web.wait("location.hash.includes('side='+arguments[0]) && document.querySelector('.source-line.current mark')", [side])
                    source = subprocess.check_output(["git","-C",repo,"show",revision+":worker.q"]).decode().splitlines()[9]
                    line = web.js("return document.querySelector('.source-line.current code').textContent")
                    assert line == source, (line,source)
                    destinations.append(dict(side=side,line=10,source=line))
                    web.command("Back")
                    web.wait("location.hash===arguments[0] && document.querySelector(':target h2')", [sel])
                for side, page in (("base","base-stacks-1.html"),("head","stacks-1.html")):
                    web.command("Navigate", {"url":(bundle/page).as_uri()})
                    web.click(f'a[href*="side={side}"][href*="line=10"]')
                    web.wait("location.hash.includes('side='+arguments[0]) && document.querySelector('#line').value==='10'", [side])
                    destinations.append(dict(side=side,page=page,line=10))
        return dict(revisions=revisions, sampled_processes=len({r["process"] for side in revisions for r in model["runs"][side]}),
                    samples=sum(r["observed"] for side in revisions for r in model["runs"][side]), difference_percentage_points=deltas,
                    original_receipts=sum(len(review["artifacts"][s]) for s in revisions), browser_destinations=destinations)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--atlas",type=Path,default=ROOT)
    cli.add_argument("--browser",action="store_true")
    args = cli.parse_args()
    print(json.dumps(check(args.atlas.resolve(), args.browser), sort_keys=True, indent=2))
