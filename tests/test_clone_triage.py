"""Protocol mechanics use synthetic forms. No participant data is collected here."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.cli import canonical
from atlas.system_demo import publish_directory
from atlas.workspace import snapshot
from examples.clone_triage.study import READERS, make_documents, score


class CloneTriageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        repo = cls.root / "fixture"
        repo.mkdir()
        def git(*args):
            subprocess.run(["git", "-C", repo, "-c", "user.name=Example", "-c", "user.email=q@example.invalid",
                            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                           check=True, capture_output=True)
        git("init", "-q", "--template=")
        src = []
        for i in range(9):
            body = f"a:s+{i};b:2+a*4;c:b+a"
            src.extend([f".n.a{i}:{{[s]{body};s-{i}}}", f".n.b{i}:{{[s]{body};s%{i+1}}}",
                        f".n.c{i}:{{[s]s+{i}+77}}", f".n.d{i}:{{[t]t+{i}+77}}"])
        (repo / "example.q").write_text("\n".join(src) + "\n")
        git("add", ".")
        git("commit", "-qm", "synthetic fixture")
        cls.snap = snapshot(repo, "HEAD")
        cls.docs = make_documents(cls.snap, "synthetic", "round1", 8)
        cls.study = cls.root / "prepared"
        publish_directory(cls.study, cls.docs)
        cls.plan = json.loads(cls.docs["facilitator/plan.json"])

    def test_reproducible_and_blind(self):
        self.assertEqual(make_documents(self.snap, "synthetic", "round1", 8), self.docs)
        self.assertNotEqual(make_documents(self.snap, "synthetic", "new", 8), self.docs)
        self.assertEqual(len(self.plan["cases"]), 20)
        sites = set()
        for case in self.plan["cases"]:
            key = tuple(sorted((e["path"], e["name"]) for e in case["evidence"]))
            self.assertNotIn(key, sites)
            sites.add(key)
            self.assertTrue(all(len(e["source_sha256"]) == 64 and e["blob"] for e in case["evidence"]))
        ids = {c["id"] for c in self.plan["cases"]}
        orders = []
        for reader in READERS:
            packet = self.docs[f"packets/{reader}/tasks.txt"]
            template = json.loads(self.docs[f"packets/{reader}/{reader}.json"])
            self.assertEqual(ids, {r["case"] for r in template["reviews"]})
            orders.append([r["case"] for r in template["reviews"]])
            self.assertFalse(any(m in packet for m in ("parameter-normalized", "exact statement syntax", "criteria", "fingerprint")))
            for ident in ids: self.assertIn(ident, packet)
        self.assertNotEqual(*orders)

    def test_empty_partial_and_registered_threshold(self):
        with TemporaryDirectory() as tmp:
            returned = Path(tmp)
            blank = score(self.study, returned)["results"]
            self.assertEqual(blank["blocks"]["decision"], "insufficient reviews")
            self.assertEqual(blank["context"]["decision"], "descriptive only")
            self.assertIsNone(blank["blocks"]["median_slower_review_seconds"])
            for reader in READERS:
                form = json.loads(self.docs[f"packets/{reader}/{reader}.json"])
                for r in form["reviews"]:
                    r.update(source_match="yes", worth_following="yes", elapsed_seconds=140 if reader=="R1" else 180)
                (returned / f"{reader}.json").write_text(canonical(form))
                if reader == "R1":
                    self.assertEqual(score(self.study, returned)["results"]["blocks"]["paired_reviews"], 0)
            result = score(self.study, returned)["results"]["blocks"]
            self.assertEqual((result["decision"], result["median_slower_review_seconds"]), ("meets local follow-up criteria", 180))
            ids = {c["id"] for c in self.plan["cases"] if c["mode"] == "blocks"}
            case = next(r for r in form["reviews"] if r["case"] in ids)
            case.update(source_match="unsure", reason="unit-test fixture")
            (returned / "R2.json").write_text(canonical(form))
            result = score(self.study, returned)["results"]["blocks"]
            self.assertEqual(result["decision"], "below local follow-up criteria")
            self.assertEqual(result["source_match_disagreements"], 1)
            self.assertEqual(result["both_worth_following"], 8)
            case["elapsed_seconds"] = True
            (returned / "R2.json").write_text(canonical(form))
            with self.assertRaisesRegex(ValueError, "elapsed seconds"):
                score(self.study, returned)

    def test_reject_mixed_forms_and_modified_evidence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            returned = root / "received"
            returned.mkdir()
            doc = json.loads(self.docs["packets/R1/R1.json"])
            for name in ("one", "other"):
                (returned / f"{name}.json").write_text(canonical(doc))
            with self.assertRaisesRegex(ValueError, "same reviewer"):
                score(self.study, returned)
            doc["study"] = "another"
            (returned / "one.json").write_text(canonical(doc))
            with self.assertRaisesRegex(ValueError, "another study"):
                score(self.study, returned)
            study = root / "study"
            publish_directory(study, self.docs)
            (study / "facilitator/blocks.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "preregistered artifact"):
                score(study, returned)

    def test_small_samples_remain_descriptive(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            publish_directory(root / "study", make_documents(self.snap, "synthetic", "round1", 1))
            returned = root / "received"
            returned.mkdir()
            self.assertEqual(score(root / "study", returned)["results"]["blocks"]["decision"],
                             "insufficient candidate groups")


if __name__ == "__main__":
    unittest.main()
