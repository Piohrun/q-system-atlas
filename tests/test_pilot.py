"""Acceptance checks for participant separation and coordinator scoring using synthetic forms."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

TOOL = Path(__file__).resolve().parents[1] / "examples/pilot/pilot.py"


class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.study = cls.root / "round"
        subprocess.run([sys.executable, TOOL, "prepare", "--out", cls.study, "--cohort", "qa", "--participants", "4"],
                       capture_output=True, check=True)
        cls.roster = json.loads((cls.study / "facilitator/plan.json").read_bytes())["roster"]

    def command(self, *args, check=True):
        return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, check=check)

    def packet(self, row):
        return ZipFile(self.study / "packets" / row["participant"] / f"period-{row['period']}.zip")

    def test_orthogonal_assignments_equal_inputs_and_dynamic_uncertainty(self):
        counts = Counter((row["case"], row["period"], row["condition"]) for row in self.roster)
        self.assertEqual(set(counts.values()), {1})
        self.assertEqual(len(counts), 8)
        assets = {}
        for row in self.roster:
            with self.packet(row) as z:
                files = set(z.namelist())
                self.assertFalse(any("rubric" in x or "facilitator" in x for x in files))
                self.assertEqual("atlas/index.html" in files, row["condition"] == "atlas")
                raw = {k: z.read(k) for k in files if not k.startswith(("atlas/", "response-")) and k != "START.md"}
                if row["case"] in assets:
                    self.assertEqual(assets[row["case"]], raw)
                assets[row["case"]] = raw
                if row["condition"] == "atlas":
                    review = json.loads(z.read("atlas/data/review.json"))
                    change, = review["changes"]
                    self.assertEqual(change["path"], "rule.q")
                    self.assertTrue(change["callers"])
                    self.assertTrue(review["observations"][0]["base"]["check_passed"])
                    self.assertTrue(review["observations"][0]["head"]["check_passed"])
                    dispatch, gap = ((".depth.send", "unresolved-peer") if row["case"] == "depth" else
                                     (".limits.apply", "unresolved-get"))
                    self.assertTrue(any(s["name"] == dispatch and s["kind"] == gap for s in review["unresolved_sites"]))
        for case in assets:
            self.assertEqual(sum(path.startswith("head/") and path.endswith(".q") for path in assets[case]), 5)

    def test_masks_roles_preserves_timeouts_and_scores_within_participants(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "returned"
            folder.mkdir()
            for row in self.roster:
                if row["participant"] == "P004" and row["condition"] == "atlas":
                    continue
                with self.packet(row) as z:
                    path = f"response-{row['id']}.json"
                    form = json.loads(z.read(path))
                slow = row["participant"] == "P003" and row["condition"] == "source"
                form.update(status="time_limit" if slow else "completed", elapsed_seconds=900 if slow else
                            {"atlas": 100, "source": 120}[row["condition"]])
                for q in form["answers"].values():
                    q.update(answer="Synthetic test text", evidence="rule.q:2")
                (folder / path).write_text(json.dumps(form))
            mask = Path(tmp) / "grades.json"
            self.command("blind", "--study", self.study, "--responses", folder, "--out", mask)
            doc = json.loads(mask.read_bytes())
            self.assertEqual(len(doc["rows"]), 7)
            for g in doc["rows"]:
                self.assertEqual(set(g), {"id", "case", "answers", "marks"})
                self.assertNotIn(g["id"], {r["id"] for r in self.roster})
                for mark in g["marks"].values():
                    mark.update(correct=True, cited=True, overclaim=False)
            mask.write_text(json.dumps(doc))
            invocation = ("score", "--study", self.study, "--responses", folder, "--grades", mask)
            local_grader = self.study / "facilitator/grading.py"
            data = subprocess.check_output([sys.executable, "-I", local_grader, *invocation], text=True)
            self.assertEqual(data, self.command(*invocation).stdout)
            result = json.loads(data)
            self.assertEqual(result["enrolled"], 4)
            self.assertEqual(result["paired_scored"], 3)
            self.assertEqual(result["paired_completed"], 2)
            self.assertEqual(result["status_by_condition"]["source"]["time_limit"], 1)
            self.assertEqual(result["status_by_condition"]["atlas"]["missing"], 1)
            self.assertEqual(result["median_paired_atlas_minus_source"]["points"], 0)
            self.assertEqual(result["median_paired_atlas_minus_source"]["completed_seconds"], -20)

            doc["rows"][0]["marks"]["behavior"]["correct"] = False
            mask.write_text(json.dumps(doc))
            self.assertIn("citation point", self.command(*invocation, check=False).stderr)
            doc["rows"][0]["marks"]["behavior"]["cited"] = False
            mask.write_text(json.dumps(doc))
            p = next(folder.glob("*.json"))
            form = json.loads(p.read_bytes())
            form["answers"]["test"]["answer"] = "Edited after grading"
            p.write_text(json.dumps(form))
            self.assertIn("masked grading file", self.command(*invocation, check=False).stderr)

    def test_team_materials_match_revisions_state_and_participant_boundaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rubric = json.loads((self.study / "facilitator/rubric.json").read_bytes())
            config = {"schema_version": 1, "cases": []}
            for row in self.roster[:4]:
                if row["condition"] != "atlas":
                    continue
                case = row["case"]
                case_root = root / case
                with self.packet(row) as z:
                    for item in z.namelist():
                        if item.startswith("response-") or item == "START.md":
                            continue
                        target = case_root / (item if item.startswith("atlas/") else "raw/" + item)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(z.read(item))
                config["cases"].append({"name": "Team " + case, "raw_dir": case + "/raw",
                                        "atlas_dir": case + "/atlas", "rubric": rubric[case]})
            config["questions"] = {k: "Team asks about " + k + "?" for k in rubric["depth"]}
            manifest = root / "coordinator.json"
            manifest.write_text(json.dumps(config))
            common = ("prepare", "--materials", manifest, "--out")
            team = root / "team"
            self.command(*common, team)
            plan = json.loads((team / "facilitator/plan.json").read_bytes())
            self.assertEqual({r["case"] for r in plan["roster"]}, {"Team depth", "Team availability"})
            self.assertEqual(plan["questions"], config["questions"])
            for packet in (team / "packets").glob("*/*.zip"):
                with ZipFile(packet) as z:
                    self.assertIn("Team asks about behavior?", z.read("START.md").decode())
                    self.assertFalse(any("rubric" in file for file in z.namelist()))
            dest = root / "invalid"
            field = root / "depth/raw/revisions.json"
            original = field.read_bytes()
            field.write_text(json.dumps({"base": "a" * 40, "head": "b" * 40}))
            self.assertIn("revision differs", self.command(*common, dest, check=False).stderr)
            field.write_bytes(original)
            field = root / "depth/raw/evidence/head-state.json"
            original = field.read_bytes()
            data = json.loads(original)
            data["observations"][0]["values"]["check_passed"] = 1
            field.write_text(json.dumps(data))
            self.assertIn("raw head states differ", self.command(*common, dest, check=False).stderr)
            field.write_bytes(original)
            leaked = root / "depth/raw/branded.html"
            leaked.write_bytes((root / "depth/atlas/review.html").read_bytes())
            self.assertIn("source-only condition", self.command(*common, dest, check=False).stderr)
            leaked.unlink()
            key = root / "depth/raw/notes.md"
            key.write_text("\n".join(rubric["depth"].values()))
            self.assertIn("complete facilitator rubric", self.command(*common, dest, check=False).stderr)
            key.unlink()
            key.symlink_to(manifest)
            self.assertIn("symlink", self.command(*common, dest, check=False).stderr)
            self.assertFalse(dest.exists())

    def test_packet_bytes_repeat_and_invalid_response_is_rejected(self):
        with TemporaryDirectory() as tmp:
            again = Path(tmp) / "study"
            self.command("prepare", "--out", again, "--cohort", "qa", "--participants", "4")
            for p in self.study.glob("packets/*/*.zip"):
                self.assertEqual(p.read_bytes(), (again / p.relative_to(self.study)).read_bytes())
            existing = self.command("prepare", "--out", self.study, check=False)
            self.assertNotEqual(existing.returncode, 0)
            token = self.roster[0]["id"]
            with self.packet(self.roster[0]) as z:
                form = json.loads(z.read(f"response-{token}.json"))
            form.update(elapsed_seconds=True, status="completed")
            out = again / "returned"
            (out / "bad.json").write_text(json.dumps(form))
            args = ("blind", "--study", again, "--out", again / "answers.json")
            self.assertIn("whole elapsed seconds", self.command(*args, check=False).stderr)
            form["elapsed_seconds"] = 20
            (out / "bad.json").write_text(json.dumps(form))
            (out / "duplicate.json").write_text(json.dumps(form))
            self.assertIn("duplicate response", self.command(*args, check=False).stderr)
            self.assertFalse((again / "answers.json").exists())


if __name__ == "__main__":
    unittest.main()
