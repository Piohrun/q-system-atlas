"""Synthetic unit inputs exercise preregistration math without recording pilot outcomes."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.pilot import grading as g


class RegisteredDecisionTests(unittest.TestCase):
    def fixture(self, n=4):
        plan = dict(protocol=g.PROTOCOL, time_limit_seconds=900, roster=[])
        for i in range(n):
            first_case, first_mode = (("A", "source"), ("A", "atlas"), ("B", "source"), ("B", "atlas"))[i%4]
            for period, mode, case in ((1, first_mode, first_case), (2, "source" if first_mode=="atlas" else "atlas", "A" if first_case=="B" else "B")):
                plan["roster"].append(dict(participant=f"P{i}", condition=mode, case=case, period=period))
        people = {}
        for r in plan["roster"]:
            mode = r["condition"]
            people.setdefault(r["participant"], {})[mode] = dict(case=r["case"], period=r["period"], status="completed",
                      points=8, correct=4, cited=4, overclaims=0, seconds=75 if mode=="atlas" else 100,
                      confidence_rated=0, high_confidence=0, false_high_confidence=0)
        return plan, people

    def test_exact_threshold_medians_and_loss_of_accuracy(self):
        plan, people = self.fixture()
        got = g.assessment(plan, people, list(people.values()))
        self.assertEqual(got["status"], "meets local criteria")
        self.assertEqual(got["paired_correct_reduction_percent"], 25)
        self.assertEqual(got["median_within_person_reduction_percent"], 25)
        for p in people.values():
            p["atlas"]["seconds"] += 1
        self.assertEqual(g.assessment(plan, people, list(people.values()))["status"], "below local criteria")
        plan, people = self.fixture(8)
        for i in range(8):
            people[f"P{i}"]["atlas"]["seconds"] = 60
        # A missing answer and one-sided exclusions cannot imply benefit when
        # the subset loses an entire sequence or enrollment is incomplete.
        del people["P0"]["atlas"]
        subset = [v for v in people.values() if len(v)==2]
        got = g.assessment(plan, people, subset)
        self.assertEqual(got["status"], "insufficient paired evidence")
        self.assertEqual(got["coverage"]["source"]["correct_but_other_period_ineligible"], 1)
        self.assertIsNone(got["complete_enrollment_correctness_no_loss"])

    def test_timing_pass_cannot_offset_fewer_correct_answers(self):
        plan, people = self.fixture(16)
        for i in range(4):
            people[f"P{i}"]["atlas"].update(correct=3, cited=3, points=6)
        supported = [p for p in people.values() if p["atlas"]["points"] == 8]
        result = g.assessment(plan, people, supported)
        self.assertEqual(result["paired_correct_reduction_percent"], 25)
        self.assertFalse(result["complete_enrollment_correctness_no_loss"])
        self.assertEqual(result["status"], "below local criteria")
        self.assertEqual(sum(r["paired_correct"] for r in result["sequence_coverage"]), 12)

    def test_legacy_confidence_blinding_and_tamper(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"facilitator").mkdir()
            returned=root/"returned"
            returned.mkdir()
            questions = {k:k for k in ("a","b","c","d")}
            roster = [dict(id="1",participant="P1",period=1,case="A",condition="source")]
            plan=dict(protocol=g.LEGACY_PROTOCOL,study="example",roster=roster,questions=questions,time_limit_seconds=30)
            (root/"facilitator/plan.json").write_bytes(g.encode(plan))
            answers={q:dict(answer="fixture",evidence="file.q:1") for q in questions}
            answers["a"]["confidence"]="high"
            (returned/"response.json").write_bytes(g.encode(dict(id="1",study="example",elapsed_seconds=30,status="time_limit",answers=answers)))
            args = type("Args", (), dict(study=root,responses=returned,out=root/"marks.json"))
            g.blind(args)
            masked=json.loads(args.out.read_bytes())
            self.assertNotIn("confidence", str(masked["rows"][0]["answers"]))
            for q in questions:
                masked["rows"][0]["marks"][q]=dict(correct=False,cited=False,overclaim=q=="a")
            args.out.write_bytes(g.encode(masked))
            result=g.score(root, returned, args.out)["registered_assessment"]
            self.assertIn("legacy", result["status"])
            self.assertEqual(result["by_condition"]["source"]["false_high_confidence"], 1)
            self.assertEqual(result["by_condition"]["source"]["confidence_rated"], 1)
            self.assertEqual(result["coverage"]["source"]["timeouts"], 1)
            plan["protocol"]=g.PROTOCOL
            (root/"facilitator/plan.json").write_bytes(g.encode(plan))
            with self.assertRaisesRegex(ValueError, "preregistered plan"):
                g.read_responses(root, returned)


if __name__ == "__main__":
    unittest.main()
