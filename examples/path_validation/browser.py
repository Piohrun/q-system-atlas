"""Read the actual route status and confirmed token from a local Firefox session."""
import argparse
import json
from pathlib import Path
import socket
import subprocess
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
from examples.browser_scale.firefox import launch


def run(atlas,project,bundle):
    if [n for _,n in socket.if_nameindex()]!=["lo"]:
        raise ValueError("Run the browser in a private loopback namespace.")
    subprocess.run([atlas,"bundle","--repo",project,"--base","HEAD","--head","HEAD","--out",bundle],check=True,capture_output=True)
    read=[]
    with launch() as b:
        for name in ("eachBoth","curried","constructed","shadowEach"):
            b.command("Navigate",{"url":(bundle/"index.html").resolve().as_uri()})
            b.wait("document.querySelector('nav a[href=\"#call-paths\"]') !== null")
            b.click('nav a[href="#call-paths"]')
            b.wait("document.querySelector('#call-from') !== null")
            b.type_into("#call-from",".pathcheck."+name)
            b.type_into("#call-to",".pathcheck.combine")
            b.click(".call-path-form button")
            b.wait("document.querySelector('#call-path-result h2') !== null")
            row=dict(name=name,status=b.js("return document.querySelector('#call-path-result h2').textContent"),
                     evidence=b.js("return document.querySelector('#call-path-result').innerText"))
            if row["status"]=="source path found":
                b.click('#call-path-result ol li:last-child a[href^="source.html"]')
                b.wait("document.querySelector('.source-line.current mark') !== null")
                row["location"]=b.js("""const p=new URLSearchParams(location.hash.slice(1)), l=document.querySelector('.source-line.current');
                    return [p.get('path'),Number(p.get('line')),Number(p.get('column')),l.querySelector('mark').textContent]""")
                b.command("Back")
                b.wait("document.querySelector('#call-path-result h2')?.textContent==='source path found'")
            read.append(row)
    return read


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--atlas",required=True,type=Path)
    p.add_argument("--project",required=True,type=Path)
    p.add_argument("--bundle",required=True,type=Path)
    a=p.parse_args()
    print(json.dumps(run(a.atlas.resolve(),a.project.resolve(),a.bundle.resolve()),sort_keys=True,indent=2))
