from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from atlas.cli import main
from atlas.demo import fixture_git
from atlas.profile_runs import build_profile_report
from atlas.repository import AtlasError
from atlas.runtime import validate_trace
from atlas.stack_samples import as_profile_capture, build_stack_report, render_report
from atlas.workspace import snapshot

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/stack_samples"


class StackSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.repo = cls.root / "repo"
        spec = importlib.util.spec_from_file_location("stack_fixture", EXAMPLE / "capture.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cls.revision = module.make_repo(cls.repo)
        cls.snap = snapshot(cls.repo, cls.revision)
        cls.raw = json.loads((EXAMPLE / "recorded/native.json").read_bytes())

    def test_retained_native_calls_resolve_distinct_paths(self):
        model = build_stack_report(self.raw, self.snap)
        self.assertEqual((model["observed"], model["missing"], model["empty"]), (10, 0, 0))
        frames = {f["name"]: f for f in model["frames"] if f.get("function")}
        self.assertEqual(set(frames), {".sample.left", ".sample.right", ".sample.spin"})
        self.assertEqual([frames[n]["inclusive"] for n in (".sample.spin", ".sample.left", ".sample.right")], [10, 5, 5])
        self.assertEqual(sum(f["self"] for f in model["frames"]), 10)
        self.assertEqual(sum(p["count"] for p in model["paths"]), 10)
        for path in model["paths"]:
            names = [model["frames"][i]["name"] for i in path["frames"]]
            self.assertLess(names.index(".sample.left" if ".sample.left" in names else ".sample.right"), names.index(".sample.spin"))
        rendered = render_report(model, html=True)
        self.assertIn('href="#f', rendered)
        self.assertIn('<summary>worker.q:2</summary>', rendered)
        self.assertIn(".sample.spin:{[phase]", rendered)
        self.assertIn("outermost to leaf", render_report(model, html=False))
        permuted = dict(self.raw, samples=list(reversed(self.raw["samples"])))
        self.assertEqual(build_stack_report(permuted, self.snap), model)

    def test_recursion_unknown_leaf_missing_and_failed_denominators(self):
        doc = deepcopy(self.raw)
        spin = next(f for f in doc["samples"][0]["frames"] if f["name"] == ".sample.spin")
        unknown = dict(name=".other", file="unmapped.q", line=None, col=None)
        doc.update(requested=5, samples=[dict(seq=1, frames=[spin, spin, unknown]),
                                        dict(seq=3, error="child exited"), dict(seq=4, frames=[]),
                                        dict(seq=5, frames=[spin])])
        report = build_stack_report(doc, self.snap)
        self.assertEqual((report["observed"], report["missing"], report["empty"], len(report["failed"])), (3, 1, 1, 1))
        known, = [f for f in report["frames"] if f.get("function")]
        self.assertEqual((known["inclusive"], known["self"]), (2, 1))
        profile = as_profile_capture(report)
        self.assertFalse(profile["processes"][0]["complete"])
        reading, = profile["profiles"]
        self.assertEqual((reading["count"], reading["samples_taken"]), (2, 3))
        self.assertNotIn("duration_ns", reading)
        validate_trace(profile, self.revision, repo=self.repo)

    def test_missing_and_conflicting_frame_identity_never_fabricate_source(self):
        doc = deepcopy(self.raw)
        spin = next(f for f in doc["samples"][0]["frames"] if f["name"] == ".sample.spin")
        edits = [dict(file="worker.q"), dict(name=".other"), dict(col=99), dict(text_sha256="1"*64)]
        doc["samples"] = [dict(seq=i, frames=[dict(spin, **edit)]) for i,edit in enumerate(edits,1)]
        doc["requested"] = len(edits)
        report = build_stack_report(doc, self.snap)
        self.assertEqual({f["status"] for f in report["frames"]}, {"unmapped filename",
                         "no indexed named definition in mapped file","lambda position differs or is unavailable","function text unverified"})
        self.assertEqual(as_profile_capture(report)["profiles"], [])
        doc["sources"][0]["sha256"] = "0" * 64
        self.assertIn("source digest unverified", {f["status"] for f in build_stack_report(doc,self.snap)["frames"]})

    def test_same_name_in_different_files_and_native_root_spelling(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "source"
            git = fixture_git(repo)
            for filename, source in (("a.q", "f:{x+1};g:{x*3}"), ("b.q", "f:{x+2}")):
                (repo / filename).write_text(source + "\n")
            git("add", ".")
            git("commit", "-qm", "Two alternate source definitions")
            snap = snapshot(repo, "HEAD")
            mappings, stack = [], []
            for filename, function in (("a.q", "g"), ("b.q", "f")):
                definition = snap.definitions[filename, function]
                literal = definition["source"].split(":", 1)[1]
                file = "/chosen/" + filename
                mappings.append(dict(file=file, path=filename, sha256=snap.hashes[filename]))
                stack.append(dict(name=".." + function, file=file, line=1, text=literal,
                                  col=definition["lambda_location"]["column"] - 1))
            # A same-name definition with the other file's native text is retained as uncertain.
            stack.append(dict(stack[-1], file="/chosen/a.q"))
            raw = dict(self.raw, revision=snap.revision, sources=mappings, requested=1, samples=[dict(seq=1, frames=stack)])
            result = build_stack_report(raw, snap)
            self.assertEqual({(f["path"], f["function"]) for f in result["frames"] if "path" in f},
                             {("a.q", "g"), ("b.q", "f")})
            self.assertEqual(result["frames"][result["paths"][0]["frames"][-1]]["status"], "function text unverified")

    def test_matching_file_aliases_count_once_per_snapshot(self):
        doc = deepcopy(self.raw)
        spin = next(f for f in doc["samples"][0]["frames"] if f["name"] == ".sample.spin")
        alias = dict(spin, file="renamed-source-on-host")
        doc["sources"].append(dict(doc["sources"][0], file=alias["file"]))
        doc.update(requested=1, samples=[dict(seq=1, frames=[spin,alias,spin])])
        model = build_stack_report(doc, self.snap)
        self.assertEqual(len(model["frames"]), 2)
        profile, = as_profile_capture(model)["profiles"]
        self.assertEqual((profile["count"], profile["samples_taken"]), (1,1))

    def test_raw_frame_text_verification_and_capture_validation(self):
        doc = deepcopy(self.raw)
        spin = next(f for f in doc["samples"][0]["frames"] if f["name"] == ".sample.spin")
        body = self.snap.definitions["worker.q",".sample.spin"]["source"].split(":",1)[1]
        self.assertEqual(spin["text_sha256"],sha256(body.encode()).hexdigest())
        spin.pop("text_sha256")
        spin["text"] = body
        doc.update(requested=1,samples=[dict(seq=1,frames=[spin])])
        self.assertEqual(build_stack_report(doc,self.snap)["frames"][0]["status"],"matched literal q function")
        for patch in ({"revision":"f"*40}, {"interval_ns":True}, {"requested":50001},
                      {"samples":[dict(seq=1,frames=[]), dict(seq=1,frames=[])], "requested":2},
                      {"samples":[dict(seq=1,frames=[] ,error="failed")]}, {"samples":[dict(seq=2,frames=[])]},
                      {"samples":[dict(seq=1,frames=[{}])]}, {"samples":[dict(seq=1,frames=[spin]*257)]},
                      {"sources":[dict(doc["sources"][0],path="../worker.q")]},
                      {"sources":doc["sources"]*2}, {"samples":[dict(seq=1,frames=[dict(spin,text_sha256="f"*64)])]}):
            with self.subTest(keys=list(patch)), self.assertRaises(AtlasError):
                build_stack_report(dict(doc,**patch),self.snap)

    def test_bundle_groups_distinct_runs_and_protects_inputs(self):
        raw = EXAMPLE / "recorded/native.json"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bundle"
            case = ["bundle", "--repo", str(self.repo), "--base", self.revision, "--head", self.revision,
                    "--out", str(out), "--stack-samples", str(raw)]
            with redirect_stdout(StringIO()):
                self.assertEqual(main(case), 0)
            report = json.loads((out / "data/stacks-1.json").read_bytes())
            self.assertEqual(report["observed"], 10)
            self.assertIn('source.html#side=head', (out / "stacks-1.html").read_text())
            self.assertIn("stacks-1.html", (out / "index.html").read_text())
            raw_digest = sha256(raw.read_bytes()).hexdigest()
            for extras, expected in [(["--stack-samples", str(raw)], "distinct run"),
                                     (["--cache", str(raw)], "separate paths"),
                                     (["--out", str(raw)], "separate paths")]:
                with redirect_stderr(StringIO()) as stderr:
                    self.assertNotEqual(main(case + extras), 0)
                self.assertIn(expected, stderr.getvalue())
            self.assertEqual(sha256(raw.read_bytes()).hexdigest(), raw_digest)

    def test_cli_exports_regular_profile_input_without_inventing_timing(self):
        profile = self.root / "profile.json"
        with redirect_stdout(StringIO()) as stdout:
            code = main(["stack-samples",str(EXAMPLE / "recorded/native.json"),"--repo",str(self.repo),
                         "--format","json","--trace-output",str(profile)])
        self.assertEqual(code, 0)
        report = json.loads(stdout.getvalue())
        trace = json.loads(profile.read_bytes())
        self.assertTrue(all(r["method"] == "stack-samples" for r in trace["profiles"]))
        self.assertNotIn("duration_ns", profile.read_text())
        trace["run_id"] = "test-format-roundtrip-only"
        other = self.root / "second.json"
        other.write_text(json.dumps(trace))
        paired = build_profile_report(self.repo,self.revision,self.revision,self.repo / "worker.q",
                                      [profile],[other],indexed=(self.snap,self.snap))
        self.assertEqual(len(paired["sites"]), 3)
        self.assertEqual(report["revision"], self.revision)
