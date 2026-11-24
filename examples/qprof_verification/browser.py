"""Follow a measured native qprof group, a withheld replacement and a profiling warning in Firefox."""
from argparse import ArgumentParser
import json
from pathlib import Path
import socket
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"browser_scale"))
from firefox import launch


def check(bundle):
    if [n for _,n in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Run in a Linux network namespace with loopback enabled.")
    bundle=bundle.resolve()
    model=json.loads((bundle/"data/qprof.json").read_bytes())
    capture={r["run_id"]:r for r in model["captures"]["head"]}
    def article(run,name):
        return next(f["id"] for f in capture[run]["functions"] if f["name"]==name)
    main=article("crlf",".pv.routed")
    replacement=article("clipped-spaces",".pv.inner")
    guarded=article("lexical-crlf",".pv.literalraw")
    grouped=article("crlf",".pv.quote")
    unit_row,=[r for r in capture["crlf"]["groups"] if r["name"]==".pv.routed"]
    with launch() as b:
        b.command("Navigate",{"url":(bundle/"index.html").as_uri()})
        b.click('a[href="review.html"]')
        b.wait("location.pathname.endsWith('/review.html')")
        b.click(f'a[href="qprof.html#{main}"]')
        b.wait("location.hash==='#'+arguments[0] && location.pathname.endsWith('/qprof.html')",[main])
        b.wait("document.getElementById(arguments[0]).closest('section').innerText.includes(arguments[1]) && "
               "document.getElementById(arguments[0]).closest('section').innerText.includes('quote-reader')",
               [main,capture["crlf"]["artifacts"]["rows"]["sha256"]])
        b.wait("Array.from(document.querySelectorAll('#'+arguments[0]+' th')).map(x=>x.innerText).join('|')"
               ".includes('Count|Total elapsed (ns)|Own elapsed (ns)')",[main])
        rendered=b.js("return Array.from(document.querySelector('#'+arguments[0]+' tbody tr').cells).map(x=>x.innerText)",main)
        assert [v.replace(",","") for v in rendered[1:4]]==[str(unit_row[k]) for k in ("count","total_ns","own_ns")]
        b.click(f'#{main} td a[href^="source.html#"]')
        origin=unit_row["source"]
        b.wait("location.pathname.endsWith('/source.html') && document.querySelector('#side').value==='head' && "
               "document.querySelector('#file').value==='worker.q' && Number(document.querySelector('#line').value)===arguments[0] && "
               "document.querySelector('.source-line.current mark')?.title==='UTF-8 byte column '+arguments[1] && "
               "document.querySelector('.source-line.current mark')?.textContent==='p'",[origin["line"],origin["column"]])
        b.command("Back")
        b.wait("location.hash==='#'+arguments[0]",[main])
        b.command("Refresh")
        b.wait("document.getElementById(arguments[0]).innerText.includes('.pv.routed')",[main])
        b.wait("document.getElementById(arguments[0]).innerText.includes('digest differs') && "
               "!document.querySelector('#'+arguments[0]+' td a')",[replacement])
        b.wait("document.getElementById(arguments[0]).innerText.toLowerCase().includes('tab')",[guarded])
        b.wait("document.getElementById(arguments[0]).innerText.includes('2 outer expressions share this count') && "
               "document.getElementById(arguments[0]).innerText.includes('through line 10')",[grouped])
        b.command("Navigate",{"url":(bundle/"index.html").as_uri()})
        b.click('nav.related a[href="qprof.html"]')
        b.wait("location.pathname.endsWith('/qprof.html')")
        browser=b.js("return navigator.userAgent.match(/Firefox\\/[0-9.]+/)[0]")
    return dict(browser=browser,network_interfaces=["lo"],checked_run="crlf",function=".pv.routed",source={k:origin[k] for k in ("path","line","column","blob")},
                original_raw_sha256=capture["crlf"]["artifacts"]["rows"]["sha256"],rendered_measurement=rendered[:4],
                checked=["bundle home to change review","head qprof group","exact count/total ns/own ns","head source byte","Back","reload",
                         "unlinked same-prefix hot replacement","double-expression and conditional groups","raw-tab semantic warning",
                         "bundle home to profile report"])


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("bundle",type=Path)
    print(json.dumps(check(cli.parse_args().bundle),indent=2,sort_keys=True))
