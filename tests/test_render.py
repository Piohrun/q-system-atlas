"""Regressions for offline evidence attribution, anchors and source escaping."""

from copy import deepcopy
from html.parser import HTMLParser
from unittest import TestCase

from atlas.render import render_html, render_text


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.hrefs = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if "href" in attrs:
            self.hrefs.append(attrs["href"])


def sample():
    path = "src/a&b.q"
    symbol = ".desk.price"
    fact = dict(kind="write-column-by-name", target="trade.price", line=9, column=12)
    old = dict(name=symbol, path=path, line=8, end_line=10,
               source='f:{[]\n  update price:2*price from trade;\n  "<quoted>"}', facts=[])
    new = dict(old, source=old["source"].replace("from trade", "from `trade"), facts=[fact])
    change = dict(name=symbol, path=path, status="modified", base=old, head=new, added=[fact], removed=[],
                  callers=[dict(side="head", name=".gw.request", path="gateway.q", line=7)],
                  capabilities=["Intraday prices"], processes=["pricing"])
    test = dict(id="case-1", label="price <range>", status="pass", functions=[symbol],
                locations={symbol: [path]})
    run = dict(binding="sha-matched", tests=[test], diagnostics=["Suite modified globals"],
               limitations=["Some hits unattributed"])
    observation = dict(name=symbol, path=path, scenario="Two synthetic trades",
                       base={"px": [10, 20], "empty": None}, head={"px": [20, 40]})
    return dict(base="a" * 40, head="b" * 40, files=dict(base=2, head=2), changes=[change],
                changed_files=[dict(status="modified", path=path)],
                diagnostics=[dict(side="head", path=path, line=10, message="Unresolved local <binding>")],
                observations=[observation], evidence=dict(base=None, head=run),
                source_sites=[dict(side="head",path="gateway.q",line=7,source="request:{.desk.price[]}")],
                tables=[dict(name="trade", sites=[dict(fact, name=symbol, path=path, side="head")])])


