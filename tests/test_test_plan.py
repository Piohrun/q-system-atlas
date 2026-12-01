import copy
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import EXAMPLES, create_demo
from atlas.evidence import load_evidence, load_junit
from atlas.explore import build_explorer
from atlas.render import render_html
from atlas.review import compare
from atlas import test_plan_view as view
from atlas.workspace import snapshots


def plan(base, head, before, after):
    evidence = dict(base=before, head=after)
    review = compare(base, head, evidence, ({}, {}))
    return review["test_plan"]


def execution(name, source, *, test_id=None, status="pass"):
    return dict(id=test_id or name, label=name, status=status, functions=[name],
                locations={name: [source]} if source else {})


def run(*tests, bound=True):
    return dict(binding="Commit recorded by resQ matches" if bound else "User-assigned",
                revision_binding="resq-commit" if bound else "user-assigned",
                tests=list(tests), limitations=[], diagnostics=[])


def by_name(result, name, path=None):
    return next(row for row in result["bindings"] if row["name"] == name and (not path or row["path"] == path))


class Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.ids = [], set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if a.get("href", "").startswith("#plan-"):
            self.links.append(a["href"][1:])


class TestPlanning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        folder = Path(cls.temp.name)
        demo = folder / "demo"
        create_demo(demo, system=True)
        cls.demo_base, cls.demo_head = snapshots(demo, ["HEAD~", "HEAD"])
        cls.measured = []
        for side, snap in (("base", cls.demo_base), ("head", cls.demo_head)):
            directory = EXAMPLES / "system" / "evidence" / side
            cls.measured.append(load_evidence(directory / "test-results.json", directory / "coverage.json", snap.revision))
        repo = folder / "edge"
        repo.mkdir()
        def git(*args):
            subprocess.run(["git", "-C", repo, "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                            "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                           capture_output=True, check=True)
        git("init", "-q", "--template=")
        manifest = dict(schema_version=1, processes={"rdb": ["rdb/*", "shared/*"], "hdb": ["hdb/*", "shared/*"]},
                        capabilities={"Policy": [".book.mark", ".book.override"]},
                        catalog={"Policy": {"tests": ["family"]}})
        (repo / ".qatlas.json").write_text(json.dumps(manifest))
        for p in ("rdb", "hdb", "shared"):
            (repo/p).mkdir()
        (repo / "rdb/call.q").write_text(".book.read:{select px from .book.trade}\n.book.deep:{.book.direct[]}\n")
        (repo / "shared/call.q").write_text(".book.direct:{.book.mark[]}\n")
        (repo / "hdb/call.q").write_text(".hdb.unrelated:{.book.direct[];.book.mark[]}\n.hdb.read:{select px from .book.trade}\n")
        (repo / "orphan.q").write_text(".other:{.book.mark[]}\n")
        for number in (1, 2):
            (repo / "rdb/edit.q").write_text(f".book.mark:{{[] update px:px*{number} from `.book.trade}}\n"
                                             f".book.override:{{x+{number}}}\n.book.override:42\n"
                                             f".book.same:{{x+{number}}}\n")
            (repo / "hdb/other.q").write_text(f".book.same:{{x+{number}}}\n")
            git("add", ".")
            git("commit", "-qm", str(number))
        cls.base, cls.head = snapshots(repo, ["HEAD~", "HEAD"])
        cls.hits = [execution(name, path) for name, path in [
            (".book.read", "rdb/call.q"), (".book.deep", "rdb/call.q"), (".book.direct", "shared/call.q"),
            (".hdb.unrelated", "hdb/call.q"), (".hdb.read", "hdb/call.q"), (".other", "orphan.q")]]

    def test_real_resq_capture_selects_function_and_links_test_source(self):
        p = plan(self.demo_base, self.demo_head, *self.measured)
        r = by_name(p, ".desk.reprice")
        for side in ("base", "head"):
            actual, = r[side]["direct"]
            self.assertEqual(actual, r[side]["declarations"][0]["id"])
            current = p["runs"][side]
            self.assertEqual(current["run_id"], "system-demo-" + side)
            self.assertEqual(current["revision_binding"], "resq-commit")
            self.assertEqual(current["tests"][0]["status"], "pass")
            self.assertIn("n musteq 2", current["files"]["tests/test_pricing.q"]["source"])
        html = view.test_plan_html(p)
        untested = r["head"]["consumers_without_attribution"]
        self.assertIn(".risk.latest", {s["name"] for s in untested})
        self.assertTrue(all(s["write_line"] > 0 for s in untested))
        self.assertIn("no attributable test for this consumer", html)
        anchors = Anchors()
        anchors.feed(html)
        self.assertGreater(len(anchors.links), 3)
        self.assertTrue(set(anchors.links) <= anchors.ids)
        self.assertIn('href="#change-', html)
        self.assertIn("n musteq 2", html)
        self.assertIn("function hit", " ".join(view.test_plan_brief(p)))

    def test_caller_and_consumer_evidence_keeps_process_and_edge_location(self):
        p = plan(self.base, self.head, None, run(*self.hits))
        row = by_name(p, ".book.mark")
        self.assertFalse(row["head"]["direct"])
        self.assertEqual(row["base"]["state"], "no-run")
        sites = row["head"]["related"]
        self.assertEqual({(s["kind"],s["name"]) for s in sites},
                         {("caller", ".book.direct"), ("indirect-caller", ".book.deep"), ("consumer", ".book.read")})
        self.assertTrue(all(s["scope"] == "rdb" and s["line"] > 0 for s in sites))
        consumer, = [s for s in sites if s["kind"] == "consumer"]
        self.assertEqual((consumer["dataset"], consumer["field"], consumer["role"]), (".book.trade", "px", "value"))
        self.assertFalse(any(t["id"] == ".hdb.read" for t in p["runs"]["head"]["tests"]))

    def test_reassignments_exact_paths_name_only_and_unbound_source(self):
        rows = [execution(".book.override", "rdb/edit.q"), execution(".book.same", "rdb/edit.q", test_id="by-file"),
                execution(".book.same", None, test_id="by-name")]
        p = plan(self.base, self.head, run(*rows, bound=False), run(*rows))
        mixed = by_name(p, ".book.override")
        self.assertFalse(mixed["head"]["direct"])
        self.assertEqual(mixed["head"]["state"], "ambiguous")
        self.assertIn("select this body", mixed["head"]["unresolved_hits"][0]["reason"])
        rdb = by_name(p, ".book.same", "rdb/edit.q")
        self.assertEqual(rdb["head"]["direct"], ["by-file"])
        self.assertEqual(rdb["head"]["unresolved_hits"][0]["id"], "by-name")
        self.assertFalse(by_name(p, ".book.same", "hdb/other.q")["head"]["direct"])
        self.assertFalse(rdb["base"]["direct"])
        self.assertTrue(any("committed source" in r["reason"] for r in rdb["base"]["unresolved_hits"]))
        changed = copy.deepcopy(self.measured[1])
        changed["revision_binding"] = "dirty"
        dirty = plan(self.demo_base, self.demo_head, self.measured[0], changed)
        self.assertFalse(by_name(dirty, ".desk.reprice")["head"]["direct"])

    def test_parameter_cases_failed_outcomes_and_undeclared_coverage(self):
        t = execution(".book.mark", "rdb/edit.q", test_id="case-01", status="fail")
        t["test_id"] = "family"
        other = dict(id="case-02", test_id="family", label="other case", status="skip", functions=[], locations={})
        p = plan(self.base, self.head, None, run(t, other))
        row = by_name(p, ".book.mark")
        self.assertEqual(row["head"]["declarations"][0]["executions"], ["case-01","case-02"])
        self.assertEqual(row["head"]["direct"], ["case-01"])
        self.assertIn("fail", " ".join(view.test_plan_brief(p)))
        self.assertIn("family declared for Policy", "\n".join(view.test_plan_text(p)))
        self.assertEqual(row["base"]["declarations"][0]["executions"], [])

    def test_dirty_user_assigned_and_pathless_hits_consistent_in_all_views(self):
        for mode in ("dirty", "user-assigned", "pathless", "archived-dirty"):
            with self.subTest(mode=mode):
                measured = copy.deepcopy(self.measured[1])
                if mode == "pathless":
                    measured["tests"][0]["locations"].clear()
                elif mode == "archived-dirty":
                    del measured["revision_binding"]
                    measured["binding"] = "Recorded commit matches; working tree was dirty"
                else:
                    measured["revision_binding"] = mode
                p = build_explorer(self.demo_head, measured)
                repro = next(d for d in p["functions"] if d["name"] == ".desk.reprice")
                self.assertFalse(repro["tests"])
                catalog = next(c for c in p["catalog"] if c["name"] == "Intraday repricing")
                self.assertTrue(catalog["declared_tests"])
                self.assertFalse(catalog["observed_tests"])
                review = compare(self.demo_base, self.demo_head, dict(base=None, head=measured), ({}, {}))
                self.assertNotIn("Tests with attributed function hits", render_html(review))
                self.assertFalse(by_name(review["test_plan"], ".desk.reprice")["head"]["direct"])

    def test_junit_only_and_missing_run_leave_execution_open(self):
        with TemporaryDirectory() as tmp:
            xml = Path(tmp)/"out.xml"
            xml.write_text('<testsuite name="Risk"><testcase name=".book.mark"/></testsuite>')
            junit = load_junit(xml, self.head.revision)
        p = plan(self.base, self.head, None, junit)
        row = by_name(p, ".book.mark")
        self.assertEqual(row["head"]["direct"], [])
        self.assertEqual(row["head"]["related"], [])
        self.assertEqual(row["head"]["state"], "no-attributed-hit")
        self.assertIn("JUnit supplies case outcomes", view.test_plan_html(p))
        self.assertIsNone(p["runs"]["base"]["binding"])

    def test_structured_details_and_verified_backtrace_citations_in_test_plan(self):
        from atlas.source_browser import bundle_citations, source_model
        failed = execution(".book.mark", "rdb/edit.q", test_id="case-fail", status="fail")
        failed["failure_details"] = [{
            "assertion": "musteq", "ordinal": 1, "summary": "expected 1, got 2",
            "expected": "1", "actual": "2", "diff": "- 1\n+ 2",
        }]
        errored = execution(".book.mark", "rdb/edit.q", test_id="case-err", status="error")
        errored["error_detail"] = {
            "signal": "type", "phase": "test", "file": "rdb/edit.q",
            "omitted_runner_frames": 1, "omitted_middle_frames": 0,
            "frames": [{"index": 0, "file": "rdb/edit.q", "line": 1, "function": ".book.mark", "code": "1+`a"}],
        }
        skipped = dict(id="case-skip", test_id="family", label="skip case", status="skip",
                       functions=[], locations={}, skip_reason="requires market replay")
        verified_plan = plan(self.base, self.head, None, run(failed, errored, skipped, bound=True))
        unverified_plan = plan(self.base, self.head, None, run(failed, errored, skipped, bound=False))
        model = source_model(self.base, self.head)
        with bundle_citations(model):
            verified_html = view.test_plan_html(verified_plan)
            unverified_html = view.test_plan_html(unverified_plan)
        verified_bt = verified_html.split('<ul class="backtrace">', 1)[1].split("</ul>", 1)[0]
        unverified_bt = unverified_html.split('<ul class="backtrace">', 1)[1].split("</ul>", 1)[0]
        self.assertIn('href="source.html#side=head&amp;path=rdb%2Fedit.q&amp;line=1"', verified_bt)
        self.assertNotIn('href="source.html#side=head&amp;path=rdb%2Fedit.q&amp;line=1"', unverified_bt)
        self.assertIn('<span class="loc">rdb/edit.q:1</span>', unverified_bt)
        for expected in ("expected 1, got 2", "Assertion diff", "Error signal", "Backtrace · 1 frame", "requires market replay"):
            self.assertIn(expected, verified_html)
        brief_text = " ".join(view.test_plan_brief(verified_plan))
        self.assertIn("error type at rdb/edit.q:1 in .book.mark", brief_text)
        self.assertIn("skip: requires market replay", brief_text)
        fail_only = plan(self.base, self.head, None, run(failed, bound=True))
        self.assertIn("musteq #1: expected 1, got 2", " ".join(view.test_plan_brief(fail_only)))
        plan_text = "\n".join(view.test_plan_text(verified_plan))
        self.assertIn("Failure #1 (musteq): expected 1, got 2", plan_text)
        self.assertIn("Error signal type during test · rdb/edit.q", plan_text)
        self.assertIn("Skip reason · requires market replay", plan_text)
