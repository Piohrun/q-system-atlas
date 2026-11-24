"""Use real Firefox keyboard actions to inspect result freshness and original q source."""
from argparse import ArgumentParser
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from examples.browser_scale.firefox import launch
from examples.call_paths.fixture import create

TAB, ENTER = "\ue004", "\ue007"


def key(web, value):
    web.command("PerformActions", {"actions":[{"type":"key","id":"reviewer","actions":[
        {"type":"keyDown","value":value}, {"type":"keyUp","value":value}]}]})
    web.command("ReleaseActions", {})


def heading(web):
    return web.js("return document.querySelector('#call-path-result h2')?.textContent ?? null")


def settle(web):
    web.command("ExecuteAsyncScript", {"script":"const done=arguments[arguments.length-1];"
               "requestAnimationFrame(()=>requestAnimationFrame(()=>done(true)));","args":[]})


def route(web, source, target):
    web.type_into("#call-from", source)
    web.type_into("#call-to", target)
    key(web, ENTER)
    settle(web)


def check_view(bundle, width, fixed):
    with launch() as web:
        web.command("SetWindowRect", {"width":width,"height":900})
        page = (bundle/"index.html").resolve().as_uri()
        web.command("Navigate", {"url":page+"#call-paths"})
        web.wait("document.querySelector('#call-from')")
        route(web, ".risk.approve", ".shared.finish")
        by_enter = heading(web)
        if by_enter != "source path found":
            # Complete the original route with the actual button so we can test the separate stale-result question.
            web.click(".call-path-form button")
            web.wait("document.querySelector('#call-path-result h2')")
        bookmark = web.js("return location.hash")
        web.type_into("#call-to", ".wrong.name")
        visible_while_editing = heading(web)
        key(web, ENTER)
        settle(web)
        invalid_enter = web.js("return document.querySelector('[role=status]').innerText")
        if not invalid_enter:
            web.click(".call-path-form button")
            settle(web)
        invalid_status = web.js("return document.querySelector('[role=status]').innerText")
        after_invalid = heading(web)
        result = dict(viewport=web.js("return innerWidth"),content_width=web.js("return document.documentElement.scrollWidth"),
                      valid_using_enter=by_enter,visible_after_edit=visible_while_editing,
                      invalid_enter_message=invalid_enter,invalid_button_or_enter=invalid_status,
                      visible_after_invalid=after_invalid,bookmark=bookmark)
        if not fixed:
            assert by_enter is None and visible_while_editing == after_invalid == "source path found"
            assert invalid_status and not invalid_enter
            return result
        assert by_enter == "source path found" and not visible_while_editing and not after_invalid
        assert invalid_enter and result["content_width"] <= result["viewport"]
        web.type_into("#call-to", ".shared.finish")
        key(web, ENTER)
        web.wait("document.querySelector('#call-path-result h2')===document.activeElement")
        assert web.js("return location.hash") == bookmark
        # Do not jump straight to a DOM element. Move from the result heading through the real links in tab order.
        for _ in range(9):
            key(web, TAB)
            if web.js("return document.activeElement?.matches('#call-path-result li a[href^=\"source.html\"]')"):
                break
        citation = web.js("return document.activeElement?.getAttribute('href')")
        assert citation and citation.startswith("source.html#")
        key(web, ENTER)
        web.wait("location.pathname.endsWith('/source.html') && document.querySelector('.source-line.current mark')")
        actual = web.js("return Object.fromEntries(new URLSearchParams(location.hash.slice(1)))")
        assert actual == dict(side="head",path="risk.q",line="1",column="23")
        web.command("Back")
        web.wait("document.querySelector('#call-path-result h2')?.textContent==='source path found'")
        assert web.js("return location.hash") == bookmark
        route(web, ".shared.finish", ".risk.approve")
        web.wait("document.querySelector('#call-path-result h2')?.textContent==='no supported source path'")
        result.update(citation=actual,back_to_original=True,reverse=heading(web))
        web.command("Navigate", {"url":page+bookmark})
        web.wait("document.querySelector('#call-path-result h2')?.textContent==='source path found'")
        result["direct_bookmark"] = heading(web)
        web.command("Navigate", {"url":page+bookmark.rsplit("/",1)[0]+"/"+"0"*40})
        web.wait("document.body.innerText.includes('different Git revision')")
        result["stale_revision_refused"] = heading(web) is None
        assert result["stale_revision_refused"]
        return result


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--atlas",type=Path,required=True)
    p.add_argument("--fixed",action="store_true")
    args=p.parse_args()
    assert [name for _,name in socket.if_nameindex()] == ["lo"]
    with TemporaryDirectory(prefix="qatlas-keyboard-") as tmp:
        src=Path(tmp)/"repo"
        revision=create(src)
        bundle=Path(tmp)/"review"
        subprocess.run([args.atlas.resolve(),"bundle","--repo",src,"--base",revision,
                        "--head",revision,"--out",bundle],check=True,stdout=subprocess.DEVNULL)
        result={str(width):check_view(bundle,width,args.fixed) for width in (1280,500)}
        print(json.dumps(dict(revision=revision,views=result),indent=2,sort_keys=True))
