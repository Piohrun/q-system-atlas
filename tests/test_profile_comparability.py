"""Keep similarly labelled captures distinct when their supplied evidence differs."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from atlas.profile_runs import build_profile_report
from atlas.profiles import profile_comparison, profile_lines
from atlas.render import render_html, render_text
from atlas.review import compare
from atlas.runtime import validate_trace
from atlas.workspace import snapshots

ROOT = Path(__file__).resolve().parents[1]


class ProfileComparabilityTests(unittest.TestCase):
    def setUp(self):
        self.trace = json.loads((ROOT / 'examples/replay/trace.json').read_bytes())

    def pair(self, base=None, head=None):
        docs = {k: doc or self.trace for k, doc in [('base', base), ('head', head)]}
        return profile_comparison({k: validate_trace(doc, doc["revision"]) for k, doc in docs.items()})

    def test_supplied_workload_and_process_identity(self):
        bound = dict(self.trace, workload_sha256="1"*64)
        self.assertEqual(len(self.pair(bound, bound)["pairs"]), 1)
        legacy = self.pair()
        self.assertEqual(len(legacy["pairs"]), 1)
        self.assertIn("exact inputs are unknown", " ".join(profile_lines(legacy)))
        changed_role = deepcopy(bound)
        changed_role["processes"][1]["label"] = "Historical database"
        for other in (dict(bound, workload_sha256="2"*64), self.trace, changed_role):
            summary = self.pair(bound, other)
            self.assertFalse(summary["pairs"])
            lines = "\n".join(profile_lines(summary))
            self.assertIn("Base · rdb-1 (Intraday RDB)", lines)
            self.assertIn("Head · rdb-1", lines)
            self.assertIn("1"*64, lines)
        self.assertIn("Historical database", lines)

    def test_harness_site_requires_same_declared_digest(self):
        base = deepcopy(self.trace)
        base["profiles"][0].update(source="subscriber", line=12)
        head = deepcopy(base)
        next(s for s in head["sources"] if s["id"]=="subscriber")["sha256"] = "4"*64
        self.assertTrue(self.pair(base, base)["pairs"])
        self.assertFalse(self.pair(base, head)["pairs"])

    def test_guarded_binding_keeps_repeated_timings_as_individual_readings(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / 'repo'
            git = fixture_git(repo)
            path = repo / 'worker.q'
            path.write_text("worker:{[x]x+1};\n")
            git('add', '.')
            git('commit', '-qm', 'base')
            base = git('rev-parse', 'HEAD')
            src = {"base": path.read_bytes()}
            path.write_text("worker:{[x]x+2};\nif[enabled;worker:{[x]x-1}];\n")
            git('add', '.')
            git('commit', '-qm', 'guard')
            head = git('rev-parse', 'HEAD')
            src["head"] = path.read_bytes()
            index = snapshots(repo, (base, head))
            definition = index[1].definitions["worker.q", "worker"]
            self.assertTrue(definition["conditionally_reassigned"])
            review = compare(*index, {"base": None, "head": None}, ({}, {}))
            for text in (render_html(review), render_text(review)):
                self.assertNotIn("Only file-specific hits can be attributed here", text)
            workload = root / 'input'
            workload.write_bytes(b'fixed')
            captures = {"base": [], "head": []}
            for side, revision in (("base",base), ("head",head)):
                for i in range(5):
                    run = f"{side}-{i}"
                    report = dict(kind="atlas-trace", schema_version=1, run_id=run, scenario="one", producer="test",
                                  runtime="q", revision=revision, workload_sha256=hashlib.sha256(b'fixed').hexdigest(),
                                  sources=[dict(id="impl", path="worker.q", scope="revision",
                                                sha256=hashlib.sha256(src[side]).hexdigest())],
                                  processes=[dict(id="p", label="worker", complete=True, last_seq=0, dropped=0)],
                                  events=[], profiles=[dict(process="p", function="worker", method="timed-calls",
                                                            clock="wall", count=2, duration_ns=120, source="impl", line=1)])
                    file = root / (run+".json")
                    file.write_text(json.dumps(report))
                    captures[side].append(file)
            result = build_profile_report(repo, base, head, workload, *captures.values(), indexed=index)
            site, = result["sites"]
            self.assertIsNone(site["delta"])
            self.assertIsNone(site["sides"]["head"]["summary"])
            self.assertEqual([r["value"] for r in site["sides"]["head"]["readings"]], [60]*5)
            self.assertIn("binding uncertain", " ".join(site["limitations"]))
