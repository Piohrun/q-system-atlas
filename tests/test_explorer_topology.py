"""A process-map declaration belongs to its process and its exact source use."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from atlas.explore import build_explorer
from atlas.explorer_view import render_explorer
from atlas.deployment import build_deployment
from atlas.workspace import snapshot


class ProcessMapTest(unittest.TestCase):
    def test_process_aliases_and_dynamic_handles_keep_their_source_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = Path(__file__).resolve().parents[1] / "examples/deployment"
            shutil.copytree(source, root, dirs_exist_ok=True)
            spec = json.loads((root / ".qatlas.json").read_bytes())
            spec["processes"]["shadow/x~"] = ["tp.q"]
            spec["deployment"]["ipc_aliases"]["shadow/x~"] = {".wire.dest": "hdb", ".unused.handle":"tp"}
            (root / ".qatlas.json").write_text(json.dumps(spec))
            (root / "loose.q").write_text(".loose:{[h;table;rows] neg[h] (`upd;table;rows)}\n")
            subprocess.run(["git","init","-q",root],check=True)
            subprocess.run(["git","-C",root,"add","."],check=True)
            subprocess.run(["git","-C",root,"-c","user.name=Atlas","-c","user.email=atlas@example.invalid",
                            "-c","commit.gpgSign=false","commit","-qm","Process scope"],check=True)
            snap = snapshot(root, "HEAD")
            project = build_explorer(snap)
            model = project["ipc_topology"]
            routes = {(r["process"],r["binding"]):r for r in model["aliases"]}
            expected = build_deployment(snap)
            for d in (d for d in expected["declarations"] if d["kind"]=="ipc_aliases"):
                route = routes[d["process"],d["binding"]]
                self.assertEqual((route["peer"],route["pointer"]), (d["peer"],d["pointer"]))
                self.assertEqual({(project["functions"][s["owner"]]["path"],s["line"],s["column"],s["role"])
                                  for s in route["sites"]},
                                 {(s["path"],s["line"],s["column"],s["role"]) for s in d["source_sites"]})
            self.assertEqual(routes["shadow/x~",".wire.dest"]["pointer"], "/deployment/ipc_aliases/shadow~1x~0/.wire.dest")
            self.assertEqual(routes["tp",".wire.dest"]["peer"],"rdb")
            self.assertEqual(routes["shadow/x~",".wire.dest"]["peer"],"hdb")
            self.assertEqual(routes["shadow/x~",".unused.handle"]["sites"],[])
            self.assertEqual({(s["process"],s["expression"]) for s in model["unresolved_handles"]},
                             {("tp","dest"),("shadow/x~","dest"),(None,"h")})
            self.assertIsNone(project["runtime"])
            self.assertIn('href="#topology"', render_explorer(project))


def firefox_check():
    """Optional network-denied integration check, including actual SVG keyboard navigation."""
    from examples.browser_scale.firefox import launch
    import socket

    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        raise RuntimeError("Run this browser check in a network namespace with private loopback.")
    atlas = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = root / "project"
        shutil.copytree(atlas / "examples/deployment", repo)
        spec = json.loads((repo / ".qatlas.json").read_bytes())
        spec["deployment"]["ipc_aliases"]["tp"][".wire.hist"] = "hdb"
        (repo / ".qatlas.json").write_text(json.dumps(spec))
        subprocess.run(["git","init","-q",repo],check=True)
        subprocess.run(["git","-C",repo,"add","."],check=True)
        subprocess.run(["git","-C",repo,"-c","user.name=Atlas","-c","user.email=atlas@example.invalid",
                        "-c","commit.gpgSign=false","commit","-qm","Fan-out and return route"],check=True)
        page = root / "standalone.html"
        subprocess.run([atlas / "qatlas","explore","--repo",repo,"--html",page],check=True,capture_output=True)
        bundle = root / "bundle"
        subprocess.run([atlas / "qatlas","system-demo","--out",bundle],check=True,capture_output=True)
        with launch() as browser:
            def go(path):
                browser.command("Navigate",{"url":path.as_uri()})
                browser.wait("document.querySelector('.pm-network')?.getBoundingClientRect().height>100")
            go(page)
            nodes = browser.js("return Array.from(document.querySelectorAll('.pm-svg-name'),n=>n.textContent)")
            directions = browser.js("return Array.from(document.querySelectorAll('.pm-svg-edge'),a=>a.getAttribute('aria-label'))")
            assert sorted(nodes) == ["hdb","rdb","tp"] and len(directions)==3
            assert all(any(d.startswith(prefix) for d in directions) for prefix in ("hdb to tp,","tp to hdb,","tp to rdb,"))
            assert not browser.js("return !!document.querySelector('main .architecture-review')")
            browser.js("document.querySelector('.pm-svg-edge[aria-label^=\"tp to rdb,\"]').focus()")
            browser.command("PerformActions",{"actions":[{"type":"key","id":"map","actions":[
                {"type":"keyDown","value":"\ue007"},{"type":"keyUp","value":"\ue007"}]}]})
            browser.wait("!!document.querySelector('.pm-pointer')")
            browser.click(".pm-evidence a")
            browser.wait("!!document.querySelector('.code-line.focused mark')")
            declared = browser.js("return location.hash")
            go(bundle/"index.html")
            browser.click("main .architecture-review")
            browser.wait("location.pathname.endsWith('/index.html') && "
                         "document.querySelector('#atlas-frame iframe')?.contentDocument?.querySelector('#review-takeaway')")
            browser.click('.atlas-shell a[data-page="lineage.html"]')
            linked = 'document.querySelector("#atlas-frame iframe")?.contentDocument?.querySelector(".at-fig svg a[href^=source]")'
            browser.wait("!!(" + linked + ")")
            browser.js(f"const a={linked};a.dispatchEvent(new a.ownerDocument.defaultView.MouseEvent('click',{{bubbles:true,cancelable:true}}));")
            browser.wait("decodeURIComponent(location.hash).includes('source.html#') && "
                         "document.querySelector('#atlas-frame iframe')?.contentDocument?.querySelector('#jump')")
            browser.command("Back")
            browser.wait("decodeURIComponent(location.hash).includes('lineage.html')")
            browser.command("Back")
            browser.wait("decodeURIComponent(location.hash).includes('review.html')")
            browser.command("Back")
            browser.wait("!!document.querySelector('.pm-tabs')")
            browser.click('.pm-tabs a[href^="#topology/observed/"]')
            browser.wait("!!document.querySelector('.pm-svg-edge')")
            observed = browser.js("return Array.from(document.querySelectorAll('.pm-svg-edge'),a=>a.getAttribute('aria-label'))")
            browser.click('.pm-tabs a[href^="#topology/processes/"]')
            browser.wait("!!document.querySelector('.pm-network.processes') && !document.querySelector('.pm-svg-edge')")
            return dict(declared_routes=directions,nodes=nodes,keyboard_source=declared,observed_routes=observed,
                        disconnected_inventory=True,main_review_opened=True)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--firefox"]:
        print(json.dumps(firefox_check(),indent=2))
    else:
        unittest.main()
