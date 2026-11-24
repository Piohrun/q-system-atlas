"""Exercise a broad reviewed change in Firefox and check every declared source cohort."""
import argparse
from collections import Counter
import json
from pathlib import Path
import socket
from statistics import median
import subprocess
import sys
from time import perf_counter_ns
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from examples.browser_scale.firefox import launch
from atlas.demo import fixture_git

HERE=Path(__file__).resolve().parent


def verify_model(bundle,repo):
    system=json.loads((bundle/"data/system.json").read_bytes())
    model=system["change_inventory"]
    review=json.loads((bundle/"data/review.json").read_bytes())
    expected=json.loads((HERE/"protocol.json").read_bytes())["expected"]
    rows=model["rows"]
    assert model["function_records"]==len(review["changes"])==324
    assert model["changed_q_files"]==len(review["changed_files"])==326
    assert {f["path"] for f in review["changed_files"]}<={r["path"] for r in rows}
    fn={r["symbol"]:r for r in rows if r["symbol"]}
    assert len(fn)==324
    def cohort(suffix,kind):
        return {r["symbol"] for r in rows if r["path"].endswith(suffix) and r["kind"]==kind}
    for count,suffix,symbol,kind in [("gate_syntax","/gate.q","allow","syntax"),("calc_layout","/calc.q","amount","layout"),
                                    ("feed_syntax","/feed.q","qty","syntax")]:
        inferred=cohort(suffix,kind)
        assert inferred=={f".s{i:04d}.{symbol}" for i in range(0,128,2 if symbol=="qty" else 1)}
        assert len(inferred)==expected[count]
    assert [r["symbol"] for r in rows if r["status"]=="removed"]==[".old.retire"]
    assert fn[".old.retire"]["head"] is None and fn[".triage.unverified"]["status"]=="uncertain"
    assert {r["kind"] for r in rows if r["path"]=="ops/guard.q"}=={"syntax","top-level"}
    assert fn[".desk.context"]["base"]["capabilities"]==["Retired curves"] and fn[".desk.context"]["head"]["capabilities"]==["Active curves"]
    assert sorted(r["path"] for r in rows if r["kind"]=="file")==["ops/notes.q","ops/unchecked.q"]
    new,=[r for r in rows if r["path"]=="startup/new.q"]
    assert new["status"]=="added" and new["base"] is None
    return model,review


