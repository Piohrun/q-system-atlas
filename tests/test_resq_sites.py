import unittest

from atlas import resq_sites
from atlas.render import _source_panels
from atlas.text_edits import function_edits


def definition(threshold):
    return {"name": ".book.tier", "path": "src/tier.q", "line": 7, "column": 1,
            "source": ".book.tier:{[x]\n$[x" + threshold + "5;2;1]}", "end_line": 8}


def raw_site(kind, **extra):
    fields = dict(function=".book.tier", siteId=kind + "_1", eligible=True,
                  instrumented=True, line=8, column=0)
    if kind == "statement":
        fields["hits"] = 1
    else:
        fields.update(column=2, edges=[dict(index=0, label="true", hits=1),
                                       dict(index=1, label="false", hits=0)])
    return dict(fields, **extra)


class ChangedLineCoverage(unittest.TestCase):
    def setUp(self):
        self.path = "src/tier.q"
        self.file = dict(path=self.path, statementSites=[raw_site("statement")], branches=[raw_site("branch")])
        a, b = definition(">"), definition(">=")
        self.change = dict(name=b["name"], path=self.path, base=a, head=b, source_edits=function_edits(a, b))

    def attach(self, binding="resq-commit"):
        tests = {(self.path, "branch", "branch_1", 0): {"case-1": 1}}
        sites = resq_sites.collect([self.file], tests, set())
        resq_sites.attach([self.change], {"head": {"revision_binding": binding, "coverage_sites": sites}})

    def test_distinguishes_outcomes_and_preserves_byte_coordinates(self):
        self.attach()
        statement, branch = self.change["changed_line_coverage"]["head"]
        self.assertEqual((statement["column"], branch["column"]), (1, 3))
        self.assertEqual([(r["hits"], r["test_ids"]) for r in branch["outcomes"]], [(1, ["case-1"]), (0, [])])
        html = _source_panels(self.change, 0)
        self.assertIn("branch false · 0 hits", html)
        self.assertIn("resQ col 1 · statement · 1 hit", html)

    def test_uninstrumented_statement_stays_unmeasured(self):
        self.file["statementSites"][0].update(instrumented=False, hits=0, fallbackReason="rewrite_rejected")
        self.attach()
        self.assertIn("statement · unmeasured", _source_panels(self.change, 0))

    def test_dirty_or_unbound_and_reassigned_bodies(self):
        for binding in ("dirty", "user-assigned"):
            self.attach(binding)
            self.assertNotIn("changed_line_coverage", self.change)
        self.change["head"]["reassigned_in_file"] = True
        self.attach()
        self.assertNotIn("changed_line_coverage", self.change)

    def test_outside_changed_source_and_large_coarse_regions(self):
        self.file["statementSites"][0].update(line=7)
        self.file["branches"][0].update(column=120)
        self.attach()
        self.assertNotIn("changed_line_coverage", self.change)
        self.file["branches"][0].update(column=2)
        self.change["source_edits"]["coarse"] = True
        self.attach()
        self.assertNotIn("changed_line_coverage", self.change)

    def test_top_level_statement_hits_identify_the_entered_function(self):
        """A reloaded source loses resQ's function probes; its statement probes still name the test."""
        def entered(**fields):
            self.file["statementSites"] = [raw_site("statement", **fields)]
            found = {}
            hits = {(self.path, "statement", "statement_1", -1): {"case-1": 1}}
            resq_sites.collect([self.file], hits, set(), found)
            return found

        self.assertEqual(entered(lambdaDepth=0, anonymous=False), {(self.path, ".book.tier"): {"case-1"}})
        # A nested lambda can run after its defining call returned, and an older report has no depth.
        for fields in (dict(lambdaDepth=1, anonymous=False), dict(lambdaDepth=0, anonymous=True), dict(),
                       dict(lambdaDepth=0, anonymous=False, function="")):
            self.assertEqual(entered(**fields), {}, fields)
        found = {}
        resq_sites.collect([self.file], {(self.path, "branch", "branch_1", 0): {"case-1": 1}}, set(), found)
        self.assertEqual(found, {})

    def test_swapped_outcome_and_contradictory_hits(self):
        self.file["branches"][0]["edges"][1]["index"] = 0
        with self.assertRaises(ValueError):
            self.attach()
        self.file["branches"] = [raw_site("branch")]
        self.file["branches"][0]["edges"][0]["hits"] = 0
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            self.attach()

    def test_sparse_inventory_and_overcounted_context(self):
        limitations = set()
        resq_sites.collect([self.file], {(self.path, "statement", "unknown", -1): {"case-1": 1}}, limitations)
        self.assertTrue(any("no matching site" in message for message in limitations))
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            resq_sites.collect([self.file], {(self.path, "branch", "branch_1", 0): {"case-1": 3}}, set())
