"""Verify raw qprof rows, native witnesses and optional Firefox routes in an ordinary bundle."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from capture import HERE, fixture
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from examples.browser_scale.firefox import launch


def build(repo, refs, out, repeat):
    args=[ROOT/"qatlas","bundle","--repo",repo,"--base",refs["base"],"--head",refs["head"],"--out",out]
    for side in refs:
        capture=HERE/"recorded"/repeat/side
        args.extend(["--"+side+"-qprof",capture/"rows.json",capture/"capture.json"])
    subprocess.run(args,check=True,capture_output=True)
    model=json.loads((out/"data/qprof.json").read_bytes())
    review=json.loads((out/"data/review.json").read_bytes())
    results={}
    for side in refs:
        run,=model["captures"][side]
        folder=HERE/"recorded"/repeat/side
        witness=json.loads((folder/"native.json").read_bytes())
        assert witness["before"]==witness["during"]==witness["after"] and witness["restored"]
        rows=json.loads((folder/"rows.json").read_bytes())
        by_key={(r["Name"],r["Line"]):r for r in rows}
        counts={}
        for r in run["groups"]:
            assert r["native"]==by_key[r["name"],r["native_line"]]
            assert r["status"]=="source located"
            counts[r["name"]+" "+str(r["native_line"])]=r["count"]
        for kind,p in (("rows",folder/"rows.json"),("metadata",folder/"capture.json")):
            raw=p.read_bytes()
            expected=dict(bytes=len(raw),sha256=sha256(raw).hexdigest())
            assert run["artifacts"][kind]==expected and expected in review["artifacts"][side].values()
        for w in witness["identities"]:
            entry=next(f for f in run["functions"] if f["name"]==w["name"])
            assert sha256(w["text"].encode()).hexdigest()==entry["source"]["runtime_text_sha256"]
        results[side]=dict(counts=counts,raw=run["artifacts"],groups=len(rows),business_results=witness["during"],
                           native_stdout_sha256=sha256((folder/"native.json").read_bytes()).hexdigest())
    return model,results


def browser_check(out, model, repo):
    results=[]
    with launch() as b:
        for side,name,entry,closed_line in (
            ("base",".risk.quote","review",5), ("head",".risk.quote","review",9),
            ("head",".risk.always","function",0), ("head",".risk.unused","function",None)):
            run,=model["captures"][side]
            fn=next(f for f in run["functions"] if f["name"]==name)
            url=(out/"index.html").as_uri()
            if entry=="review":
                b.command("Navigate",{"url":url})
                b.wait("document.querySelector('.rail a[href=\"#changes\"]') !== null")
                b.click('.rail a[href="#changes"]')
                b.wait("document.querySelector('#change-query') !== null")
                b.type_into("#change-query",name)
                b.wait("document.querySelector('#change-results a[href^=\"review.html#\"]') !== null")
                b.click('#change-results a[href^="review.html#"]')
                prefix="#investigate-0"
            else:
                system=json.loads((out/"data/system.json").read_bytes())
                head=next(f for f in system["functions"] if f["name"]==name)
                b.command("Navigate",{"url":url+"#function/"+str(head["id"])})
                b.wait("document.querySelector('article.panel details summary') !== null")
                b.click("article.panel details summary","Native qprof statement groups")
                prefix="article.panel"
            link=prefix+' a[href="qprof.html#'+fn["id"]+'"]'
            b.wait("document.querySelector(arguments[0]) !== null",(link,))
            b.click(link)
            b.wait("document.querySelector('article:target h3')?.textContent.includes(arguments[0])",(name,))
            assert b.js("return document.body.innerText.includes(arguments[0])",run["artifacts"]["rows"]["sha256"])
            if closed_line is None:
                assert b.js("return document.querySelector('article:target').innerText.includes('No native completion rows')")
                results.append(dict(side=side,name=name,entry=entry,status="zero supplied rows"))
                continue
            row=next(r for r in run["groups"] if r["name"]==name and r["native_line"]==closed_line)
            site=row["source"]
            if closed_line==5:
                assert b.js("return document.querySelector('article:target').innerText.includes('2 outer expressions share this count')")
            assert b.js("return document.querySelector('article:target thead').innerText.includes('Total elapsed (ns)')")
            anchor=b.js("""const [n]=arguments; const r=[...document.querySelectorAll('article:target tbody tr')].find(tr=>tr.cells[0].textContent.startsWith(n+' ·'));
                      if(!r) return null; return [r.cells[1].textContent,r.cells[2].textContent,r.cells[3].textContent,r.querySelector('a').getAttribute('href')];""",closed_line)
            assert anchor[:3]==[str(row["count"]),f'{row["total_ns"]:,}',f'{row["own_ns"]:,}']
            b.click('article:target tbody a[href="'+anchor[3]+'"]')
            b.wait("document.querySelector('.source-line.current mark') !== null")
            raw=subprocess.check_output(["git","-C",repo,"cat-file","blob",site["blob"]])
            line=raw.splitlines()[site["line"]-1]
            actual=b.js("""const u=new URLSearchParams(location.hash.slice(1)), l=document.querySelector('.source-line.current');
                         return [u.get('side'),u.get('path'),Number(u.get('line')),Number(u.get('column')),l.querySelector('code').textContent,l.querySelector('mark').textContent];""")
            assert actual==[side,site["path"],site["line"],site["column"],line.decode(),line[site["column"]-1:].decode()[0]]
            b.command("Back")
            b.wait("document.querySelector('article:target')?.id===arguments[0]",(fn["id"],))
            results.append(dict(side=side,name=name,entry=entry,closed_line=closed_line,source=actual[:4],original_blob=site["blob"]))
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firefox",action="store_true")
    parser.add_argument("--work",type=Path,help="Optional new directory in which to keep both bundles.")
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        work=args.work.resolve() if args.work else Path(tmp)
        if args.work:
            work.mkdir()
        repo=work/"fixture"
        refs=fixture(repo)
        results={}
        for repeat in ("first","second"):
            model,results[repeat]=build(repo,refs,work/repeat,repeat)
            for side in refs:
                if repeat=="second":
                    assert results["first"][side]["counts"]==results["second"][side]["counts"]
            if repeat=="first" and args.firefox:
                results["browser"]=browser_check(work/repeat,model,repo)
        print(json.dumps(dict(revisions=refs,results=results),sort_keys=True,indent=2))


if __name__=="__main__":
    main()
