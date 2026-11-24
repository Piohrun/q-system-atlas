"""Rebuild the two-revision EOD bundle and verify disk evidence against its original bytes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from fixture import fixture, HERE, ROOT
from examples.browser_scale.firefox import launch


def browser_check(out, model, repo):
    project=json.loads((out/"data/system.json").read_bytes())
    functions={f["name"]:f for f in project["functions"]}
    source={(c["side"],c["source"]["function"]):c for c in model["cases"]}
    results=[]
    with launch() as b:
        for side,fn,entry,expected in (
                ("base",".eod.close","review","2025.02.03/trade"),
                ("head",".eod.close","review","deskdomain"),
                ("head",".eod.replace","function","Previous column files still present"),
                ("head",".eod.partialFailure","function","Enclosing q expression error · type"),
                ("head",".eod.project","function","No disk observation is attached")):
            case=source[side,fn]
            url=(out/"index.html").as_uri()
            if entry=="review":
                b.command("Navigate", {"url":url})
                b.wait("document.querySelector('.rail a[href=\"#changes\"]') !== null")
                b.click('.rail a[href="#changes"]')
                b.wait("document.querySelector('#change-query') !== null")
                b.type_into("#change-query",fn)
                b.wait("document.querySelector('#change-results a[href^=\"review.html#\"]') !== null")
                b.click('#change-results a[href^="review.html#"]')
                b.wait("document.querySelector('#investigate-0') !== null")
                prefix="#investigate-0"
            else:
                b.command("Navigate", {"url":url+"#function/"+str(functions[fn]["id"])})
                b.wait("document.querySelector('article.panel details summary') !== null")
                b.click("article.panel details summary","End-of-day persistence · 1 source sites")
                prefix="article.panel"
            query=prefix+f' a[href="eod.html#{case["id"]}"]'
            b.wait("document.querySelector(arguments[0]) !== null",(query,))
            b.click(query)
            b.wait("document.querySelector('article:target')?.textContent.includes(arguments[0])",(expected,))
            assert b.js("return document.querySelector('article:target h3').textContent.includes(arguments[0])",fn)
            if fn==".eod.partialFailure":
                b.click("article:target details summary","After · independent table readback")
                assert b.js("return document.querySelector('article:target').innerText.includes('unavailable')")
            site=case["source"]
            b.click('article:target a[href^="source.html#"]')
            b.wait("document.querySelector('.source-line.current mark') !== null")
            where=b.js("""const p=new URLSearchParams(location.hash.slice(1)), row=document.querySelector('.source-line.current');
                return [p.get('side'),p.get('path'),Number(p.get('line')),Number(p.get('column')),row.querySelector('code').textContent,
                row.querySelector('mark').textContent]""")
            raw=subprocess.check_output(["git","-C",repo,"cat-file","blob",site["blob"]])
            line=raw.splitlines()[site["line"]-1]
            assert where==[side,site["path"],site["line"],site["column"],line.decode(),site["helper"][0]],where
            assert line[site["column"]-1:].startswith(site["helper"].encode())
            assert sha256(raw).hexdigest()==site["source_sha256"]
            b.command("Back")
            b.wait("document.querySelector('article:target')?.id===arguments[0]",(case["id"],))
            results.append(dict(side=side,function=fn,entry=entry,case=case["id"],line=site["line"],column=site["column"],blob=site["blob"]))
    return results


def build(repo, revs, out):
    cmd=[ROOT/"qatlas","bundle","--repo",repo,"--base",revs["base"],"--head",revs["head"],"--out",out]
    inputs={}
    for side in revs:
        for path in sorted((HERE/"recorded"/side).glob("*.json")):
            raw=path.read_bytes()
            inputs[json.loads(raw)["run_id"]]=dict(bytes=len(raw),sha256=sha256(raw).hexdigest())
            cmd.extend(["--"+side+"-eod-observation",path])
    subprocess.run(cmd,check=True,capture_output=True)
    model=json.loads((out/"data/eod.json").read_bytes())
    review=json.loads((out/"data/review.json").read_bytes())
    for side in revs:
        assert model[side]==revs[side]
        for capture in model["captures"][side]:
            assert capture["receipt"]==inputs[capture["run_id"]]
            assert capture["receipt"] in review["artifacts"][side].values()
    assert len(model["cases"])==12
    assert len(inputs)==5
    by_name={w["site"]["function"]:w for c in model["captures"]["head"] for w in c["windows"]}
    assert len(by_name[".eod.partialFailure"]["evidence"]["files"]["added"])==3
    assert by_name[".eod.partialFailure"]["after"]["tables"][0]["status"]=="unavailable"
    assert len(by_name[".eod.replace"]["evidence"]["previous_column_files_outside_new_schema"])==2
    assert len(by_name[".eod.all"]["after"]["tables"])==2
    return model,inputs


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--firefox",action="store_true")
    p.add_argument("--work",type=Path,help="Optional new directory in which to keep the sample project and bundle.")
    args=p.parse_args()
    with TemporaryDirectory() as temporary:
        work=args.work.resolve() if args.work else Path(temporary)
        if args.work:
            work.mkdir()
        repo,out=work/"project",work/"bundle"
        revs=fixture(repo)
        model,inputs=build(repo,revs,out)
        result=dict(revisions=revs,receipts=inputs,cases=len(model["cases"]))
        if args.firefox:
            result["reader"]=subprocess.check_output(["firefox","--version"],text=True).strip()
            result["browser"]=browser_check(out,model,repo)
        if args.work:
            print(out/"index.html",file=sys.stderr)
        print(json.dumps(result,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
