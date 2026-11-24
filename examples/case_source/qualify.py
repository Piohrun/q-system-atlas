"""Verify recorded resQ source candidates in a real loopback-only Firefox session."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from atlas.test_plan_view import _anchor
from examples.browser_scale.firefox import launch
from examples.case_source.capture import HERE, fixture


def qualify(root):
    root.mkdir()
    repo=root/"project"
    refs=fixture(repo)
    dest=root/"bundle"
    args=[ROOT/"qatlas","bundle","--repo",repo,"--base",refs["base"],"--head",refs["head"],"--out",dest]
    for side in refs:
        args.extend(["--"+side+"-report",HERE/"recorded"/side/"test-results.json",
                     "--"+side+"-coverage",HERE/"recorded"/side/"coverage.json"])
    subprocess.run(args,check=True,capture_output=True)
    review=json.loads((dest/"data/review.json").read_bytes())
    runs=review["test_plan"]["runs"]
    samples=[]
    with launch() as browser:
        def click(css):
            ref=browser.command("FindElement",{"using":"css selector","value":css})["value"]
            browser.command("ElementClick",{"id":next(iter(ref.values()))})
        browser.command("Navigate",{"url":(dest/"index.html").as_uri()})
        browser.wait("document.querySelector(arguments[0]) !== null",('a[href="review.html"]',))
        click('a[href="review.html"]')
        browser.wait("document.querySelector(arguments[0]) !== null",('a[href="#test-plan"]',))
        click('a[href="#test-plan"]')
        summary=browser.js("""return Array.from(document.querySelectorAll('#test-plan > details > summary'))
            .find(s=>s.textContent.startsWith('.desk.net')).textContent""")
        def open_case(anchor):
            is_open=browser.js("""return Array.from(document.querySelectorAll('#test-plan > details > summary'))
              .find(s=>s.textContent===arguments[0]).parentElement.open""",summary)
            if not is_open:
                browser.click("#test-plan > details > summary",summary)
            click('#test-plan > details[open] a[href="#'+anchor+'"]')
        checks=[("Desk pricing / checks price and a conditional floor",True),("Desk pricing / repeated (2)",False),
                ("Desk pricing / checks a tier [case 2]",False),("Risk pricing / repeated",False)]
        for side in refs:
            for label,include_assertion in checks:
                row=next(t for t in runs[side]["tests"] if t["label"]==label)
                case=row["case_source"]
                anchor=_anchor(side,"test",row["id"])
                open_case(anchor)
                browser.wait("location.hash===arguments[0]",("#"+anchor,))
                assert "pass" in browser.js("return document.querySelector(':target').textContent")
                targets=[("declaration",case["declaration"])]
                if include_assertion:
                    targets.extend(("assertion",site) for site in case["assertions"])
                for kind,where in targets:
                    if kind=="assertion" and not browser.js("return document.querySelector(':target details').open"):
                        click("#"+anchor+" details summary")
                    href=browser.js("""const [root,line,col]=arguments;
                      const link=Array.from(document.querySelectorAll(root+' a[href^="source.html"]')).find(a=>{
                       const p=new URLSearchParams(a.hash.slice(1));return p.get('line')===String(line)&&p.get('column')===String(col)});
                      return link.getAttribute('href')""","#"+anchor,where["line"],where["column"])
                    click('#'+anchor+' a[href="'+href+'"]')
                    browser.wait("document.querySelector('.source-line.current mark') !== null")
                    actual=browser.js("""const el=document.querySelector('.source-line.current'), pos=new URLSearchParams(location.hash.slice(1));
                      return [pos.get('side'),pos.get('path'),Number(pos.get('line')),Number(pos.get('column')),
                              el.querySelector('code').textContent,el.querySelector('mark').textContent]""")
                    assert actual[:4]==[side,row["file"],where["line"],where["column"]],actual
                    blob=subprocess.check_output(["git","-C",repo,"rev-parse",refs[side]+":"+row["file"]],text=True).strip()
                    raw=subprocess.check_output(["git","-C",repo,"cat-file","blob",blob])
                    exact=raw.split(b"\n")[where["line"]-1]
                    assert actual[4].encode()==exact and actual[5]==exact[where["column"]-1:].decode()[0]
                    assert blob==case["blob"] and sha256(raw).hexdigest()==case["sha256"]
                    samples.append(dict(side=side,label=label,kind=kind,blob=blob,source_sha256=case["sha256"],
                                        line=actual[2],column=actual[3],text=actual[4],context=where.get("context",[])))
                    browser.command("Back")
                    browser.wait("location.hash===arguments[0] && document.querySelector(':target')!==null",("#"+anchor,))
        for label,expected in [("Desk pricing / generated name","Case source withheld"),
                               ("Desk pricing / a helper owns the assertion","one assertion"),
                               ("Desk pricing / a local word and quoted decoys","0 assertions")]:
            row=next(t for t in runs["head"]["tests"] if t["label"]==label)
            area="#"+_anchor("head","test",row["id"])
            open_case(area[1:])
            browser.wait("document.querySelector(':target')?.textContent.includes(arguments[0])",(expected,))
            assert not browser.js("return !!document.querySelector(':target details summary')")
    counts={side:{"execution_rows":len(run["tests"]),"source_candidates":sum(t["case_source"]["state"]=="candidate" for t in run["tests"])}
            for side,run in runs.items()}
    return dict(protocol_sha256=sha256((HERE/"protocol.json").read_bytes()).hexdigest(),commits=refs,
                counts=counts,source_checks=samples,firefox=subprocess.check_output(["firefox","--version"],text=True).strip())


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--work",required=True,type=Path)
    args=cli.parse_args()
    if [name for _,name in socket.if_nameindex()]!=["lo"]:
        cli.error("Run with private loopback and outside networking denied.")
    print(json.dumps(qualify(args.work.resolve()),indent=2,sort_keys=True))
