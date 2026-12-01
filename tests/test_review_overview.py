"""Ground the standalone, script-free PR overview in the ordinary demo's real review model."""
from copy import deepcopy
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from atlas.render import render_html
from atlas.review_overview import MAX_FUNCTIONS

ROOT = Path(__file__).resolve().parents[1]


class Markup(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids = set()
        self.tags = set()
        self.hrefs = []
        self.controls = []
        self.words = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.add(tag)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if "href" in attrs:
            self.hrefs.append(attrs["href"])
        if tag == "input":
            self.controls.append(attrs)

    def handle_data(self, data):
        self.words.append(data)

    @property
    def text(self):
        return "".join(self.words)


def panel(html):
    return html.split('<section class="review-overview"', 1)[1].split('</fieldset></section></section>', 1)[0]


class ReviewOverview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as temp:
            dest = Path(temp) / "demo"
            subprocess.run([ROOT/"qatlas", "system-demo", "--out", dest], check=True, capture_output=True)
            cls.model = json.loads((dest/"data/review.json").read_bytes())
            cls.bundled = (dest/"review.html").read_text()

    def test_native_summary_and_three_scoped_reader_functions(self):
        html = self.bundled
        self.assertLess(html.index('id="review-takeaway"'), html.index('id="changes"'))
        card = Markup(panel(html))
        for text in ("trade.px", "[10, 20]", "[20, 40]", "3 possible reader functions",
                     "if the names resolve to the same dataset", "In the two runs named",
                     "Returned rows stayed at 2", "1 recorded assertion", "n musteq 2",
                     ".desk.close", ".risk.exposure", ".risk.latest", ".desk.mark"):
            self.assertIn(text, card.text)
        self.assertNotIn("reader functions affected", card.text)
        self.assertEqual([item['value'] for item in card.controls], ['both', 'base', 'head'])
        self.assertIn("checked",card.controls[0])
        self.assertTrue({'ol','summary','fieldset','legend','label'} <= card.tags)
        self.assertFalse({'script','img','iframe'} & card.tags)

    def test_connected_svg_shares_writer_and_classifies_reader_edges_as_possible(self):
        html = self.bundled
        start = html.index('<svg id="neighborhood-')
        svg = ET.fromstring(html[start:html.index('</svg>',start)+6])
        nodes = {n.attrib['data-node']:n for n in svg.findall('a')}
        focal, = [ident for ident, n in nodes.items() if n.attrib['class'] == 'network-node focal']
        self.assertIn('.desk.reprice',nodes[focal].attrib['aria-label'])
        scoped_field, = [ident for ident, n in nodes.items() if n.attrib['aria-label'].startswith('trade.px, ')]
        self.assertIn('Possible write · process Intraday RDB', nodes[scoped_field].attrib['aria-label'])
        self.assertIn('Possible column input', nodes[scoped_field].attrib['aria-label'])
        self.assertEqual(sum(n.attrib['aria-label'].startswith('trade, ') for n in nodes.values()), 1)
        test = next(n for n in nodes.values() if n.attrib['aria-label'].startswith('Repricing / preserve'))
        self.assertEqual(" ".join(t.text for t in test.findall("text") if t.attrib["class"] == "route-node-label"),
                         "Repricing / preserve the row count")
        edges = [e for e in svg.findall('path') if 'data-from' in e.attrib]
        for e in edges:
            self.assertIn(e.attrib['data-from'], nodes)
            self.assertIn(e.attrib['data-to'], nodes)
        relationships = [e for e in edges if e.attrib['data-from']==focal and e.attrib['data-to']==scoped_field]
        self.assertEqual(len(relationships), 2)
        self.assertEqual(len({e.attrib["d"] for e in relationships}), 2)
        self.assertTrue(all((e.attrib['class'], e.attrib['data-side']) == ('network-edge added','head') for e in relationships))
        branches = [e for e in edges if e.attrib['data-from']==scoped_field]
        self.assertEqual(len({e.attrib['data-to'] for e in branches}),3)
        self.assertTrue(all(e.attrib['class']=='network-edge present' and e.attrib['data-side']=='head' for e in branches))
        self.assertTrue(all('if both names resolve to the same dataset' in e.findtext('title') for e in branches))
        blocked, = [e for e in edges if e.attrib['class']=='network-edge removed']
        self.assertEqual(blocked.attrib['data-side'],'base')
        self.assertTrue(any(e.attrib['data-side']=='both' and 'recorded function entry' in e.findtext('title') for e in edges))
        self.assertEqual(svg.attrib['role'],'group')
        self.assertTrue(all(n.attrib['href'].startswith('#neighborhood-0-site-') for n in nodes.values()))

    def test_standalone_graph_points_to_existing_in_page_evidence(self):
        html = render_html(self.model)
        card, document = Markup(panel(html)), Markup(html)
        self.assertTrue(all(x.startswith('#') and x[1:] in document.ids for x in card.hrefs))
        self.assertTrue(any(x.startswith('#plan-head-test-') for x in card.hrefs))
        self.assertTrue(any(x.startswith('#site-') for x in card.hrefs))
        self.assertIn('#change-0-head-L2', card.hrefs)
        self.assertEqual(html, render_html(self.model))

    def test_mismatched_inputs_and_dirty_or_unattributed_test_withhold_claims(self):
        m = deepcopy(self.model)
        m['observations'][0]['pairing'] = 'input identity mismatch'
        m['evidence']['head']['revision_binding'] = 'dirty'
        card = Markup(panel(render_html(m))).text
        self.assertNotIn('[20, 40]', card)
        self.assertNotIn('1 recorded assertion', card)
        self.assertNotIn('n musteq 2', card)
        self.assertIn('no revision-attributed test hit',card)
        m = deepcopy(self.model)
        m['test_plan']['bindings'][0]['head']['direct'] = []
        m['test_plan']['bindings'][0]['head']['state'] = 'no-attributed-hit'
        self.assertNotIn('n musteq 2', Markup(panel(render_html(m))).text)

    def test_bound_reports_hidden_neighborhoods_and_keeps_sides_explicit(self):
        m = deepcopy(self.model)
        count = MAX_FUNCTIONS + 2
        for i in range(1,count):
            c = deepcopy(m['changes'][0])
            c['name'] = f'.example.f{i}'
            m['changes'].append(c)
        card = panel(render_html(m))
        self.assertIn(f'Showing {MAX_FUNCTIONS} of {count} changed functions', card)
        self.assertEqual(card.count('class="route-graph"'), MAX_FUNCTIONS)
        self.assertIn('− Removed site',card)
        self.assertIn('+ Added site',card)
        self.assertIn('data-side="head"',card)
        self.assertIn('data-side="base"',card)
        m = deepcopy(self.model)
        g = m['impact']['groups'][0]
        g['consumers'].extend([deepcopy(g['consumers'][0]) for _ in range(7)])
        card = Markup(panel(render_html(m))).text
        self.assertIn('3 possible reader functions', card)
        self.assertIn('7 more reader sites', card)

    def test_missing_and_unpaired_evidence_and_top_level_only_report(self):
        m = deepcopy(self.model)
        m.update(observations=[], measurement_changes=[], scenario_support={},
                 evidence={'base':None,'head':None}, test_plan=None)
        c = m['changes'][0]
        c['name'] = '<unsafe&source>'
        card = panel(render_html(m))
        self.assertIn('&lt;unsafe&amp;source&gt;',card)
        self.assertNotIn('<unsafe',card)
        self.assertIn('No head test run was attached',card)
        self.assertNotIn('n musteq 2',card)
        m.update(changes=[], impact={'groups':[]}, query_changes=[], guide_changes=[])
        empty = Markup(render_html(m).split('class="review-overview"',1)[1].split('</section>',1)[0]).text
        self.assertIn('Git records a q file change in src/pricing.q',empty)
        self.assertNotIn('No changes to the system',empty)

    def test_takeaway_surfaces_head_failure_detail_safely(self):
        from atlas.brief import render_brief
        m = deepcopy(self.model)
        head_test = m['test_plan']['runs']['head']['tests'][0]
        head_test['status'] = 'fail'
        head_test['failure_details'] = [{
            'assertion': 'musteq', 'ordinal': 1, 'summary': 'expected <2>, got <4>',
        }]
        m['evidence']['head']['tests'][0]['status'] = 'fail'
        m['evidence']['head']['tests'][0]['failure_details'] = deepcopy(head_test['failure_details'])
        m['verdict_changes'] = [{'id': head_test['id'], 'label': head_test['label'], 'base': 'pass', 'head': 'fail'}]
        card = panel(render_html(m))
        self.assertIn('Reported detail: musteq #1: expected &lt;2&gt;, got &lt;4&gt;.', card)
        self.assertNotIn('<2>', card)
        brief = render_brief(m)
        self.assertIn('pass → fail · musteq #1: expected <2>, got <4>', brief)
