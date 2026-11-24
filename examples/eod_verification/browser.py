"""Follow an EOD source citation and inspect disk evidence in an offline Firefox instance."""
import argparse
import json
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser_scale"))
from firefox import launch


def check(bundle):
    interfaces = [name for _,name in socket.if_nameindex()]
    if interfaces != ["lo"]:
        raise ValueError("Launch inside a private Linux network namespace with loopback enabled.")
    bundle = bundle.resolve()
    model = json.loads((bundle / "data/eod.json").read_bytes())
    rows = {c["source"]["function"]:c for c in model["cases"] if c["side"]=="head"}
    dynamic = rows[".ev.dynamic"]
    literal = rows[".ev.literal"]
    groups = {c["root"]["id"]:c for c in model["captures"]["head"]}
    stale = "2040.01.02/trades/retired"
    replaced = groups["first"]
    stale_hash = replaced["windows"][0]["after"]["files"][stale]["sha256"]
    with launch() as browser:
        def at(page):
            browser.wait("location.pathname.endsWith('/' + arguments[0])", [page])

        def window(article, root):
            selector = "#"+article["id"]+" > section"
            browser.wait("Array.from(document.querySelectorAll(arguments[0])).some(s=>s.querySelector('h4')?.innerText === arguments[1])",
                         [selector,root+" · 1"])
            index = browser.js("return Array.from(document.querySelectorAll(arguments[0])).findIndex(s=>s.querySelector('h4')?.innerText===arguments[1])",
                               selector,root+" · 1")
            return selector+":nth-of-type("+str(index+1)+")"

        def open_summary(scope, suffix):
            selector = scope+" details > summary"
            label = browser.js("return Array.from(document.querySelectorAll(arguments[0])).find(s=>s.textContent.endsWith(arguments[1]))?.innerText",
                               selector, suffix)
            if not label:
                raise ValueError(f"Missing evidence disclosure {suffix}")
            browser.click(selector,label)

        browser.command("Navigate",{"url":(bundle/"index.html").as_uri()})
        browser.click('a[href="review.html"]')
        at("review.html")
        browser.click('a[href="eod.html#'+literal["id"]+'"]')
        at("eod.html")
        browser.wait("location.hash==='#'+arguments[0]",[literal["id"]])
        err = window(literal,"blocked")
        browser.wait("document.querySelector(arguments[0]).innerText.includes('Enclosing q expression error · type')",[err])
        open_summary(err,"added files")
        browser.wait("document.querySelector(arguments[0]).innerText.includes('2040.01.02/trades/qty')",[err])
        open_summary(err,"After · independent table readback")
        browser.wait("document.querySelector(arguments[0]).innerText.includes('unavailable')",[err])
        rec = window(dynamic,"first")
        browser.wait("document.querySelector(arguments[0]).innerText.includes('outside the new .d schema')",[rec])
        open_summary(rec,"same bytes files")
        browser.wait("document.querySelector(arguments[0]).innerText.includes(arguments[1])",[rec,stale_hash])
        browser.wait("document.querySelector(arguments[0]).innerText.includes(arguments[1])",[rec,replaced["receipt"]["sha256"]])
        browser.click("#"+dynamic["id"]+' a[href^="source.html#"]')
        src = dynamic["source"]
        browser.wait("location.pathname.endsWith('/source.html') && document.querySelector('#file').value==='sites.q' && "
                     "Number(document.querySelector('#line').value)===arguments[0] && "
                     "document.querySelector('.source-line.current mark')?.title==='UTF-8 byte column '+arguments[1] && "
                     "document.querySelector('.source-line.current mark')?.textContent==='.' && "
                     "document.querySelector('.source-line.current mark')?.nextSibling?.textContent.startsWith('Q.dpt[')",
                     [src["line"],src["column"]])
        browser.command("Back")
        at("eod.html")
        browser.command("Refresh")
        at("eod.html")
        browser.wait("document.querySelector(arguments[0]).innerText.includes(arguments[1])",[rec,replaced["receipt"]["sha256"]])
        browser.command("Navigate",{"url":(bundle/"index.html").as_uri()})
        browser.click('nav.related a[href="eod.html"]')
        at("eod.html")
        system = json.loads((bundle/"data/system.json").read_bytes())
        index, = [i for i,fn in enumerate(system["functions"]) if fn["name"]==".ev.dynamic" and fn["path"]=="sites.q"]
        browser.command("Navigate",{"url":(bundle/"index.html").as_uri()+"#function/"+str(index)})
        browser.wait("document.querySelector('h2.fn-title')?.textContent==='.ev.dynamic'")
        open_summary("#content","source sites")
        browser.click('#content a[href="eod.html#'+dynamic["id"]+'"]')
        browser.wait("location.pathname.endsWith('/eod.html') && location.hash==='#'+arguments[0]",[dynamic["id"]])
        agent = browser.js("return navigator.userAgent.match(/Firefox\\/[0-9.]+/)[0]")
    return dict(browser=agent,network_interfaces=interfaces,base=model["base"],head=model["head"],
                navigation=["bundle home","change review","selected head literal save","q error","three added files",
                            "unavailable readback","old column survivor and digest","head source byte marker","Back","reload",
                            "bundle home related artifacts","end-of-day report","unchanged function permalink","observed head save"],
                utf8_source={k:src[k] for k in ("path","line","column","helper","blob")},surviving_file_sha256=stale_hash,
                original_capture_sha256=replaced["receipt"]["sha256"])


if __name__=="__main__":
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("bundle",type=Path)
    print(json.dumps(check(args.parse_args().bundle),sort_keys=True,indent=2))
