"""The diagram and advisory view must lead to the evidence their labels describe."""
from html.parser import HTMLParser
from xml.etree import ElementTree as ET
import unittest

from atlas.map_release_view import (
    GRAPH_EDGES, PREVIEW, map_anchor, process_anchor, render_map_delta, render_release_impact,
)
from atlas.source_browser import bundle_citations


class Document(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links, self.ids, self.text = [], [], []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "href" in attrs:
            self.links.append(attrs["href"])
        if "id" in attrs:
            self.ids.append(attrs["id"])

    def handle_data(self, text):
        self.text.append(text)


def edge(kind, target, path="price & risk.q", side="head", **extra):
    return dict(kind=kind, source_kind="function", target_kind="column", source=".book.price",
                source_path=path, target=target, basis="source candidate",
                sites=[dict(side=side, path=path, line=2, column=3)], **extra)


def map_report(added=(), removed=(), uncertain=(), name="RDB"):
    counts = dict(added=len(added), removed=len(removed), uncertain=len(uncertain))
    state = dict(present=True, sha256="1"*64, edge_count=11, gap_count=0, gaps=[])
    scope = dict(scope_kind="process", name=name, counts=counts, base=dict(state), head=dict(state),
                 added=list(added), removed=list(removed), uncertain=list(uncertain))
    return dict(scopes=[scope], summary=dict(counts, changed_scopes=bool(added or removed), partial_scopes=0))


def process(name="RDB"):
    side = dict(complete=True, gaps=[], release_sha256="a"*64, semantic_sha256="b"*64,
                topology_sha256="c"*64, contract_sha256="d"*64, load_order=[])
    return dict(process=name, status="reload-review", advice="Review the reload in staging.", base=dict(side),
                head=dict(side), reasons=[dict(kind="q", message="The pricing table write changed.",
                                               head=dict(path="price & risk.q", line=2, column=3))],
                changed_files=[], peers=[], deployed=[])


def svg(html):
    start = html.index('<svg ')
    return ET.fromstring(html[start:html.index('</svg>',start)+6])


class MapReleaseViews(unittest.TestCase):
    def test_shared_endpoint_and_separate_owners_with_revision_specific_evidence(self):
        added = edge("write-column-by-name", "trade.px", target_owner="Tokyo")
        removed = edge("write-column-by-name", "trade.px", side="base", target_owner="London")
        report = map_report([added], [removed])
        both = {side:dict(oid="abc", unavailable=False) for side in ("base","head")}
        model = dict(paths={"price & risk.q": both}, blobs={"abc":dict(lines=["line1", "  update"])})
        with bundle_citations(model):
            html = render_map_delta(report)
        parsed = Document(html)
        picture = svg(html)
        nodes = picture.findall('g')
        self.assertEqual(len(nodes), 3)
        self.assertEqual(sum('trade.px' in n.findtext('title') for n in nodes), 2)
        self.assertEqual(sum('.book.price' in n.findtext('title') for n in nodes), 1)
        for link in picture.findall('a'):
            self.assertIn(link.get('href')[1:], parsed.ids)
        self.assertEqual({a.get('data-direction') for a in picture.findall('a')}, {'added','removed'})
        for side in ("base", "head"):
            self.assertTrue(any(f'side={side}&path=price+%26+risk.q&line=2&column=3' in u for u in parsed.links))
        self.assertFalse(any(u.startswith('source.html') for u in Document(render_map_delta(report)).links))

    def test_gap_and_inventory_limit_never_draw_or_claim_missing_edges(self):
        unknown = edge("possible call", "maybe", direction="added", reason="Counterpart withheld.")
        data = map_report(uncertain=[unknown])
        data['scopes'][0]['base'].update(limited=True, sha256=None)
        data['summary']['partial_scopes'] = 1
        html = render_map_delta(data)
        self.assertNotIn('<svg ', html)
        for phrase in ("1 uncertain difference", "Seen at head", "Counterpart withheld.", "Relationship limit reached."):
            self.assertIn(phrase,html)

    def test_bounded_diagram_and_html_evidence_disclosures(self):
        n = PREVIEW + 37
        report = map_report([edge("read", f"f{i}") for i in range(n)])
        html = render_map_delta(report)
        self.assertEqual(len(svg(html).findall('a')), GRAPH_EDGES)
        self.assertIn(f'Showing {PREVIEW} of {n} relationships', html)
        self.assertIn('Relationships 13–24', html)

    def test_untrusted_names_and_capture_cannot_create_markup_or_dangling_fragments(self):
        name = '<script>bad & worse</script>'
        pr = process(name)
        pr['deployed'].append(dict(instance='<img src=x>',captured_at="2026-11-24T15:00:00Z",
                                  build_revision='1'*40,release_sha256='2'*64,match='unverified',
                                  reason='One reload changed <q>.',reload_history_complete=True,
                                  reloads=[dict(path='<bad>.q',sha256='3'*64)]))
        html = render_map_delta(map_report([edge("read",name)],name=name)) + render_release_impact(dict(processes=[pr]))
        self.assertNotIn('<script>',html)
        self.assertNotIn('<img ',html)
        self.assertNotIn('<bad>',html)
        for word in ("Unverified", "Producer-reported instance evidence", "1 reload", "2026-11-24T15:00:00Z"):
            self.assertIn(word,html)
        doc = Document(html)
        self.assertEqual(len(set(doc.ids)), len(doc.ids))
        self.assertTrue(all(link[1:] in doc.ids for link in doc.links if link.startswith('#')))
        self.assertIn(map_anchor('process',name),doc.ids)
        self.assertIn(process_anchor(name),doc.ids)

    def test_no_receipt_and_incomplete_deployment_are_visible(self):
        pr = process()
        pr['head'].update(complete=False,gaps=[dict(reason="Unresolved config source.")])
        pr.update(status="uncertain")
        html = render_release_impact(dict(processes=[pr]))
        for phrase in ("Needs investigation", "Input inventory incomplete", "No deployed-instance receipt",
                       "Unresolved config source."):
            self.assertIn(phrase,html)
        self.assertNotIn('Match to head',html)
        self.assertIn('Neither reviewed revision declares', render_release_impact(dict(processes=[])))
