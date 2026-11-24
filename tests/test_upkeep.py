import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.cli import canonical
from atlas.system_demo import publish_directory
from examples.pilot import upkeep as u


class UpkeepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = u.make_documents(2, "synthetic", 300)
        cls.plan = json.loads(cls.docs["facilitator/plan.json"])

    def test_reference_snapshots_and_blinded_packet(self):
        self.assertEqual(self.docs, u.make_documents(2, "synthetic", 300))
        self.assertEqual(self.plan["starting_base"]["total"], 5)
        self.assertEqual(self.plan["starting_head"]["checks"], [False,False,False,False,True])
        self.assertEqual(next(d["line"] for d in self.plan["anchors"]["head"] if d["name"]==".risk.gross"), 2)
        self.assertNotIn(".risk.gross", self.docs["packets/P001/START.txt"])
        self.assertNotEqual(self.plan["revisions"]["base"], self.plan["revisions"]["head"])

    def test_paired_rubric_timeouts_and_tamper(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            study=root/"task"
            returns=root/"returns"
            returns.mkdir()
            publish_directory(study,self.docs)
            self.assertIsNone(u.score(study,returns)["median_full_repair_seconds"])
            folder=returns/"P001"
            folder.mkdir()
            form=json.loads(self.docs["packets/P001/session.json"])
            form.update(status="completed",elapsed_seconds=79)
            (folder/"session.json").write_text(canonical(form))
            m=json.loads(self.docs["packets/P001/.qatlas.json"])
            m["processes"][u.SERVICE]=["risk/*.q","gateway/*.q"]
            m["capabilities"][u.CAP]=[".risk.*",".wire.value"]
            m["catalog"][u.CAP]["tests"]=[".check.gross"]
            m["tours"][u.TOUR]["steps"][1].update(path="risk/gross.q",symbol=".risk.gross")
            edited=folder/".qatlas.json"
            edited.write_text(canonical(m))
            data=u.score(study,returns)
            self.assertEqual(data["results"][0]["checks_repaired"], [1,3,4])
            self.assertIsNone(data["median_full_repair_seconds"])
            m["capabilities"][u.CAP]=[".risk.gross",".wire.value"]
            edited.write_text(canonical(m))
            data=u.score(study,returns)
            self.assertEqual((data["completed_full_repairs"],data["missing"],data["median_full_repair_seconds"]),(1,1,79))
            form.update(status="time_limit",elapsed_seconds=300)
            (folder/"session.json").write_text(canonical(form))
            edited.write_text("{")
            data=u.score(study,returns)
            self.assertEqual(data["timeouts"],1)
            self.assertIsNotNone(data["results"][0]["submitted"]["error"])
            self.assertIsNone(data["median_full_repair_seconds"])
            (study/"source/head/risk/gross.q").write_text("edited")
            with self.assertRaisesRegex(ValueError,"source exhibit"):
                u.score(study,returns)


if __name__ == "__main__":
    unittest.main()
