import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.cli import grammar
from atlas.test_source import declarations, match
from examples.case_source.capture import fixture, HERE


ROOT = Path(__file__).resolve().parents[1]
FILE = "tests/test_controls.q"


class CaseSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.repo = cls.root/"project"
        cls.refs = fixture(cls.repo)
        cls.control = json.loads((HERE/"protocol.json").read_bytes())["base_expectations"]
        cls.report = {s: json.loads((HERE/"recorded"/s/"test-results.json").read_bytes()) for s in cls.refs}
        with grammar() as lib:
            cls.catalog = declarations((HERE/"test_controls.q").read_bytes(),lib)

    def review(self, report=None, side="head", records="recorded"):
        if report is None:
            report = self.report[side]
        source = self.root/"run.json"
        source.write_text(json.dumps(report))
        args = [ROOT/"qatlas","review","--repo",self.repo,"--base",self.refs["base"],"--head",self.refs["head"],
                "--"+side+"-report",source,"--"+side+"-coverage",HERE/records/side/"coverage.json","--format","json"]
        return json.loads(subprocess.check_output(args))

    def test_all_frozen_native_locations_match_each_revision(self):
        self.check_frozen_locations("recorded", "2.3.0")

    def test_frozen_locations_match_the_current_resq_release(self):
        """The same protocol, collected natively with resQ 2.4.1, yields the same source candidates."""
        self.check_frozen_locations("recorded-2.4.1", "2.4.1")
        old, new = (json.loads((HERE/name/"receipt.json").read_bytes()) for name in ("recorded", "recorded-2.4.1"))
        for side in self.refs:
            self.assertEqual(new[side]["commit"], self.refs[side])
            self.assertEqual(new[side]["cases"], old[side]["cases"])

    def test_current_release_without_line_annotations_withholds_ambiguous_cases(self):
        for side in self.refs:
            report = json.loads((HERE/"recorded-2.4.1/no-lines"/side/"test-results.json").read_bytes())
            self.assertTrue(all(t["line"] is None for t in report["tests"]))
            tests = self.review(report, side, "recorded-2.4.1/no-lines")["test_plan"]["runs"][side]["tests"]
            located = {t["label"]: t["case_source"]["declaration"]["line"] for t in tests
                       if t["case_source"]["state"] == "candidate"}
            self.assertEqual(located, {"Risk pricing / repeated": 48 + (side == "head")})
            self.assertEqual(len(tests), 11)

    def test_other_release_lines_and_identity_algorithms_are_withheld(self):
        from atlas.test_source import unsupported_framework
        for version in ("2.0.0", "2.3.0", "2.4.1", "2.10.3", "2.5.0-rc.1"):
            self.assertIsNone(unsupported_framework(dict(framework_version=version)), version)
            self.assertIsNone(unsupported_framework(dict(framework_version=version,
                                                         identity_algorithm="resq-test-case-id-v3")))
        for version in ("1.8.1", "3.0.0", "2.4", "2", "02.4.1", "2.4.1 ", "", None, 2):
            self.assertIn("2.x", unsupported_framework(dict(framework_version=version)), version)
        self.assertIn("identity algorithm", unsupported_framework(
            dict(framework_version="2.4.1", identity_algorithm="resq-test-case-id-v4")))
        report = json.loads((HERE/"recorded-2.4.1/head/test-results.json").read_bytes())
        for change in (dict(frameworkVersion="3.0.0"), dict(manifest={"identityAlgorithm": "resq-test-case-id-v4"})):
            modified = dict(report, **change)
            coverage = json.loads((HERE/"recorded-2.4.1/head/coverage.json").read_bytes())
            coverage["frameworkVersion"] = modified["frameworkVersion"]
            target = self.root/"coverage-variant"
            target.mkdir(exist_ok=True)
            (target/"head").mkdir(exist_ok=True)
            (target/"head/coverage.json").write_text(json.dumps(coverage))
            source = self.root/"variant.json"
            source.write_text(json.dumps(modified))
            args = [ROOT/"qatlas","review","--repo",self.repo,"--base",self.refs["base"],"--head",self.refs["head"],
                    "--head-report",source,"--head-coverage",target/"head/coverage.json","--format","json"]
            tests = json.loads(subprocess.check_output(args))["test_plan"]["runs"]["head"]["tests"]
            self.assertEqual({t["case_source"]["state"] for t in tests}, {"withheld"}, change)
            # The verdicts and function attribution remain available without the source match.
            self.assertEqual(len(tests), 11)

    def check_frozen_locations(self, records, version):
        for side in self.refs:
            report = json.loads((HERE/records/side/"test-results.json").read_bytes())
            self.assertEqual(report["frameworkVersion"], version)
            evidence = self.review(report, side, records)["test_plan"]["runs"][side]
            raw = {(t["caseId"] or t["testId"]):t for t in report["tests"]}
            self.assertEqual(len(evidence["tests"]),11)
            for item in evidence["tests"]:
                case = raw[item["id"]]
                src = item["case_source"]
                self.assertEqual(src["reported_assertions"],case["assertsRun"])
                self.assertEqual(src["blob"],subprocess.check_output(["git","-C",self.repo,"rev-parse",self.refs[side]+":"+FILE],text=True).strip())
                shift = int(side=="head")
                expectation, = [r for r in self.control if r["declaration"]==case["line"]-shift]
                if "candidate_policy" in expectation:
                    self.assertEqual(src["state"],"withheld")
                    continue
                self.assertEqual(src["state"],"candidate")
                self.assertEqual(src["declaration"]["line"],case["line"])
                self.assertEqual([a["line"]-shift for a in src["assertions"]],expectation["possible_assertions"])
                if "conditional" in expectation:
                    self.assertIn("conditional or repeated expression",src["assertions"][-1]["context"])
                if "nested_case_body" in expectation:
                    self.assertIn("nested function body",src["assertions"][0]["context"])

    def test_old_reports_and_conflicting_identity(self):
        def source(**kw):
            return match(dict({"suite":"Risk pricing","description":"repeated","parameter_case":False},**kw),self.catalog)
        self.assertEqual(source()["declaration"]["line"],48)
        for modified in [dict(line=22),dict(line=500),dict(invalid_line=True),dict(description="wrong",line=48),
                         dict(kind="property"),dict(suite="Desk pricing"),dict(suite="Desk pricing",description="repeated (2)")]:
            self.assertEqual(source(**modified)["state"],"withheld",modified)
        report = json.loads(json.dumps(self.report["head"]))
        for t in report["tests"]:
            t.pop("line")
            t.pop("assertsRun")
        tests = self.review(report)["test_plan"]["runs"]["head"]["tests"]
        risk, = [t for t in tests if t["label"]=="Risk pricing / repeated"]
        self.assertEqual(risk["case_source"]["declaration"]["line"],49)
        self.assertIsNone(risk["case_source"]["reported_assertions"])

    def test_dirty_run_keeps_count_and_withholds_source_binding(self):
        r = json.loads(json.dumps(self.report["head"]))
        r["run"]["vcs"]["dirty"] = True
        tests = self.review(r)["test_plan"]["runs"]["head"]["tests"]
        self.assertEqual(len(tests),11)
        for t in tests:
            self.assertEqual(t["case_source"]["state"],"withheld")
            self.assertNotIn("declaration",t["case_source"])
            self.assertIsNotNone(t["case_source"]["reported_assertions"])

    def test_bracket_declarations_utf8_shadowed_names_and_unapplied_assertions(self):
        code = '''.tst.desc["Ordered";{should["literal";{
 s:"€";.tst.musteq[1;1];
 f:.tst.musteq[2;];
 v:`mustgt;
 missing:.notresq.musteq[1;1]
 }]}]
'''
        with grammar() as lib:
            parsed = declarations(code.encode(),lib)
            broken = declarations(b'.tst.desc["a"]{should["oops"]{.tst.musteq[1;2]\n',lib)
        row, = parsed["declarations"]
        self.assertEqual(len(row["assertions"]),1)
        item, = row["assertions"]
        self.assertEqual(item["column"],code.splitlines()[1].encode().index(b".tst.musteq")+1)
        self.assertIn("reason",broken)

    def test_report_path_and_title_must_agree_with_public_parent_identity(self):
        from atlas.test_source import check_parent_id
        row = self.report["base"]["tests"][0]
        info = dict(test_id=row["testId"])
        self.assertTrue(check_parent_id(FILE,row["suite"],row["description"],info))
        self.assertFalse(check_parent_id("tests/wrong.q",row["suite"],row["description"],info))
        self.assertFalse(check_parent_id(FILE,row["suite"]+" ",row["description"],info))
        r = json.loads(json.dumps(self.report["head"]))
        first = r["tests"][0]
        first["description"] = "checks price and a conditional floor"
        first["line"] = 13
        result=self.review(r)["test_plan"]["runs"]["head"]["tests"]
        bad,=[t for t in result if t["id"]==first["testId"]]
        self.assertIn("parent test ID",bad["case_source"]["reason"])

    def test_budget_does_not_silently_drop_unavailable_sites(self):
        from unittest.mock import patch
        from atlas import test_source
        from atlas.evidence import load_evidence
        from atlas.workspace import snapshots
        side="head"
        snap,=snapshots(self.repo,[self.refs[side]])
        run=load_evidence(HERE/"recorded"/side/"test-results.json",None,self.refs[side])
        raw=next(t for t in run["tests"] if "conditional floor" in t["label"])
        tests=[dict(raw)]
        plan=dict(runs={"base":{"tests":[]},"head":{"tests":tests}})
        with grammar() as lib, patch.object(test_source,"MAX_REPORT_SITES",0):
            test_source.attach(plan,[snap,snap],{"head":run},lib)
        self.assertTrue(tests[0]["case_source"]["assertions_truncated"])
        self.assertEqual(tests[0]["case_source"]["assertions"],[])

    def test_invalid_report_lines_missing_source_and_generic_verdicts(self):
        from atlas.evidence import load_evidence
        from atlas.test_source import attach
        from atlas.workspace import snapshots
        path = HERE/"recorded/head/test-results.json"
        snap, = snapshots(self.repo,[self.refs["head"]])
        raw = load_evidence(path,None,self.refs["head"])
        chosen = raw["tests"][0]
        generic = dict(id="junit-case",file=FILE,status="pass")
        for reported,path_override,expected in [(False,None,"invalid"),(True,"tests/no-such-file.q","unavailable")]:
            item = dict(chosen)
            if not reported:
                item["resq_source"] = dict(item["resq_source"],invalid_line=True)
            item["file"] = path_override or FILE
            group = [dict(item),dict(generic)]
            plan = {"runs":{"base":{"tests":[]},"head":{"tests":group}}}
            with grammar() as lib:
                attach(plan,[snap,snap],{"head":dict(raw,tests=[item,generic])},lib)
            self.assertIn(expected,group[0]["case_source"]["reason"])
            self.assertNotIn("case_source",group[1])
