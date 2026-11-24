"""Explorer regressions for authored guides, source anchors, provenance and offline rendering."""
import base64
import hashlib
from html.parser import HTMLParser
import json
from unittest import TestCase

from atlas.explore import build_explorer, catalog_search, tour_document
from atlas.explorer_view import render_explorer
from atlas.guide import validate_guide
from atlas.index import Snapshot
from atlas.repository import AtlasError


def model():
    step = {"path":"src/order.q", "symbol":".orders.price", "description":"Inspect the stored price."}
    guide = validate_guide({"catalog":{"Reprice":{"aliases":["reset marks"],"owner":"Desk","tests":["unrun"]}},
                            "tours":{"Inspect pricing":{"steps":[step]}}})
    snap = Snapshot("a" * 40)
    snap.config = {"processes":{"RDB":["src/*"], "Empty":["other/*"]}, "capabilities":{"Reprice":[".orders.*"]}, **guide}
    for name, path, processes in [(".orders.price","src/order.q",["RDB"]), (".orders.close","src/close.q",["RDB"]),
                                  (".gateway.route","gateway/q.q",[]), (".orders.price","other/dupe.q",["Empty"])]:
        src = name + ':{[]"</script><img src=x>"}'
        d = dict(name=name, path=path, capabilities=["Reprice"], processes=processes, line=2,end_line=2,
                 source=src,facts=[],ambiguous=name==".orders.price")
        snap.definitions[path,name] = d
        snap.groups[name].append(d)
        snap.blobs[path] = "blob"
    snap.definitions["src/close.q",".orders.close"]["facts"] = [
        {"kind":"application-candidate","target":".orders.price","line":2,"column":12}]
    snap.definitions["src/order.q",".orders.price"]["facts"] = [
        {"kind":"write-column-by-name","target":"trade.px","line":2,"column":2}]
    run={"tests":[{"id":"test1","label":"price","status":"pass","functions":[".orders.price"],
                   "locations":{".orders.price":["src/order.q"]}}],
         "binding":"Recorded commit matches","diagnostics":[],"limitations":[]}
    return snap, run


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = None
        self.scripts = {}
        self.refs = []
        self.csp = None
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy":
            self.csp = attrs["content"]
        if tag == "script":
            self.active = attrs.get("id","app")
            self.scripts[self.active] = ""
        self.refs.extend(v for k,v in attrs.items() if k in {"href","src"})
    def handle_endtag(self, tag):
        if tag == "script": self.active = None
    def handle_data(self, value):
        if self.active: self.scripts[self.active] += value


class ExplorerTests(TestCase):
    def test_calls_catalog_and_evidence_are_file_bound(self):
        snap, run = model()
        doc = build_explorer(snap,run)
        rows = {d["path"]:d for d in doc["functions"]}
        self.assertEqual(rows["src/close.q"]["calls"],[{"id":rows["src/order.q"]["id"],"line":2}])
        self.assertEqual(rows["src/order.q"]["tests"],["test1"])
        self.assertEqual(rows["other/dupe.q"]["tests"],[])
        row, = catalog_search(doc, "MARKS desk")
        self.assertEqual((row["declared_tests"],row["observed_tests"]),(["unrun"],["test1"]))
        self.assertIn("src/order.q",[f["path"] for f in row["functions"]])
        self.assertEqual(doc["tables"][0]["sites"][0]["function"], rows["src/order.q"]["id"])
        self.assertTrue(any(p["unassigned"] for p in doc["processes"]))

    def test_canonical_model_and_commit_pinned_tour(self):
        snap, run = model()
        doc = build_explorer(snap,run)
        self.assertEqual(doc,build_explorer(snap,run))
        tour = tour_document(doc,"Inspect pricing")
        self.assertEqual(tour["ref"],snap.revision)
        self.assertEqual(tour["steps"][0]["line"],2)
        self.assertEqual(tour["steps"][0]["file"],"src/order.q")
        snap.config["tours"]["Inspect pricing"]["steps"][0]["symbol"] = ".gone"
        stale = build_explorer(snap,run)
        self.assertIsNone(stale["tours"][0]["steps"][0]["function"])
        with self.assertRaisesRegex(AtlasError, "unresolved source anchors"):
            tour_document(stale,"Inspect pricing")

    def test_explorer_is_self_contained_and_source_is_inert(self):
        snap, run = model()
        doc=build_explorer(snap,run)
        doc["related"]=[{"title":"Review","href":"review.html"},{"title":"Outside","href":"https://invalid.example"}]
        page=Page()
        page.feed(render_explorer(doc))
        self.assertEqual(json.loads(page.scripts["project"]),doc)
        self.assertNotIn("</script>",page.scripts["project"])
        self.assertTrue(all(r.startswith("#") or r=="review.html" for r in page.refs))
        digest=base64.b64encode(hashlib.sha256(page.scripts["app"].encode()).digest()).decode()
        self.assertIn("sha256-"+digest,page.csp)
        self.assertIn("default-src 'none'",page.csp)

    def test_only_evidence_linked_committed_test_source_is_included(self):
        snap, run = model()
        test = "tests/test_pricing.q"
        snap.blobs[test] = "blob"
        snap.unavailable.add(test)  # q test DSL could not be parsed.
        snap.source_lines[test] = ["suite [] {", "  n musteq 2", "}"]
        snap.source_lines["src/order.q"] = ["unrelated full file"]
        run["tests"][0]["file"] = test
        scripts = {s["path"]: s for s in build_explorer(snap, run)["scripts"]}
        self.assertFalse(scripts[test]["indexed"])
        self.assertIn("n musteq 2", scripts[test]["test_source"])
        self.assertNotIn("test_source", scripts["src/order.q"])
        run["tests"][0]["file"] = "../outside.q"
        self.assertFalse(any("test_source" in f for f in build_explorer(snap, run)["scripts"]))

    def test_guide_validation_rejects_bad_steps_and_paths(self):
        for path in ("/src/a.q","../a.q","C:/src/a.q",r"a\b.q",".","./a.q"):
            with self.subTest(path=path), self.assertRaises(AtlasError):
                validate_guide({"tours":{"Broken":{"steps":[{"path":path,"symbol":"a","description":"open"}]}}})
        for document in ({"catalog":{"A":{"tests":"t"}}},{"tours":{"Empty":{"steps":[]}}},
                         {"catalog":{"A":{"description":42}}},{"tours":{"Bad":{"step":[]}}}):
            with self.subTest(document=document), self.assertRaises(AtlasError):
                validate_guide(document)