class RenderTests(TestCase):
    def test_html_links_escape_values_and_reach_existing_source(self):
        html = render_html(sample())
        self.assertIn('price &lt;range&gt;', html)
        self.assertIn('&lt;quoted&gt;', html)
        self.assertIn('Unresolved local &lt;binding&gt;', html)
        self.assertIn('src/a&amp;b.q:9:12', html)
        self.assertIn('Observed in scenario', html)
        self.assertIn('[20, 40]', html)
        self.assertIn('Unobserved', html)
        self.assertIn('<code>null</code>', html)
        parser = Links()
        parser.feed(html)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertTrue(all(h.startswith("#") and h[1:] in parser.ids for h in parser.hrefs))
        self.assertIn('#change-0-head-L9', parser.hrefs)
        self.assertIn('#table-0', parser.hrefs)
        self.assertIn('#site-0', parser.hrefs)
        self.assertIn("request:{.desk.price[]}", html)
        self.assertFalse(set(parser.tags) & {'script', 'link', 'iframe', 'img', 'quoted', 'range'})

    def test_terminal_readout_includes_revision_specific_evidence(self):
        review = sample()
        review["diagnostics"][0]["message"] += '\033[31m'
        output = render_text(review)
        for value in ("Added  Possible write to named column trade.price", "src/a&b.q:9:12",
                      ".gw.request", "Two synthetic trades", "[10, 20] → [20, 40]", "Suite modified globals",
                      "Some hits unattributed", "update price:2*price", "Possible caller"):
            self.assertIn(value, output)
        self.assertNotIn('\033', output)

    def test_second_write_site_does_not_imply_newly_writable_target(self):
        review = sample()
        review["changes"][0]["base"]["facts"] = review["changes"][0]["added"].copy()
        html = render_html(review)
        self.assertNotIn('<p class="headline">', html)
        self.assertIn('Possible write to named column', html)

    def test_head_unknowns_are_folded_and_terminal_preview_is_bounded(self):
        review = sample()
        review["unresolved_sites"] = [
            dict(side="head", path="gateway.q", line=7, column=i + 1, name=".gw.route",
                 kind="unresolved-get", target=f"route{i}") for i in range(7)
        ]
        html = render_html(review)
        self.assertIn('<details class="context"><summary>Unresolved at the head revision · 7 sites', html)
        self.assertIn('route6', html)
        self.assertIn('href="#site-0">gateway.q:7:7', html)
        text = render_text(review)
        self.assertIn("Computed lookup route4", text)
        self.assertNotIn("route5", text)
        self.assertIn("JSON report includes every unresolved site", text)

    def test_ambiguous_source_names_require_matching_path(self):
        review = sample()
        review["changes"][0]["head"]["ambiguous"] = True
        hit = review["evidence"]["head"]["tests"][0]
        self.assertIn('Tests with attributed function hits', render_html(review))
        hit["locations"] = {".desk.price": ["archive/desk.q"]}
        self.assertNotIn('Tests with attributed function hits', render_html(review))
        hit.pop("locations")
        self.assertNotIn('Tests with attributed function hits', render_html(review))
        review["changes"][0]["head"]["ambiguous"] = False
        self.assertIn('Tests with attributed function hits', render_html(review))

    def test_empty_and_partial_reviews_distinguish_sources_from_runs(self):
        review = sample()
        review.update(changes=[], changed_files=[dict(path="entry.q", status="modified")],
                      diagnostics=[dict(side="head", line=1, path="entry.q", message="Top-level source edit")],
                      evidence=dict(base=None, head=None))
        table = review["tables"][0]
        table["sites"][0]["side"] = "base"
        for output in (render_html(deepcopy(review)), render_text(deepcopy(review))):
            for val in ("entry.q", "Top-level source edit", "No changes to supported named functions",
                        "Two synthetic trades", "trade.price", "No test run"):
                self.assertIn(val, output)

    def test_structured_failure_error_and_skip_details_render_safely(self):
        review = sample()
        head_run = review["evidence"]["head"]
        head_run["revision_binding"] = "resq-commit"
        head_run["tests"][0].update(
            status="fail",
            failure_details=[{
                "assertion": "musteq",
                "ordinal": 2,
                "summary": "expected <10>, got <20>\033[31m",
                "expected": "10",
                "actual": "20",
                "expected_type": "-7h",
                "actual_type": "-7h",
                "diff": "- 10\n+ 20",
            }],
        )
        head_run["tests"].append({
            "id": "case-err",
            "label": "price error",
            "status": "error",
            "functions": [],
            "locations": {},
            "error_detail": {
                "signal": "<type>",
                "phase": "test",
                "file": "tests/test_price.q",
                "omitted_runner_frames": 3,
                "omitted_middle_frames": 0,
                "frames": [{"index": 0, "file": "src/a&b.q", "line": 9, "function": ".desk.price", "code": "1+`a"}],
            },
        })
        head_run["tests"].append({
            "id": "case-skip",
            "label": "price skip",
            "status": "skip",
            "functions": [],
            "locations": {},
            "skip_reason": "needs <licensed> feed",
        })
        html = render_html(review)
        for expected in ("musteq", "#2", "expected &lt;10&gt;, got &lt;20&gt;", "Assertion diff", "- 10\n+ 20",
                         "Error signal", "&lt;type&gt;", "Backtrace · 1 frame", "src/a&amp;b.q:9", ".desk.price",
                         "Omitted frames: 3 runner", "Skip reason", "needs &lt;licensed&gt; feed"):
            self.assertIn(expected, html)
        parser = Links()
        parser.feed(html)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertTrue(all(h.startswith("#") and h[1:] in parser.ids for h in parser.hrefs))
        self.assertFalse(set(parser.tags) & {'script', 'link', 'iframe', 'img', '10', '20', 'type', 'licensed'})

        text = render_text(review)
        for expected in ("Failure #2 (musteq): expected <10>, got <20>", "Expected (-7h): 10", "Actual (-7h): 20",
                         "Error signal <type> during test · tests/test_price.q", "[0] src/a&b.q:9 · .desk.price · 1+`a",
                         "Omitted frames: 3 runner", "Skip reason · needs <licensed> feed"):
            self.assertIn(expected, text)
        self.assertNotIn("\033", text)