def browse(folder,repo,model):
    durations, jumps, samples = [],[],[]
    max_rows=0
    with launch() as browser:
        def dom_count():
            nonlocal max_rows
            n=browser.js("return document.querySelectorAll('#change-results > li').length")
            max_rows=max(max_rows,n)
            assert n<=50
            return n
        def wait_count(n):
            text=f"{n} matching changes" if n else "No changes match"
            browser.wait("document.querySelector('#change-count')?.textContent.startsWith(arguments[0])",(text,))
            dom_count()
        def choose(key,value,expected):
            t=perf_counter_ns()
            locator=f'#change-{key} option[value="{value}"]'
            result=browser.command("FindElement", {"using":"css selector","value":locator})["value"]
            browser.command("ElementClick",{"id":next(iter(result.values()))})
            wait_count(expected)
            durations.append(round((perf_counter_ns()-t)/1e6,2))
        def type_query(value,count):
            t=perf_counter_ns()
            browser.type_into("#change-query",value)
            wait_count(count)
            durations.append(round((perf_counter_ns()-t)/1e6,2))
        def clear():
            browser.click('#content a[href="#changes"]',"Clear filters")
            wait_count(len(model["rows"]))
        def visit_source(css,side,row,required_text=None):
            t=perf_counter_ns()
            browser.click(css)
            browser.wait("document.querySelector('.source-line.current') !== null",timeout=12)
            jumps.append(round((perf_counter_ns()-t)/1e6,2))
            got=browser.js("""const p=new URLSearchParams(location.hash.slice(1));
                const line=document.querySelector('.source-line.current');
                return [p.get('side'),p.get('path'),Number(p.get('line')),p.has('column')?Number(p.get('column')):null,
                  line.querySelector('code')?.textContent||line.textContent,line.querySelector('mark')?.textContent||null]""")
            ref=row[side]
            assert got[:4]==[side,row["path"],ref["line"],ref.get("column")],got
            blob=subprocess.check_output(["git","-C",repo,"rev-parse",model[side]+":"+row["path"]],text=True).strip()
            assert blob==ref["blob"]
            source=subprocess.check_output(["git","-C",repo,"cat-file","blob",blob]).split(b"\n")[ref["line"]-1]
            assert got[4].encode("utf-8")==source,(got[4],source)
            if required_text: assert required_text in got[4]
            if ref.get("column"):
                assert got[5]==source[ref["column"]-1:].decode()[0],(got,ref,source)
            samples.append(dict(side=side,path=row["path"],symbol=row["symbol"],blob=blob,line=ref["line"],column=ref.get("column"),marked=got[5],source_line=got[4]))
            browser.command("Back")
            browser.wait("document.querySelector('#change-results') !== null")
        browser.command("Navigate",{"url":(folder/"index.html").as_uri()})
        browser.wait("document.querySelector(arguments[0]) !== null", ('.rail a[href="#changes"]',))
        browser.click('.rail a[href="#changes"]')
        wait_count(len(model["rows"]))
        choose("process","Archive pricing",2)
        choose("capability","Retired curves",2)
        choose("side","head",0)
        choose("side","base",2)
        choose("status","removed",1)
        retired=next(r for r in model["rows"] if r["symbol"]==".old.retire")
        assert not browser.js("return !!document.querySelector('#change-results a[data-side=head]')")
        visit_source('#change-results a[data-side=base]',"base",retired,".old.retire")
        wait_count(1)
        clear()
        type_query("startup/clock.q",1)
        clock=next(r for r in model["rows"] if r["path"]=="startup/clock.q")
        for side,raw in (("base","\\t 1000"),("head","\\t 250")):
            visit_source(f'#change-results a[data-side={side}]',side,clock,raw)
            wait_count(1)
        browser.click('#change-results a[href^="review.html#"]')
        browser.wait("document.querySelector(':target')?.textContent.includes('startup/clock.q')")
        browser.command("Back")
        browser.wait("document.querySelector('#change-query')?.value==='startup/clock.q'")
        clear()
        choose("kind","syntax",193)
        choose("process","RDB",128)
        choose("capability","Validate trades",128)
        browser.click('nav[aria-label="Change result pages"] a',"Next page")
        browser.wait("document.querySelector('#change-count')?.textContent.includes('41–80')")
        dom_count()
        gate=next(r for r in model["rows"] if r["symbol"]==".s0040.allow")
        assert browser.js("return document.querySelector('#change-results li strong').textContent")==gate["symbol"]
        second_page=browser.js("return location.hash")
        for side in ("base","head"):
            visit_source(f'#change-results li:first-child a[data-side={side}]',side,gate)
            assert browser.js("return location.hash")==second_page
            assert browser.js("return document.querySelector('#change-process').value")=="RDB"
            assert browser.js("return document.querySelector('#change-count').textContent").endswith("41–80")
        clear()
        choose("kind","layout",128)
        type_query("desk0060/calc amount",1)
        clear()
        type_query("feed.q qty",64)
        clear()
        type_query(".triage.unverified",1)
        assert "uncertain" in browser.js("return document.querySelector('#change-results li').innerText")
        clear()
        type_query("ops/guard.q",2)
        clear()
        type_query("startup/new.q",1)
        assert not browser.js("return !!document.querySelector('#change-results a[data-side=base]')")
        clear()
        type_query("ops/notes.q",1)
        clear()
        choose("process","Archive pricing",2)
        # These labels never co-existed on one version of the same binding.
        control=browser.command("FindElement",{"using":"css selector","value":'#change-capability option[value="Active curves"]'})["value"]
        browser.command("ElementClick",{"id":next(iter(control.values()))})
        browser.wait("document.querySelector('#change-count').textContent.includes('No changes match')")
        assert dom_count()==0
        clear()
        browser.type_into("#query",".old.retire")
        browser.wait("document.querySelector(arguments[0]) !== null", ('#content a[href*="changes?item="]',))
        browser.click('#content a[href*="changes?item="]')
        wait_count(1)
        assert browser.js("return document.querySelector('#change-results li strong').textContent")==".old.retire"
        browser.command("Back")
        browser.wait("document.querySelector('#query').value==='.old.retire'")
    return dict(filter_ms=durations,source_jump_ms=jumps,source_links=samples,peak_visible_rows=max_rows)


