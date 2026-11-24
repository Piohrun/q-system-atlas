import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.comparison import scenario_diff
from atlas.repository import AtlasError
from atlas.review import compare, observations
from atlas.scenarios import CapturedReadings, pair_scenarios, scenario_support
from atlas.workspace import snapshots
from examples.differential.check import HERE, create_fixture


class DifferentialTests(unittest.TestCase):
    def test_equal_changed_type_only_and_rejected_revision(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            refs = create_fixture(repo)
            before, after = snapshots(repo, [refs["base"], refs["head"]])
            states = [observations(HERE / f"recorded/{side}.json", snap) for side, snap
                      in zip(("base", "head"), (before, after))]
            review = compare(before, after, dict(base=None, head=None), states)
            self.assertEqual(review["scenario_support"], dict(total=3, matching=1, different=2, incomplete=0,
                                                              unpaired=0, digest_matched=3, name_matched=0))
            self.assertEqual({(r["scenario"], r["measurement"]) for r in review["measurement_changes"]},
                             {("Negative price", "stored"), ("Negative price", "returned"), ("Size type", "returnType")})
            with self.assertRaisesRegex(AtlasError, "revision"):
                observations(HERE / "recorded/base.json", after)
            malformed = json.loads((HERE / "recorded/head.json").read_bytes())
            malformed["observations"][0]["input_sha256"] = False
            path = Path(tmp) / "invalid.json"
            path.write_text(json.dumps(malformed))
            with self.assertRaisesRegex(AtlasError, "input_sha256"):
                observations(path, after)

    def test_input_identity_withholds_unrelated_differences_and_counts_absences(self):
        key = ("fn.q", ".fn", "round")
        before, after = CapturedReadings(), CapturedReadings()
        before[key], after[key] = {"value": 10}, {"value": 16}
        for ids in (({key: "1" * 64}, {key: "2" * 64}), ({key: "1" * 64}, {})):
            before.input_digests, after.input_digests = ids
            rows = pair_scenarios((before, after))
            self.assertEqual(rows[0]["pairing"], "input identity mismatch")
            self.assertEqual(scenario_support(rows)["unpaired"], 1)
            self.assertFalse(scenario_diff(rows))
        rows = pair_scenarios((dict(before), {key: {"other": 10}}))
        self.assertEqual(scenario_support(rows)["incomplete"], 1)
        self.assertEqual(scenario_support(rows)["name_matched"], 1)
        self.assertTrue(all(x["status"] == "observed on one side" for x in scenario_diff(rows)))
