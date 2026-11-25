"""SVG diagrams link to the same checked evidence as the adjoining HTML reports."""
import json
from pathlib import Path
import re
import unittest
from xml.etree import ElementTree as ET

from atlas.evidence_svg import lineage_diagrams, sequence_diagram
from atlas.lineage import render_lineage_document
from atlas.runtime import validate_trace
from atlas.runtime_view import _anchors, render_runtime_document
from atlas.source_browser import bundle_citations

NS = {"s":"http://www.w3.org/2000/svg"}


def svgs(html):
    return [ET.fromstring(x) for x in re.findall(r"<svg\b[^>]*>.*?</svg>", html, re.S)]


def operation():
    return dict(operation="select", function=".desk.gross", path="calc.q", line=2, column=4, processes=["rdb"],
                inputs=[dict(kind="binding", name=".trade")], destination=dict(kind="return", name=".desk.gross"),
                effect="read", unknown=[], columns=[
                    dict(role="value", inputs=[".trade.price",".trade.quantity"], output="gross",
                         line=2,column=17, expression="price*quantity"),
                    dict(role="filter", inputs=[".trade.active"], output=None,line=2,column=41,expression="active")])


class LineageDiagramTests(unittest.TestCase):
    def test_field_edges_retain_role_and_exact_source_location(self):
        op=operation()
        report={"revision":"f"*40,"diagnostics":[],"operations":[op]}
        sources={"paths":{"calc.q":{"head":{"oid":"a","unavailable":False}}},"blobs":{"a":{"lines":["", "example"]}}}
        with bundle_citations(sources):
            doc=render_lineage_document(report)
        svg,=svgs(doc)
        links={a.get("aria-label"):a.get("href") for a in svg.findall("s:a",NS)}
        self.assertEqual(links[".trade.price to .desk.gross.gross, value, calc.q:2:17"],
                         "source.html#side=head&path=calc.q&line=2&column=17")
        self.assertIn(".trade.active to .desk.gross, filter, calc.q:2:41",links)
        self.assertEqual(len(svg.findall("s:a/s:rect",NS)),5)
        self.assertIn('id="lineage-op-0-col-1"',doc)
        self.assertIsNotNone(svg.find("s:desc",NS))
        standalone,=svgs(render_lineage_document(report))
        self.assertTrue(all(a.get("href").startswith("#lineage-op-0") for a in standalone.findall("s:a",NS)))

    def test_scoped_walk_and_unresolved_destinations(self):
        op=operation();op["processes"]=["rdb","hdb"]
        trace={"hops":[dict(input=".trade.price",output=".desk.gross.gross",role="value",scope_kind="process",
            scope=scope,path="calc.q",function=".desk.gross",line=2,column=4,multiple_producers=ambiguous)
            for scope,ambiguous in (("rdb",True),("hdb",False))]}
        doc=lineage_diagrams({"trace":trace,"operations":[op]})
        a,b=svgs(doc)
        self.assertIn("multiple producers","".join(a.itertext()))
        self.assertNotIn("multiple producers","".join(b.itertext()))
        self.assertNotIn(".trade.quantity",doc)
        self.assertEqual(len({a.find("s:title",NS).get("id"),b.find("s:title",NS).get("id")}),2)
        op["destination"]["resolution"]="invocation-namespace"
        self.assertFalse(lineage_diagrams({"operations":[op]}))

    def test_long_source_links_and_field_accessible_names_survive_visible_clipping(self):
        from urllib.parse import parse_qs, urlsplit
        op=operation()
        path=("nested folder/"*30)+"源.q"
        symbol=".trade."+"f"*260
        op.update(path=path)
        op["columns"][0]["inputs"]=[symbol]
        source={"paths":{path:{"head":{"oid":"a","unavailable":False}}},"blobs":{"a":{"lines":["","query"]}}}
        with bundle_citations(source):
            svg,=svgs(lineage_diagrams({"operations":[op]}))
        link=svg.find("s:a",NS)
        self.assertIn(symbol,link.get("aria-label"))
        self.assertIn(path,link.find("s:title",NS).text)
        self.assertEqual(parse_qs(urlsplit(link.get("href")).fragment)["path"],[path])
        visible = [row.text for row in link.findall("s:text", NS)]
        self.assertEqual(len(visible), 2)
        self.assertIn("…", visible[-1])

    def test_relative_symbol_links_show_the_single_statement_resolution_boundary(self):
        op=operation()
        target=dict(kind="named-table",name=".trade",resolution="invocation-namespace")
        op.update(effect="named-write", operation="update", inputs=[target], destination=target)
        doc=lineage_diagrams({"operations":[op]})
        self.assertIn("active q namespace at invocation",doc)
        self.assertIn(".trade.price to .trade.gross",doc)
        self.assertFalse(lineage_diagrams({"operations":[op],"trace":{"hops":[]}}))

    def test_limits_and_text_escaping(self):
        op=operation()
        op["function"]="<script>alert(1)</script>"
        op["columns"]*=12
        doc=lineage_diagrams({"operations":[op]*100})
        self.assertEqual(len(svgs(doc)),4)
        self.assertNotIn("<script>",doc)
        self.assertIn("&lt;script&gt;",doc)
        for graph in svgs(doc):
            self.assertEqual(len(graph.findall("s:a/s:path[@stroke-width='2']",NS)),10)
        self.assertIn("bounded selection",doc)


class SequenceDiagramTests(unittest.TestCase):
    def model(self):
        src=Path(__file__).resolve().parents[1]/"examples/replay_matrix/recorded/trace.json"
        raw=json.loads(src.read_bytes())
        return validate_trace(raw,raw["revision"])

    def test_recorded_fanout_links_only_verified_recipients(self):
        view=self.model()
        doc=render_runtime_document(view)
        svg,=svgs(doc)
        pairs=svg.findall("s:a[s:path]",NS)
        by_id=_anchors(view)
        expected={"#"+by_id[d["recipient"],d["receive_seq"]] for d in view["deliveries"]}
        self.assertEqual({a.get("href") for a in pairs},expected)
        self.assertEqual(len(expected),4)
        hollow=svg.findall("s:a/s:circle[@fill='white']",NS)
        self.assertEqual(len(hollow),1)
        self.assertIn("unpaired","".join(svg.itertext()))
        for a in svg.findall("s:a",NS):
            self.assertIn('id="'+a.get("href")[1:]+'"',doc)

    def test_preview_boundary_is_distinct_from_an_unmatched_endpoint(self):
        view=self.model()
        send=dict(view["events"][-1],process="tp",kind="send",correlation='</a><script>x</script>',topic="<trade>")
        # A confirmed receipt at the subscriber can legitimately reference a send beyond the preview.
        extras=[dict(send,seq=n) for n in (13,14,15)]
        view["events"].extend(extras)
        view["deliveries"][0]["send_seq"]=15
        doc=sequence_diagram(view,_anchors(view))
        svg,=svgs(doc)
        self.assertIn("peer outside preview","".join(svg.itertext()))
        self.assertNotIn("<script>",doc)
        self.assertIn("&lt;trade&gt;",doc)
        self.assertLessEqual(len(svg.findall("s:a/s:circle",NS)),24)

    def test_no_correlation_produces_no_arrows(self):
        view=self.model()
        view["deliveries"]=[]
        svg,=svgs(sequence_diagram(view,_anchors(view)))
        self.assertFalse(svg.findall("s:a/s:path",NS))
        self.assertFalse(sequence_diagram(dict(events=[],deliveries=[]),{}))
