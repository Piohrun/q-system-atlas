from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlsplit

from atlas.investigation import replay_links

ROOT = Path(__file__).resolve().parents[1]


class Page(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.ids, self.anchors = set(), []
        self.feed(content)
    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if "id" in d: self.ids.add(d["id"])
        if tag == "a" and "href" in d: self.anchors.append(d["href"])


class InvestigationTests(unittest.TestCase):
    def test_writer_to_reader_assertion_replay_and_back(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"demo"
            subprocess.run([ROOT/"qatlas","system-demo","--out",out],check=True,capture_output=True)
            read=lambda n:json.loads((out/"data"/(n+".json")).read_bytes())
            project=read("system")
            review=(out/"review.html").read_text()
            board=review.split('id="investigate-0"',1)[1].split('</dl></section>',1)[0]
            self.assertIn("Market data engineering",board)
            self.assertIn("Follow an intraday price",board)
            self.assertIn("requires the same invocation-time dataset",board)
            self.assertIn("inspect assertion file tests/test_pricing.q",board)
            self.assertIn("harness-declared implementation",board)
            self.assertNotIn("trace.html#at-event-",board)
            pages={n:Page((out/n).read_text()) for n in ("review.html","replay-1.html")}
            hrefs=Page(board)
            deep=[]
            for href in hrefs.anchors:
                bits=urlsplit(href)
                self.assertTrue((out/bits.path).is_file())
                if bits.path in pages:
                    self.assertIn(bits.fragment,pages[bits.path].ids)
                if bits.path=="index.html" and bits.fragment.startswith("function/"):
                    fn = project["functions"][int(bits.fragment.split("/")[1])]
                    deep.append(fn["name"])
                if bits.path=="source.html":
                    self.assertEqual(parse_qs(bits.fragment)["path"],["src/pricing.q"])
            self.assertIn(".risk.exposure",deep)
            writer=next(f for f in project["functions"] if f["name"]==".desk.reprice")
            self.assertEqual(writer["review_change"],0)
            trade=next(t for t in project["tables"] if t["name"]=="trade")
            self.assertEqual(trade["review_changes"],[dict(name=".desk.reprice",path="src/pricing.q",change=0)])

    def test_span_binding_requires_source_scope_digest_name_and_declaration_line(self):
        binding={("a.q",".x.fn"):dict(line=7)}
        impl=dict(source="a",line=7)
        span=dict(function=".x.fn",implementation=impl,process="rdb",outcome="return")
        source=dict(id="a",path="a.q",scope="revision",verified=True)
        run=dict(run_id="one",sources=[source],events=[],spans=[span])
        picks=lambda:replay_links([("replay-1.html",run)],binding)
        self.assertEqual(picks()["a.q",".x.fn"][0]["href"],"replay-1.html#at-span-0")
        for key,bad in (("scope","harness"),("verified",False),("path","another.q")):
            original=source[key]
            source[key]=bad
            self.assertFalse(picks())
            source[key]=original
        impl["line"]=8
        self.assertFalse(picks())
        span.pop("implementation")
        self.assertFalse(picks())

    def test_writes_need_unique_statement_and_never_join_on_topic(self):
        binding={("a.q",".x.fn"):dict(line=1)}
        marker=dict(status="marker only",site=None,process="rdb",seq=1,kind="insert",phase="after",topic="trade")
        comparison=dict(sites=[dict(path="a.q",function=".x.fn")],markers=[marker])
        run=dict(run_id="r",sources=[],events=[dict(process="rdb",seq=1)],write_comparison=comparison)
        self.assertFalse(replay_links([("trace.html",run)],binding))
        marker.update(status="declared statement matches source",site=0)
        row,=replay_links([("trace.html",run)],binding)["a.q",".x.fn"]
        self.assertEqual(row["href"],"trace.html#at-event-0")
        self.assertIn("after insert marker",row["label"])


if __name__=="__main__":
    unittest.main()
