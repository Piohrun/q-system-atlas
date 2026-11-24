"""Inspect the original bundle with an actual browser and retain what the existing entry points show."""
import argparse
import json
from pathlib import Path
import socket
import sys
from time import perf_counter_ns

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from examples.browser_scale.firefox import launch


def sample(folder):
    found={}
    with launch() as browser:
        t=perf_counter_ns()
        browser.command("Navigate",{"url":(folder/"index.html").as_uri()})
        browser.wait("document.querySelector('#content h1, #content h2')")
        opened=(perf_counter_ns()-t)/1e6
        nav=browser.js("return [...document.querySelectorAll('.rail nav a')].map(a=>a.textContent)")
        for query in (".old.retire","Archive pricing","Retired curves","startup/clock.q",".triage.unverified",".s0000.allow"):
            browser.type_into("#query",query)
            browser.wait("document.querySelector('#content')?.textContent.includes('Search results')")
            found[query]=browser.js("""return [...document.querySelectorAll('#content a.row, #content .stack a')].map(a=>
                ({label:a.querySelector('strong')?.textContent || a.textContent,route:a.getAttribute('href')})).slice(0,10)""")
        t=perf_counter_ns()
        browser.command("Navigate",{"url":(folder/"review.html").as_uri()})
        browser.wait("document.querySelector('#changes') !== null",timeout=15)
        review_ms=(perf_counter_ns()-t)/1e6
        result=browser.js("""return {investigations:document.querySelectorAll('[id^="investigate-"]').length,
          filter_controls:[...document.querySelectorAll('input[type=search],select')].length,
          top_level_source:document.querySelector('#startup')?.textContent.includes('startup/clock.q')??false,
          removed_visible:[...document.querySelectorAll('summary')].some(n=>n.textContent.includes('.old.retire')),
          dom_elements:document.querySelectorAll('*').length}""")
    return dict(rail=nav,head_search=found,review=result,explorer_open_ms=round(opened,2),review_open_ms=round(review_ms,2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle",type=Path,required=True)
    a=p.parse_args()
    if [n for _,n in socket.if_nameindex()]!=["lo"]:
        p.error("Use a private network namespace with loopback enabled.")
    directory=a.bundle.resolve()
    review=json.loads((directory/"data/review.json").read_bytes())
    print(json.dumps(dict(base=review["base"],head=review["head"],analyzer=review["analyzer"],
                          functions=len(review["changes"]),changed_files=len(review["changed_files"]),
                          bundle_bytes=sum(f.stat().st_size for f in directory.rglob("*") if f.is_file()),
                          runs=[sample(directory) for _ in range(3)]),sort_keys=True,indent=2))
