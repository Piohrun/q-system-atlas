"""Check source identity, range alignment, attribution, and bounds for both Git revisions."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from atlas.clone_changes import BLOCK, compare
from atlas.clone_changes_view import render
from atlas.demo import fixture_git
from atlas.workspace import snapshots
from examples.clone_changes.fixture import create


class CloneChangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        repo = Path(temp.name) / "app"
        base, head = create(repo)
        cls.base, cls.head = snapshots(repo, [base, head])

    def group(self, method, word=None, run=None):
        result = compare(self.base, self.head, {"head": run, "base": None})
        return next(
            g for g in result["groups"] if g["method"] == method and (word is None or word == g["change"])
        )

    def test_fees_keep_sibling_scope_and_rebound_definitions(self):
        g = self.group("parameter-normalized function", "membership changed")
        rows = {m["path"]: m for m in g["members"]}
        self.assertEqual((g["owners_base"], g["owners_head"]), (6, 3))
        self.assertEqual(rows["front.q"]["disposition"], "no longer matches")
        self.assertEqual(rows["ops.q"]["disposition"], "no longer matches")
        self.assertEqual(rows["archive.q"]["disposition"], "file removed")
        self.assertEqual(rows["back.q"]["disposition"], "sibling source unchanged")
        self.assertEqual(rows["back.q"]["head"]["processes"], ["back-office"])
        self.assertIn("other source definitions", str(rows["second.q"]["head"]["limitations"]))
        self.assertIn("replace the binding", str(rows["swap.q"]["head"]["limitations"]))
        new = self.group("parameter-normalized function", "newly shared")
        self.assertEqual([m["name"] for m in new["members"]], [".front.fee", ".rebate.fee"])

    def test_unchanged_shifted_copy_and_unique_before_after_block_ranges(self):
        g = self.group(BLOCK)
        front, back = g["members"]
        self.assertEqual(g["change"], "formerly shared")
        self.assertEqual((front["name"], back["name"]), (".front.calc", ".back.calc"))
        old, new = (front[s]["ranges"][0] for s in ("base", "head"))
        self.assertEqual(old["excerpt"].replace("lots:px*2", "lots:px*3"), new["excerpt"])
        self.assertEqual(new["kind"], "between unique source anchors")
        self.assertEqual([back[s]["ranges"][0]["line"] for s in ("base", "head")], [2, 3])
        self.assertNotEqual(back["base"]["blob"], back["head"]["blob"])
        self.assertNotIn(".nested", str(g))
        self.assertIsNone(compare(self.base, self.base, {}))
        self.assertIn('id="clone-change-0"', render({"groups": [g], "limits": [], "omitted_groups": 0}))

    def test_file_attributed_hits_remain_distinct_from_declared_or_ambiguous_hits(self):
        # These unit-test records exercise the adapter; they are not human or native run evidence.
        run = dict(
            revision_binding="resq-commit",
            run_id="unit-test-only",
            tests=[
                dict(
                    id="back-direct",
                    status="pass",
                    functions=[".back.fee"],
                    locations={".back.fee": ["back.q"]},
                ),
                dict(id="name-only", status="pass", functions=[".same.fee"], locations={}),
                dict(
                    id="amb",
                    status="pass",
                    functions=[".same.fee"],
                    locations={".same.fee": ["swap.q", "second.q"]},
                ),
            ],
        )
        g = self.group("parameter-normalized function", "membership changed", run)
        tests = {m["path"]: m["head"].get("tests") for m in g["members"]}
        self.assertEqual(tests["back.q"]["direct"], [dict(id="back-direct", status="pass")])
        self.assertEqual(tests["front.q"]["declared"][0]["id"], "fees-native")
        self.assertEqual(tests["swap.q"]["direct"], [])
        self.assertEqual([h["id"] for h in tests["second.q"]["direct"]], ["amb"])
        self.assertEqual([h["id"] for h in tests["second.q"]["unresolved"]], ["name-only"])
        run["revision_binding"] = "dirty"
        g = self.group("parameter-normalized function", "membership changed", run)
        self.assertEqual([m["head"]["tests"]["direct"] for m in g["members"] if m["path"] == "back.q"], [[]])

    def test_bounds_and_uncertain_counterpart_are_reported(self):
        with patch("atlas.clone_changes.MAX_OWNERS", 3):
            g = self.group("parameter-normalized function", "membership changed")
            self.assertGreater(g["omitted_owners"], 0)
            self.assertLessEqual(len(g["members"]), 3)
        with patch("atlas.clone_changes.MAX_STATEMENTS", 1):
            out = compare(self.base, self.head, {})
            self.assertTrue(out["limits"])
            self.assertFalse(any(g["method"] == BLOCK for g in out["groups"]))
        with patch("atlas.clone_changes.MAX_GROUPS", 1):
            out = compare(self.base, self.head, {})
            self.assertGreater(out["omitted_groups"], 0)
            self.assertEqual(len(out["groups"]), 1)
        head = deepcopy(self.head)
        head.definitions.pop(("front.q", ".front.fee"))
        head.unavailable.add("front.q")
        g = next(
            g
            for g in compare(self.base, head, {})["groups"]
            if g["method"] == "parameter-normalized function" and g["owners_base"] == 6
        )
        row = next(m for m in g["members"] if m["name"] == ".front.fee")
        self.assertTrue(g["coverage_uncertain"])
        self.assertEqual(row["head"]["state"], "unresolved")
        self.assertNotIn("removed", row["disposition"])

    def test_edited_together_and_ambiguous_anchor_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "app"
            g = fixture_git(repo)
            body = "a:(x+10)*2; b:a*3; c:b-1"
            raw = f"f:{{[x]x+50;{body};x+60}}\ng:{{[x]x+1;{body};x+2}}\n"
            (repo / "a.q").write_text(raw)
            g("add", ".")
            g("commit", "-qm", "base")
            (repo / "a.q").write_text(raw.replace("b:a*3", "b:a*4"))
            g("commit", "-qam", "both")
            a, b = snapshots(repo, ["HEAD^", "HEAD"])
            coordinated = [v for v in compare(a, b, {})["groups"] if v["method"] == BLOCK]
            self.assertEqual(len(coordinated), 1)
            self.assertEqual(coordinated[0]["change"], "edited together")
            self.assertNotEqual(coordinated[0]["fingerprint"], coordinated[0]["head_fingerprint"])
            # Two identical surrounding anchors in this definition cannot identify a replacement region.
            (repo / "a.q").write_text(raw.replace("x+50;", "x+50;x+50;").replace("b:a*3", "b:a*4", 1))
            g("commit", "-qam", "repeated anchor")
            first, last = snapshots(repo, ["HEAD^^", "HEAD"])
            lost = next(
                v
                for v in compare(first, last, {})["groups"]
                if v["method"] == BLOCK and v["change"] == "formerly shared"
            )
            f = next(m for m in lost["members"] if m["name"] == "f")
            self.assertEqual(f["head"]["ranges"][0]["kind"], "containing definition only")

    def test_many_identical_templates_retain_changed_site_and_count_hidden_siblings(self):
        base, head = deepcopy(self.base), deepcopy(self.head)
        original = base.definitions["back.q", ".back.fee"]
        for i in range(300):
            key = "back.q", f".fees.template{i:03d}"
            for snap in (base, head):
                snap.definitions[key] = dict(original, name=key[1])
        g = next(
            g
            for g in compare(base, head, {})["groups"]
            if g["method"] == "parameter-normalized function" and g["owners_base"] > 300
        )
        self.assertEqual((g["owners_base"], g["owners_head"]), (306, 303))
        self.assertEqual((len(g["members"]), g["omitted_owners"]), (12, 294))
        self.assertTrue(any(m["disposition"] == "no longer matches" for m in g["members"]))
        self.assertTrue(any(m["disposition"] == "sibling source unchanged" for m in g["members"]))

    def test_repeated_seed_ranges_and_utf8_offsets(self):
        with tempfile.TemporaryDirectory() as t:
            repo = Path(t) / "app"
            git = fixture_git(repo)
            seg = "a:(x+10)*2;b:a*3;c:b-1"
            copies = ";stop:x+1;".join([seg] * 4)
            source = f'f:{{[x]title:"é";{copies};last:c+4}}\ng:{{[x]first:x+2;{seg};last:c+5}}\n'
            (repo / "q.q").write_text(source, encoding="utf-8")
            git("add", ".")
            git("commit", "-qm", "repeated sites")
            (repo / "q.q").write_text(
                source.split("\n")[0].replace("b:a*3", "b:a*4") + "\n" + source.split("\n")[1] + "\n",
                encoding="utf-8",
            )
            git("commit", "-qam", "edit all four copies in first function")
            before, after = snapshots(repo, ["HEAD^", "HEAD"])
            group = next(
                g
                for g in compare(before, after, {})["groups"]
                if g["method"] == BLOCK and g["occurrences_base"] == 5
            )
            f = next(m for m in group["members"] if m["name"] == "f")
            self.assertEqual(f["base"]["omitted_ranges"], 1)
            self.assertEqual(f["base"]["ranges"][0]["column"], len('f:{[x]title:"é";'.encode()) + 1)
            self.assertEqual(f["base"]["ranges"][0]["excerpt"], seg)
            self.assertEqual(f["head"]["ranges"][0]["kind"], "containing definition only")
