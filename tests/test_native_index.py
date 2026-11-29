"""Atlas's named-function index against rows that q's own parser recorded for the fixture."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from atlas.demo import fixture_git
from atlas.workspace import snapshot
from examples.native_index.check import DEFECTS, compare

HERE = Path(__file__).resolve().parents[1] / "examples/native_index"


class NativeIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.repo = Path(cls.tmp.name) / "repo"
        git = fixture_git(cls.repo)
        cls.source = (HERE / "fixture.q").read_bytes()
        (cls.repo / "fixture.q").write_bytes(cls.source)
        git("add", ".")
        git("commit", "-qm", "native index fixture")
        cls.snap = snapshot(cls.repo, "HEAD")
        cls.recorded = json.loads((HERE / "recorded/fixture.json").read_bytes())
        cls.rows = [row for row in cls.recorded["rows"] if "name" in row]
        cls.status = next(row for row in cls.recorded["rows"] if "statements" in row)

    def test_recorded_rows_belong_to_the_committed_fixture(self):
        self.assertEqual(self.recorded["fixture_sha256"], hashlib.sha256(self.source).hexdigest())
        self.assertEqual(self.status["unparsed"], 0)
        self.assertEqual(len(self.rows), 25)

    def test_index_binds_the_names_and_reaches_the_functions_q_does(self):
        totals, samples = compare(self.snap, {"fixture.q": self.rows}, {"fixture.q": self.status})
        for kind in DEFECTS:
            self.assertNotIn(kind, totals, samples.get(kind))
        self.assertEqual(totals["functions compared"], 25)
        self.assertEqual(totals["references to indexed functions"], 19)
        # q compiles the query template to data. The index still reports the function it applies.
        self.assertEqual(samples["application q holds as query data"], ["fixture.q:12 .ni.inquery -> .ni.leaf"])
        self.assertEqual(len(samples["definition inside a longer statement"]), 3)

    def test_namespace_of_binding_and_of_lookup_follow_q(self):
        native = {row["name"]: set(row["globals"]) for row in self.rows}
        indexed = {name: {fact["target"] for fact in d["facts"] if "candidate" in fact["kind"]}
                   for (_, name), d in self.snap.definitions.items()}
        # Separate statements resolve in the new namespace. One statement keeps the namespace it was parsed in.
        expected = {".nia.beta": {".nia.alpha"}, ".nib.delta": {"gamma"}, ".nid.zeta": {"epsilon"},
                    ".nic.user": {".nic.reset", ".nic.init"}, "continued": {"outer"}}
        for name, targets in expected.items():
            self.assertEqual(native[name], targets, name)
            self.assertEqual(indexed[name], targets, name)

    def test_a_missing_definition_or_reference_is_reported(self):
        rows = [dict(row) for row in self.rows]
        rows.append(dict(line=40, name=".ni.absent", params=["x"], globals=[]))
        next(row for row in rows if row["name"] == ".ni.leaf")["globals"] = [".ni.pair"]
        totals, samples = compare(self.snap, {"fixture.q": rows}, {"fixture.q": self.status})
        self.assertEqual(samples[DEFECTS[0]], ["fixture.q:40 .ni.absent"])
        self.assertEqual(samples[DEFECTS[2]], ["fixture.q:3 .ni.leaf -> .ni.pair"])
        fewer = [row for row in self.rows if row["name"] != ".ni.pair"]
        totals, samples = compare(self.snap, {"fixture.q": fewer}, {"fixture.q": self.status})
        self.assertEqual([item.split(" ")[1] for item in samples[DEFECTS[1]]], [".ni.pair"])
        totals, _ = compare(self.snap, {"fixture.q": self.rows}, {"fixture.q": dict(self.status, unparsed=1)})
        self.assertEqual(totals, {"files q did not parse in full": 1})


if __name__ == "__main__":
    unittest.main()