def browse_path_move():
    """Supplementary two-path control, separate from the predeclared wide change."""
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        repo=root/"project"
        git=fixture_git(repo)
        old_path,new_path="desk.q","archive.q"
        content=".desk.curve:{[n]10*n}\n"
        (repo/old_path).write_text(content)
        git("add",".")
        git("commit","-qm","Define curve at original path")
        (repo/old_path).rename(repo/new_path)
        git("add","--all")
        git("commit","-qm","Move definition")
        folder=root/"bundle"
        subprocess.run([ROOT/"qatlas","bundle","--repo",repo,"--base","HEAD~","--head","HEAD","--out",folder],
                       check=True,capture_output=True)
        rows=json.loads((folder/"data/system.json").read_bytes())["change_inventory"]["rows"]
        samples=[]
        with launch() as browser:
            for status,path,side,revision in (("removed",new_path,"head","HEAD"),("added",old_path,"base","HEAD~")):
                row=next(r for r in rows if r["status"]==status)
                route=(folder/"index.html").as_uri()+"#changes?item="+row["id"]
                browser.command("Navigate",{"url":route})
                browser.wait("document.querySelector('#change-results li') !== null")
                browser.click("#change-results a",f"Possible move · matching {side} definition in {path}")
                browser.wait("document.querySelector('.source-line.current mark') !== null")
                hit=browser.js("""const loc=new URLSearchParams(location.hash.slice(1)), line=document.querySelector('.source-line.current');
                    return [loc.get('side'),loc.get('path'),loc.get('line'),loc.get('column'),line.querySelector('mark').textContent,line.querySelector('code').textContent]""")
                assert hit==[side,path,"1","1",".",content.rstrip("\n")],hit
                blob=git("rev-parse",f"{revision}:{path}")
                assert blob==row["possible_move"]["blob"] and git("cat-file","blob",blob)==content.strip()
                browser.command("Back")
                browser.wait("document.querySelector('#change-results li') !== null")
                assert browser.js("return location.href")==route
                samples.append(dict(from_status=status,side=side,path=path,blob=blob,line=1,byte_column=1))
        return samples


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle",type=Path,required=True)
    p.add_argument("--repo",type=Path,required=True)
    p.add_argument("--repetitions",type=int,default=3)
    args=p.parse_args()
    if [name for _,name in socket.if_nameindex()]!=["lo"]:
        p.error("Use a private network namespace with loopback enabled.")
    model,review=verify_model(args.bundle,args.repo)
    runs=[browse(args.bundle.resolve(),args.repo.resolve(),model) for _ in range(args.repetitions)]
    result=dict(base=model["base"],head=model["head"],analyzer=review["analyzer"],counts=model["counts"],rows=len(model["rows"]),
                changed_q_files=model["changed_q_files"],changed_functions=model["function_records"],runs=runs,
                supplementary_move=browse_path_move(),
                median_filter_ms=median(ms for run in runs for ms in run["filter_ms"]),
                median_source_jump_ms=median(ms for run in runs for ms in run["source_jump_ms"]),
                max_visible_rows=max(run["peak_visible_rows"] for run in runs))
    print(json.dumps(result,indent=2,sort_keys=True))
