"""Verify links, original byte receipts and optional Firefox drill-downs in a real two-revision bundle."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(ROOT))
from examples.foreign_keys.compare import revisions
from examples.browser_scale.firefox import launch


def verify_browser(out, model, project):
    functions={f["name"]:f for f in project["functions"]}
    cases={(c["side"],c["function"]):c for c in model["cases"]}
    destinations=[]
    with launch() as browser:
        def open_file(page, fragment=""):
            browser.command("Navigate",{"url":(out/page).as_uri()+fragment})
        for side, fn, entry, expected in [
            ("base",".fk.desk","review","fkPeopleA.desk"),
            ("head",".fk.desk","review","fkAreaEast.region"),
            ("head",".fk.region","explorer","fkAreaEast.region"),
            ("head",".fk.unmeasured","explorer","Unmeasured.")
        ]:
            c=cases[side,fn]
            if entry=="review":
                open_file("review.html")
                parent=f'#investigate-{c["review_change"]} '
            else:
                open_file("index.html","#function/"+str(functions[fn]["id"]))
                parent="article.panel "
            css=parent+f'a[href="lookups.html#{c["id"]}"]'
            browser.wait("document.querySelector(arguments[0]) !== null",(css,))
            browser.click(css)
            browser.wait("document.querySelector('article:target')?.innerText.includes(arguments[0])",(expected,))
            assert browser.js("return document.querySelector('article:target h3').textContent.includes(arguments[0])",fn)
            browser.click(f'article:target a[href^="source.html#"]')
            browser.wait("document.querySelector('.source-line.current mark') !== null")
            position=browser.js("const p=new URLSearchParams(location.hash.slice(1));return [p.get('side'),p.get('path'),Number(p.get('line')),Number(p.get('column')),document.querySelector('.source-line.current mark').textContent]")
            assert position==[side,c["path"],c["line"],c["column"],c["selector"][0]],position
            destinations.append(dict(entry=entry,case=c["id"],function=fn,source=position))
    return destinations


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firefox",action="store_true")
    args=parser.parse_args()
    with TemporaryDirectory(prefix="atlas-lookup-bundle-") as directory:
        root=Path(directory)
        repo=root/"app"
        base, head=revisions(repo)
        inputs={"base":HERE/"recorded/synthetic-intraday.json","head":HERE/"recorded/synthetic-new-selector.json"}
        base_cmd=[ROOT/"qatlas","bundle","--repo",repo,"--base",base,"--head",head]
        out=root/"review"
        command=[*base_cmd,"--out",out]
        for side,p in inputs.items():
            command.extend([f"--{side}-lookup-observation",p])
        subprocess.run(command,check=True,capture_output=True)
        model=json.loads((out/"data/lookups.json").read_bytes())
        review=json.loads((out/"data/review.json").read_bytes())
        project=json.loads((out/"data/system.json").read_bytes())
        inputs_checked={}
        for side,p in inputs.items():
            raw=p.read_bytes()
            receipt=dict(bytes=len(raw),sha256=sha256(raw).hexdigest())
            stream,=model["captures"][side]
            assert stream["receipt"]==receipt and receipt in review["artifacts"][side].values()
            assert stream["revision"]==model[side]
            inputs_checked[side]=receipt
        cases={(c["side"],c["function"]):c for c in model["cases"]}
        cb,ch=cases["base",".fk.desk"],cases["head",".fk.desk"]
        assert cb["selector"]=="trader.desk" and ch["selector"]=="trader.area.region" and cb["other_case"]==ch["id"]
        assert cases["head",".fk.unmeasured"]["windows"]==[] and cases["head",".fk.unmeasured"]["unmeasured"]
        assert all(c["side"] in c["id"] for c in model["cases"])
        html=(out/"review.html").read_text()
        assert "lookups.html#"+cb["id"] in html and "lookups.html#"+ch["id"] in html
        subset=root/"only-base"
        subprocess.run([*base_cmd,"--out",subset,"--base-lookup-observation",inputs["base"]],check=True,capture_output=True)
        sm=json.loads((subset/"data/lookups.json").read_bytes())
        assert all(not c["windows"] and c["unmeasured"]=="No lookup capture supplied for this revision." for c in sm["cases"] if c["side"]=="head")
        wrong=subprocess.run([*base_cmd,"--out",root/"wrong","--head-lookup-observation",inputs["base"]],capture_output=True,text=True)
        assert wrong.returncode and "revision mismatch" in wrong.stderr and not (root/"wrong").exists()
        result=dict(base=base,head=head,receipts=inputs_checked,cases=len(model["cases"]),source_occurrences=[
            dict(side=c["side"],name=c["function"],windows=len(c["windows"]),selector=c["selector"]) for c in model["cases"]])
        if args.firefox:
            result["firefox"]=subprocess.check_output(["firefox","--version"],text=True).strip()
            result["browser_destinations"]=verify_browser(out,model,project)
        print(json.dumps(result,sort_keys=True,indent=2))


if __name__=="__main__":
    main()
