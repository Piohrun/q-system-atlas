"""Reproduce public and synthetic point-to-point call evidence and optional offline Firefox checks."""
import argparse
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(ROOT))
from examples.browser_scale.firefox import launch
from examples.call_paths.fixture import create

PUBLIC = "85c08ff192b0a103b323246c7300a37919be6159"


def check_browser(bundle, start, end, source, line, column, same_length):
    if [name for _,name in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Use a private loopback-only network namespace")
    with launch() as browser:
        browser.command("Navigate", {"url":(bundle/"index.html").resolve().as_uri()})
        browser.click('nav a[href="#call-paths"]')
        browser.wait("document.querySelector('#call-from') !== null")
        browser.type_into("#call-from",start)
        browser.type_into("#call-to",end)
        browser.click(".call-path-form button")
        browser.wait("document.querySelector('#call-path-result h2')?.textContent==='source path found'")
        hash_at_result=browser.js("return location.hash")
        labels=browser.js("return Array.from(document.querySelectorAll('#call-path-result ol li'), e=>e.innerText)")
        if len(labels)!=2 or (same_length != browser.js("return document.querySelector('#call-path-result').textContent.includes('Several shortest')")):
            raise ValueError("Browser route or tie indication differs from expected source")
        browser.click('#call-path-result li:last-child a[href^="source.html"]')
        browser.wait("location.pathname.endsWith('source.html') && document.querySelector('.source-line.current') && document.body.innerText.includes(arguments[0])",[source])
        params=browser.js("return Object.fromEntries(new URLSearchParams(location.hash.slice(1)))")
        if (params["path"],int(params["line"]),int(params["column"])) != (source,line,column):
            raise ValueError("Citation points to the wrong file or UTF-8 byte column")
        browser.command("Back")
        browser.wait("location.hash===arguments[0] && document.querySelector('#call-path-result h2')?.textContent==='source path found'",[hash_at_result])
        controls = {}
        if same_length:
            for alias, origin, destination, phrase in (
                ("guarded", ".risk.maybe", ".shared.finish", "order>0"),
                ("inactive", ".risk.never", ".shared.finish", "inactive literal branch"),
                ("competing", ".risk.amb", ".fees.rate · fee-b.q", "competing or runtime binding"),
                ("dictionary", ".risk.choose", ".shared.finish", "unresolved-apply-or-index"),
                ("table", ".risk.tableCall", ".shared.finish", "declared table binding"),
                ("literal", ".risk.dataCall", ".shared.finish", "declared data binding"),
                ("collision", ".risk.query", ".shared.finish", "qSQL column or binding"),
            ):
                browser.type_into("#call-from",origin)
                browser.type_into("#call-to",destination)
                browser.click(".call-path-form button")
                browser.wait("document.querySelector('#call-path-result')?.textContent.includes(arguments[0])",[phrase])
                controls[alias]=browser.js("return document.querySelector('#call-path-result h2').textContent")
        assert hash_at_result.endswith("/"+browser.js("return JSON.parse(document.querySelector('#project').textContent).revision"))
        stale = hash_at_result.rsplit("/",1)[0]+"/"+"0"*40
        browser.command("Navigate", {"url":(bundle/"index.html").resolve().as_uri()+stale})
        browser.wait("document.querySelector('#content').textContent.includes('different Git revision') && !document.querySelector('#call-path-result')")
        return dict(hops=labels, source=params, back_restored=True, stale_revision_rejected=True, additional_results=controls)



def run(repo, ref, origin, destination, process=None):
    args=[sys.executable,str(ROOT/"qatlas"),"call-path",origin,destination,"--repo",str(repo),"--ref",ref,"--format","json"]
    if process: args.extend(["--process",process])
    return json.loads(subprocess.check_output(args))


def check(public, browser, q):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        synthetic = root/"risk"
        ref = create(synthetic)
        result={}
        for label,repo,sha,start,end,scope,expected,expected_path,expected_line,expected_col in (
                ("public",public,PUBLIC,".u.sub",".u.sel",None,[".u.add",".u.sel"],"tick/u.q",14,105),
                ("synthetic",synthetic,ref,".risk.approve",".shared.finish","risk",[".risk.left",".shared.finish"],"risk.q",2,None)):
            r=run(repo,sha,start,end,scope)
            assert [h["callee"]["name"] for h in r["hops"]]==expected
            for hop in r["hops"]:
                s=hop["site"]
                raw=subprocess.check_output(["git","-C",str(repo),"cat-file","blob",s["blob"]])
                text=raw.split(b"\n")[s["line"]-1][s["column"]-1:s["end_column"]-1].decode()
                assert text in (hop["callee"]["name"],hop["callee"]["name"].split(".")[-1])
            reverse=run(repo,sha,end,start,scope)
            assert reverse["status"]=="no supported source path"
            result[label]=dict(revision=sha,route=r,reverse=reverse["status"])
            if browser:
                bundle=root/(label+"-bundle")
                subprocess.run([sys.executable,str(ROOT/"qatlas"),"bundle","--repo",str(repo),"--base",sha,
                                "--head",sha,"--out",str(bundle)],check=True,stdout=subprocess.DEVNULL)
                result[label]["browser"]=check_browser(bundle,start,end,expected_path,expected_line,
                                                       expected_col or r["hops"][-1]["site"]["column"],label=="synthetic")
        if q:
            loader=b'useAlternate:0b\n'+b''.join(b'\\l '+f.encode()+b'\n' for f in ("risk.q","shared.q","limits.q"))
            trial=subprocess.run([q,"-q"],cwd=synthetic,input=loader+(
                b'if[not (8~.risk.approve[3]);exit 1]\n'
                b'if[not (6~.risk.choose[`A`B!5 6;`B]);exit 1]\n'
                b'if[not (3~.risk.never[3]);exit 1]\n'
                b'-1 "THREE SOURCE CONTROLS PASSED ",string[.z.K]," ",string .z.k;\nexit 0\n'
            ),capture_output=True,timeout=15)
            if trial.returncode or trial.stderr or b"THREE SOURCE CONTROLS PASSED" not in trial.stdout:
                raise ValueError(repr((trial.returncode,trial.stdout,trial.stderr)))
            result["native_synthetic"]=trial.stdout.decode().strip()
        return result


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--tick",type=Path,required=True)
    cli.add_argument("--browser",action="store_true")
    cli.add_argument("--q",type=Path)
    args = cli.parse_args()
    print(json.dumps(check(args.tick.resolve(),args.browser,args.q),indent=2,sort_keys=True))
