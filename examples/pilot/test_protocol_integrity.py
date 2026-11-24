"""Software-only exercises using blank packets and simulated forms in a temporary directory."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from check_writer_packets import check
from grading import encode


class IntegrityChecks(unittest.TestCase):
    def test_writer_packet_parity_changed_clock_receipts_and_missing_archive(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            study = root/"study"
            subprocess.run([sys.executable, HERE/"pilot.py", "prepare", "--writers", "--participants", "4",
                            "--cohort", "simulated-integrity", "--out",study],check=True,capture_output=True)
            self.assertEqual(check(study)["verified_packets"],8)
            grade = study/"facilitator/grading.py"
            plan = json.loads((study/"facilitator/plan.json").read_bytes())
            for r in plan["roster"]:
                filename = f"response-{r['id']}.json"
                with ZipFile(study/"packets"/r["participant"]/f"period-{r['period']}.zip") as z:
                    form = json.loads(z.read(filename))
                form.update(status="completed",elapsed_seconds=100 if r["condition"]=="source" else 75)
                for a in form["answers"].values():
                    a.update(answer="Simulated software input.",evidence="Fixture reference for manual grading.",confidence="high")
                (study/"returned"/filename).write_bytes(encode(form))
            marks = root/"marks.json"
            def score():
                return subprocess.run([sys.executable,"-I",grade,"score","--study",study,"--grades",marks],capture_output=True,text=True)
            subprocess.run([sys.executable,"-I",grade,"blind","--study",study,"--out",marks],check=True,capture_output=True)
            doc=json.loads(marks.read_bytes())
            for r in doc["rows"]:
                self.assertTrue(all("confidence" not in a for a in r["answers"].values()))
                for m in r["marks"].values():
                    m.update(correct=True,cited=True,overclaim=False)
            marks.write_bytes(encode(doc))
            before=json.loads(score().stdout)
            self.assertEqual(before["registered_assessment"]["status"],"meets local criteria")
            self.assertEqual(before["packet_verification"]["verified"],8)
            self.assertEqual(before["registered_assessment"]["by_case"]["pricing"]["atlas"]["paired_eligible"],2)
            p=next((study/"returned").glob("*.json"))
            original=p.read_bytes(); modified=json.loads(original);modified["elapsed_seconds"]-=1
            p.write_bytes(encode(modified))
            self.assertIn("elapsed seconds differ",score().stderr)
            p.write_bytes(original)
            packet=next((study/"packets").glob("*/*.zip"))
            raw=packet.read_bytes()
            with ZipFile(packet,"a") as z: z.writestr("unexpected.txt","simulation")
            self.assertIn("registered bytes",score().stderr)
            packet.unlink()
            self.assertIn("unavailable",json.loads(score().stdout)["registered_assessment"]["status"])
            packet.write_bytes(raw)
            doc["rows"][0]["marks"]["behavior"]["cited"]=False
            marks.write_bytes(encode(doc))
            after=json.loads(score().stdout)["registered_assessment"]
            self.assertEqual(sum(r["high_without_citation_credit"] for r in after["by_condition"].values()),1)
            self.assertEqual(sum(r["false_high_confidence"] for r in after["by_condition"].values()),0)


if __name__=="__main__":
    unittest.main()
