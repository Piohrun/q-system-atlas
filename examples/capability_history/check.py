"""Run capability history through the public CLI on synthetic and public-source histories."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.demo import fixture_git
from examples.browser_scale.firefox import launch
from examples.capability_history.fixture import LABEL, create

TICK_BASE = "a7c0083cf5b82d812af03c060e4cff67d941cbdf"
TICK_HEAD = "afc67eda6dfbb2ca89322f702db23ee68c2c7be3"
SUBSCRIBERS = "Subscriber registration"


def overlay(app, donor):
    git = fixture_git(app)
    # Only the throwaway repository gets a new manifest and commits. Nothing from the public tree is loaded as code.
    subprocess.run(["git","-C",app,"fetch","--quiet","--no-tags",str(donor),TICK_HEAD],check=True)
    public = [TICK_BASE, *git("rev-list","--first-parent","--reverse",TICK_BASE+".."+TICK_HEAD).splitlines()]
    guide = {"schema_version":1, "capabilities":{SUBSCRIBERS:[".u.add",".u.sub",".u.sel"]},
             "catalog":{SUBSCRIBERS:{"owner":"Synthetic market data team","description":"Register a subscription and return its initial schema."}}}
    manifest = app/".qatlas.json"
    manifest.write_text(json.dumps(guide,sort_keys=True)+"\n", encoding="utf-8")
    manifest_oid = git("hash-object","-w",str(manifest))
    mapping = {}
    for revision in public:
        git("read-tree", revision)
        git("update-index","--add","--cacheinfo","100644,"+manifest_oid+",.qatlas.json")
        tree = git("write-tree")
        parent = ["-p", next(reversed(mapping))] if mapping else []
        new = git("commit-tree",tree,*parent,"-m",git("show","-s","--format=%s",revision))
        mapping[new] = revision
        original = git("ls-tree","-r",revision).splitlines()
        rebuilt = [line for line in git("ls-tree","-r",new).splitlines() if not line.endswith("\t.qatlas.json")]
        assert original == rebuilt
    return mapping


def read(atlas, repo, target, base, head, *more):
    args = [sys.executable,atlas/"qatlas","history",target,"--kind","capability","--repo",repo,
            "--base",base,"--head",head,"--format","json",*more]
    return json.loads(subprocess.check_output(args))


def gitbytes(repo, revision, path, line):
    return subprocess.check_output(["git","-C",repo,"show",revision+":"+path]).decode().splitlines()[line-1]


def intermediate_from_panel(web, selector, row, overlay_commit, original_line, focus):
    """Follow the rendered before/after evidence link. Verify its revision, blob and exact character."""
    expected = original_line.encode()[focus["column"] - 1:].decode()[0]
    assert web.js("return document.querySelector(arguments[0] + ' mark').textContent", selector) == expected
    relative = web.js("return document.querySelector(arguments[0] + ' a').getAttribute('href')", selector)
    web.click(selector + " a")
    web.wait("location.hash===arguments[0]", [relative])
    excerpt = web.js("return document.querySelector(':target pre').textContent")
    meta = web.js("return Array.from(document.querySelectorAll(':target .meta code'), n => n.textContent)")
    assert meta == [overlay_commit, row["blob"]]
    assert not row["truncated"] and excerpt == row["excerpt"] and excerpt in original_line
    assert not web.js("return Boolean(document.querySelector(arguments[0]))", ':target a[href*="source.html"]')
    web.command("Back")
    web.wait("location.pathname.endsWith('history.html') && !location.hash")
    return dict(line=focus["line"], column=focus["column"], character=expected,
                rendered_excerpt_sha256=sha256(excerpt.encode()).hexdigest(), original_blob=row["blob"])


def check(atlas, donor, browser):
    with TemporaryDirectory(prefix="qatlas-business-history-") as tmp:
        root = Path(tmp)
        repo = root/"synthetic"
        commits = create(repo)
        full = read(atlas,repo,LABEL,commits["base"],commits["removed"])
        cached = read(atlas,repo,LABEL,commits["base"],commits["removed"],"--cache",root/"cache.sqlite")
        assert full == cached and len(full["events"]) == 8
        assert {e["revision"] for e in full["events"]} == set(commits.values()) - {commits[k] for k in ("base","unrelated_q","unrelated_guide")}
        writer = full["events"][0]["changes"][0]
        assert writer["owner"] == ".desk.close" and writer["change"] == "q syntax changed"
        declaration = next(e for e in full["events"] if e["revision"]==commits["guide"])["changes"][0]["declarations"]
        for side, ref in (("before","revert"),("after","guide")):
            assert declaration[side]["blob"] == subprocess.check_output(["git","-C",repo,"rev-parse",commits[ref]+":.qatlas.json"],text=True).strip()
        app = root/"tick"
        mapping = overlay(app,donor)
        start, end = next(iter(mapping)), next(reversed(mapping))
        public = read(atlas,app,SUBSCRIBERS,start,end)
        assert public["transitions_examined"] == 3 and [mapping[e["revision"]] for e in public["events"]] == [TICK_HEAD]
        edit, = public["events"][0]["changes"]
        assert edit["owner"]==".u.add" and edit["change"]=="q syntax changed"
        assert edit["after"][0]["line"]==14 and "`g#" in edit["first_edit"]["after"]["excerpt"]
        assert public["baseline"]["declaration"]["value"] == public["head_state"]["declaration"]["value"]
        for side, ref in (("before",TICK_BASE),("after",TICK_HEAD)):
            e = edit[side][0]
            assert e["blob"] == subprocess.check_output(["git","-C",donor,"rev-parse",ref+":"+e["path"]],text=True).strip()
        bundle = root/"review"
        subprocess.run([sys.executable, atlas/"qatlas","bundle","--repo",app,"--base",start,"--head",end,"--out",bundle,
                        "--history",SUBSCRIBERS,"--history-kind","capability"],check=True,stdout=subprocess.DEVNULL)
        bundled = json.loads((bundle/"data/history.json").read_bytes())
        assert bundled == public
        project = json.loads((bundle/"data/system.json").read_bytes())
        idx, = [i for i,c in enumerate(project["catalog"]) if c["name"]==SUBSCRIBERS and c["history_href"]=="history.html"]
        destinations = []
        reverted_site = None
        if browser:
            synthetic_bundle = root / "reverted"
            subprocess.run([sys.executable, atlas/"qatlas","bundle","--repo",repo,"--base",commits["base"],
                            "--head",commits["removed"],"--history",LABEL,"--history-kind","capability",
                            "--out",synthetic_bundle],check=True,stdout=subprocess.DEVNULL)
            recorded_line = gitbytes(repo, commits["writer"], "close.q", 1)
            assert all(gitbytes(repo, commits[k], "close.q", 1) != recorded_line for k in ("base","removed"))
            shutil.rmtree(repo)
            shutil.rmtree(app)
            assert [n for _,n in socket.if_nameindex()]==["lo"]
            with launch() as web:
                web.command("Navigate",{"url":(bundle/"index.html").as_uri()+"#catalog"})
                web.click(f'a[href="#capability/{idx}"]')
                web.wait("document.querySelector('a[href=\"history.html\"]')")
                web.click('article a[href="history.html"]')
                web.wait("document.querySelector('h1')?.textContent===arguments[0]",[SUBSCRIBERS])
                for side, ref in (("before","base"),("after","head")):
                    # The two documentation commits precede the edit. Its after side is the bundled head.
                    original = public["events"][0]["parent" if side=="before" else "revision"]
                    if original not in (start,end):
                        assert original==public["commits"][-2]["revision"]
                        pos = edit["first_edit"][side]
                        verified = intermediate_from_panel(web, "article:first-of-type .panel:first-child",
                                                           edit[side][0],original,
                                                           gitbytes(donor,mapping[original],"tick/u.q",pos["line"]),pos)
                        destinations.append(dict(side="intermediate",public_revision=mapping[original], **verified))
                        continue
                    web.click("a",f"Open the first edit in the {ref} source")
                    pos=edit["first_edit"][side]
                    web.wait("document.querySelector('.source-line.current mark')")
                    dom = web.js("return document.querySelector('.source-line.current code').textContent")
                    assert dom == gitbytes(donor,mapping[original],"tick/u.q",pos["line"])
                    destinations.append(dict(side=ref,public_revision=mapping[original],line=pos["line"],
                                             column=pos["column"],source_sha256=sha256(dom.encode()).hexdigest()))
                    web.command("Back")
                web.command("Navigate",{"url":(synthetic_bundle/"history.html").as_uri()})
                web.wait("document.querySelector('h1')?.textContent===arguments[0]",[LABEL])
                reverted_site = intermediate_from_panel(web, "article:first-of-type .panel:nth-child(2)",
                                                        writer["after"][0],commits["writer"],recorded_line,
                                                        writer["first_edit"]["after"])
                assert reverted_site["character"] == "`"
        return dict(reverted_intermediate=reverted_site, synthetic=dict(commits=commits,transitions=full["transitions_examined"],events=len(full["events"]),
                                   cache_equal=True, old_test_ids=declaration["before"]["value"]["catalog"]["tests"],
                                   new_test_ids=declaration["after"]["value"]["catalog"]["tests"]),
                    public=dict(overlay_to_upstream=mapping, target=SUBSCRIBERS, public_code_executed=False,
                                changed_function=edit["owner"],source_bytes_verified_on_both_sides=True,
                                syntax_events=len(public["events"]), head_blob=edit["after"][0]["blob"], first_edit=edit["first_edit"]),
                    browser_destinations=destinations)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--atlas",type=Path,default=ROOT)
    p.add_argument("--tick",type=Path,required=True)
    p.add_argument("--browser",action="store_true")
    args=p.parse_args()
    print(json.dumps(check(args.atlas.resolve(),args.tick.resolve(),args.browser),indent=2,sort_keys=True))
