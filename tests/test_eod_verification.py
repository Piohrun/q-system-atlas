"""Keep the committed independent q readbacks, original captures and source revisions mutually verifiable."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.eod_verification.cases import HERE, DATE, anchor, make_inputs, observation, project


class IndependentPersistenceEvidence(unittest.TestCase):
    def setUp(self):
        self.native = json.loads((HERE/"native.json").read_bytes())
        self.cases = self.native["cases"]

    def test_preserved_source_and_native_q_capture_bytes_match_the_qualified_run(self):
        grade = json.loads((HERE/"qualification.json").read_bytes())
        self.assertTrue(all(q["passed"] for q in grade["questions"].values()))
        self.assertEqual(self.native["protocol_sha256"],sha256((HERE/"protocol.json").read_bytes()).hexdigest())
        self.assertEqual(grade["native_sha256"],sha256((HERE/"native.json").read_bytes()).hexdigest())
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)/"source"
            base,head = project(repo)
            expected = self.native["source_revisions"]
            for side,rev in (("base",base),("head",head)):
                digest = anchor(repo,".ev.dynamic",".Q.dpt",rev)
                self.assertEqual(expected[side],dict(revision=rev,blob=digest["blob"],source_sha256=digest["source_sha256"]))
            captures = make_inputs(repo,head,self.native)
            old = self.cases["base-native"]
            captures["base"] = observation(repo,base,".ev.dynamic",".Q.dpt","writer-base","old-root",old["before"],old,old["outcome"])
            digests = sorted(sha256((json.dumps(c,sort_keys=True,indent=2,ensure_ascii=False)+"\n").encode()).hexdigest()
                             for c in captures.values())
            self.assertEqual(grade["questions"]["EV9"]["original_file_sha256"],digests)

    def test_querying_a_prototype_is_independent_of_its_physical_partition(self):
        c = self.cases["absent"]
        self.assertEqual(c["virtual"]["ok"]["cols"],["date","prototype","unrelated"])
        self.assertEqual(c["virtual"]["ok"]["rows"],[])
        self.assertIn("error",c["early"]["raw"])
        self.assertIn("error",c["direct"])
        self.assertFalse(any(p.startswith(DATE+"/trades/") for p in c["files"]))
        self.assertEqual(c["late"]["raw"]["ok"]["rows"],[{"prototype":47,"unrelated":99}])

    def test_filesystem_obstacle_and_heterogeneous_data_have_distinct_q_outcomes(self):
        failed = self.cases["blocked-column"]
        self.assertEqual(failed["outcome"],{"error":"type"})
        self.assertEqual(set(failed["after"]["files"]),{"sym",DATE+"/trades/sym",DATE+"/trades/qty"})
        self.assertIn("error",failed["after"]["reader"]["raw"])
        nested = self.cases["nested"]
        self.assertEqual(nested["outcome"]["ok"]["text"],"trades")
        self.assertIn(DATE+"/trades/bad#",nested["after"]["files"])
        self.assertEqual(nested["after"]["reader"]["physical"]["ok"][-1]["qtype"],77)
