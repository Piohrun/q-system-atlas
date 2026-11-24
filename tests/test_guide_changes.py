from copy import deepcopy
from pathlib import Path
import json
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.guide_changes import changes
from atlas.workspace import snapshots


class GuideChangesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.repo = Path(temp.name)
        def git(*args):
            return subprocess.check_output(["git", "-C", cls.repo, "-c", "user.name=Atlas",
                                           "-c", "user.email=atlas@example.invalid", "-c", "commit.gpgsign=false", *args],
                                          text=True).strip()
        def save(label):
            git("add", ".")
            git("commit", "-qm", label)
            return git("rev-parse", "HEAD")
        git("init", "-q")
        (cls.repo / "desk.q").write_text(".desk.a:{x*2}\n.desk.b:{x+1}\n.hidden:{x}\n")
        step = dict(symbol=".desk.a", path="desk.q", description="Double the price.")
        other = dict(step, symbol=".desk.b", description="Add the fee.")
        manifest = dict(schema_version=1, capabilities={"A/B":[".desk.*"]},
                        catalog={"A/B":dict(owner="Desk", tests=["price.calc"])},
                        tours={"Review ~ quotes":dict(steps=[step, other, dict(step, description="Check again.")])})
        path = cls.repo / ".qatlas.json"
        path.write_text(json.dumps(manifest))
        base = save("instructions at first revision")
        (cls.repo / "desk.q").write_text("/ One extra line\n.desk.a:{x*3}\n.desk.b:{ x + 1 }\n.desk.c:{x-1}\n.hidden:{x}\n")
        head = save("change calculation and extend the desk")
        manifest["catalog"]["A/B"]["owner"] = "Rollout"
        manifest["tours"]["Review ~ quotes"]["steps"].reverse()
        manifest["tours"]["Review ~ quotes"]["steps"].append(dict(step, path="missing.q"))
        path.write_text(json.dumps(manifest))
        cls.last = save("guide only")
        cls.a, cls.b, cls.c = snapshots(cls.repo, [base, head, cls.last])
        cls.base, cls.head = base, head

    def test_unchanged_guide_identifies_exact_repeated_steps_and_new_member(self):
        rows = changes(self.a, self.b)
        anchor, cap = rows
        self.assertEqual((anchor["kind"], anchor["reason"], anchor["head"]["steps"]),
                         ("walkthrough anchor", "referenced q syntax changed", [1, 3]))
        self.assertEqual((anchor["base"]["line"], anchor["head"]["line"]), (1, 2))
        self.assertEqual(anchor["base_manifest_blob"], anchor["head_manifest_blob"])
        self.assertEqual(anchor["pointer"], "/tours/Review ~0 quotes")
        self.assertEqual([x["symbol"] for x in cap["newly_indexed"]], [".desk.c"])
        self.assertEqual((cap["pointer"], cap["catalog_pointer"]), ("/capabilities/A~1B", "/catalog/A~1B"))
        self.assertEqual(changes(self.a, self.a), [])

    def test_manifest_only_edits_and_new_broken_step_are_visible(self):
        tour, stale, cap = changes(self.b, self.c)
        self.assertNotEqual(tour["base"]["steps"], tour["head"]["steps"])
        self.assertEqual((stale["base"], stale["head"]["status"]), (None, "file missing"))
        self.assertEqual(cap["head"]["catalog"]["owner"], "Rollout")
        self.assertNotEqual(cap["base_manifest_blob"], cap["head_manifest_blob"])
        self.assertEqual(cap["newly_indexed"], [])
        # Distinguish a parse failure and repeated source declarations from a removed symbol.
        for flag, expect in [("withheld", "file withheld"), ("duplicate", "multiple definitions in this file")]:
            snap = deepcopy(self.b)
            if flag == "withheld":
                snap.unavailable.add("desk.q")
            else:
                snap.duplicates.add(("desk.q", ".desk.a"))
            site = next(r for r in changes(self.b, snap) if r["kind"] == "walkthrough anchor")
            self.assertEqual(site["head"]["status"], expect)

    def test_normal_review_entry_points_show_evidence(self):
        root = Path(__file__).resolve().parents[1]
        def review(fmt):
            return subprocess.check_output([str(root / "qatlas"), "review", "--repo", self.repo, "--base", self.base,
                                            "--head", self.head, "--format", fmt], text=True)
        for fmt in ("brief", "text", "html"):
            doc = review(fmt)
            self.assertIn("Capabilities and walkthroughs to review", doc)
            self.assertIn("referenced q syntax changed", doc)
            if fmt == "html":
                self.assertIn("desk.q:2", doc)
                self.assertIn(".desk.c", doc)
        self.assertEqual(json.loads(review("json"))["guide_changes"], changes(self.a, self.b))
