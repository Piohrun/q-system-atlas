"""Exercise the export with actual q source, including its deliberate omissions."""
from argparse import ArgumentParser
from base64 import urlsafe_b64decode
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from atlas.analyze import analyze_file
from atlas.index import Snapshot
from atlas.lineage import collect_lineage
from atlas.openlineage import add_commands, build_export, events_jsonl
from atlas.repository import AtlasError
from atlas.workspace import grammar

FIXTURE = Path(__file__).resolve().parents[1] / "examples/openlineage/flows.q"
STAMP = "2000-01-01T00:00:00Z"
NAMESPACE = "urn:example:q-atlas:test"


class OpenLineageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiled = grammar()
        cls.lib = compiled.__enter__()
        cls.addClassCleanup(compiled.__exit__, None, None, None)

    def collect(self, source, process_names=()):
        snap = Snapshot("a" * 40, config={"processes": {name: ["*.q"] for name in process_names}},
                        analyzer={"atlas_version": "test"})
        parse = analyze_file(source.encode(), self.lib)
        self.assertFalse(parse["withheld"], parse["diagnostics"])
        path = "q/flow.q"
        snap.top_level[path] = parse["top_level"]
        for d in parse["definitions"]:
            snap.definitions[path, d["name"]] = dict(d, path=path, processes=list(process_names))
        return collect_lineage(snap)

    def build(self, source, process_names=()):
        return build_export(self.collect(source, process_names), NAMESPACE, STAMP)

    def test_static_qsql_join_mutation_and_skipped_dynamic_query(self):
        result = self.build(FIXTURE.read_text())
        events, report = result["events"], result["coverage"]
        self.assertEqual((4, 3, 1), (report["scoped_sites"], report["events"], report["omitted_sites"]))
        static_select, join, mut = events
        out, = static_select["outputs"]
        self.assertEqual(out["name"], ".risk.exposures")
        facet = out["facets"]["columnLineage"]
        self.assertEqual({k: [i["field"] for i in v["inputFields"]] for k, v in facet["fields"].items()},
                         {"gross": ["px", "size"], "desk": ["desk"]})
        self.assertEqual([(i["field"], i["transformations"][0]["subtype"]) for i in facet["dataset"]],
                         [("active", "FILTER"), ("desk", "GROUP_BY")])
        self.assertTrue(all(i["transformations"][0]["type"] == "DIRECT"
                            for v in facet["fields"].values() for i in v["inputFields"]))
        self.assertTrue(all(i["transformations"][0]["type"] == "INDIRECT" for i in facet["dataset"]))
        joined = join["outputs"][0]["facets"]["columnLineage"]
        self.assertEqual(joined["fields"], {})
        self.assertEqual([(i["name"], i["field"], i["transformations"][0]["subtype"]) for i in joined["dataset"]],
                         [(".feed.trade", "sym", "JOIN"), (".ref.limits", "sym", "JOIN")])
        self.assertEqual(mut["inputs"][0]["name"], mut["outputs"][0]["name"])
        self.assertEqual(set(mut["outputs"][0]["facets"]["columnLineage"]["fields"]), {"gross"})
        provenance = json.loads(static_select["job"]["facets"]["documentation"]["description"])
        self.assertEqual([provenance[k] for k in ("basis", "revision", "path", "line", "scope_kind")],
                         ["q static analysis", "a" * 40, "q/flow.q", 4, "file"])
        self.assertNotIn("run", static_select)
        self.assertNotIn("eventType", static_select)
        skipped, = [site for site in report["issues"] if not site["emitted"]]
        self.assertEqual(skipped["line"], 7)
        self.assertIn("Unresolved functional value dictionary: p", skipped["reasons"])

    def test_namespaces_are_revision_and_process_specific(self):
        data = self.collect(".book.mark:select px from .feed.trade", ["r/d", "r%2Fd"])
        scopes = lambda d: [e["job"]["namespace"] for e in d["events"]]
        results = build_export(data, NAMESPACE, STAMP)
        self.assertEqual(scopes(results), [NAMESPACE + "/git/" + "a" * 40 + "/process/r%252Fd",
                                          NAMESPACE + "/git/" + "a" * 40 + "/process/r%2Fd"])
        for e in results["events"]:
            field, = e["outputs"][0]["facets"]["columnLineage"]["fields"]["px"]["inputFields"]
            self.assertEqual({field["namespace"], e["outputs"][0]["namespace"], e["inputs"][0]["namespace"]},
                             {e["job"]["namespace"]})
        changed = build_export(dict(data, revision="b" * 40), NAMESPACE, STAMP)
        self.assertTrue(set(scopes(changed)).isdisjoint(scopes(results)))
        self.assertEqual(build_export(data, NAMESPACE, STAMP), results)
        self.assertEqual(results["coverage"]["jsonl_sha256"], sha256(events_jsonl(results["events"]).encode()).hexdigest())

    def test_no_implicit_output_columns_or_payload_schemas(self):
        source = '''.f:{[] select px from .feed.trade}
.a:exec px from .feed.trade
.b:?[.feed.trade;();0b;`px]
.unknown:{[] select px from `trade}
.implicit:select from .feed.trade
.mark:{[px] .mapped:select amount:px,size from .feed.trade}
.j:aj[`sym`time;`.feed.trade;.feed.quote]
.add:{[] `.feed.trade insert .payload}
.drop:{[] delete secret from `.feed.trade}'''
        result = self.build(source)
        by_line = {json.loads(e["job"]["facets"]["documentation"]["description"])["line"]: e for e in result["events"]}
        self.assertEqual([by_line[n]["outputs"] for n in (1, 2, 3, 7)], [[], [], [], []])
        self.assertNotIn(4, by_line)
        self.assertNotIn("facets", by_line[5]["outputs"][0])
        fields = by_line[6]["outputs"][0]["facets"]["columnLineage"]["fields"]
        self.assertEqual(set(fields), {"size"})
        self.assertEqual([d["name"] for d in by_line[8]["inputs"]], [".feed.trade"])
        self.assertNotIn("facets", by_line[9]["outputs"][0])

    def test_match_is_unambiguous_and_failures_are_reported(self):
        data = self.collect(".joined:ej[`sym;.book;.book.quote]")
        op, = data["operations"]
        self.assertTrue(op["columns"])
        result = build_export(data, NAMESPACE, STAMP)
        out, = result["events"][0]["outputs"]
        self.assertEqual([i["name"] for i in out["facets"]["columnLineage"]["dataset"]], [".book"])
        self.assertIn("Unable to attribute input field .book.quote.sym to one named input.",
                      result["coverage"]["issues"][0]["reasons"])
        data["diagnostics"] = [{"path": "q/flow.q", "line": 1, "message": "example"}]
        self.assertEqual(build_export(data, NAMESPACE, STAMP, path="q/flow.q")["coverage"]["diagnostics"], data["diagnostics"])
        self.assertEqual(build_export(data, NAMESPACE, STAMP, path="other.q")["coverage"]["diagnostics"], [])

    def test_base64url_scopes_are_reversible_and_preserve_citations(self):
        labels = [
            "src/flows.q",
            "src_2Fflows.q",
            "src%2Fflows.q",
            "e\u0301",
            "é",
            "desk london",
            "捌/α#1",
            "x:y@+;=",
            "x/../y",
        ]
        data = self.collect(".out:select px from .feed.trade", labels)
        previous = build_export(data, NAMESPACE, STAMP)
        current = build_export(data, NAMESPACE, STAMP, scope_encoding="base64url")
        restored = []
        for e in current["events"]:
            namespace = e["job"]["namespace"]
            token = namespace.split("/base64url/")[1]
            self.assertRegex(token, r"^[a-zA-Z0-9_-]+$")
            original = urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8")
            restored.append(original)
            docs = json.loads(e["job"]["facets"]["documentation"]["description"])
            self.assertEqual(
                (docs["scope"], docs["path"], docs["line"], docs["scope_encoding"]),
                (original, "q/flow.q", 1, "base64url"),
            )
            facet = e["outputs"][0]["facets"]["columnLineage"]["fields"]["px"]["inputFields"][0]
            self.assertEqual({d["namespace"] for d in [*e["inputs"], *e["outputs"], facet]}, {namespace})
        self.assertEqual(sorted(restored), sorted(labels))
        self.assertFalse(
            {e["job"]["namespace"] for e in previous["events"]}
            & {e["job"]["namespace"] for e in current["events"]}
        )
        self.assertEqual(current, build_export(data, NAMESPACE, STAMP, scope_encoding="base64url"))
        for prefix in ("urn:project%2Fname", "https://example.invalid/a;=", "urn:too" + "x" * 1000):
            with self.subTest(prefix=prefix), self.assertRaises(AtlasError):
                build_export(data, prefix, STAMP, scope_encoding="base64url")
        with self.assertRaisesRegex(AtlasError, "1024"):
            build_export(
                self.collect(".out:select px from .feed.trade", ["界" * 300]),
                NAMESPACE,
                STAMP,
                scope_encoding="base64url",
            )

    def test_base64url_namespace_length_boundary(self):
        data = self.collect(".out:select px from .feed.trade", ["é"])
        scope = build_export(data, NAMESPACE, STAMP, scope_encoding="base64url")["events"][0]["job"][
            "namespace"
        ]
        prefix = NAMESPACE + "p" * (1024 - len(scope))
        result = build_export(data, prefix, STAMP, scope_encoding="base64url")
        self.assertEqual(len(result["events"][0]["job"]["namespace"]), 1024)
        with self.assertRaisesRegex(AtlasError, "1024"):
            build_export(data, prefix + "p", STAMP, scope_encoding="base64url")
        data["operations"][0]["processes"] = ["bad" + chr(0xD800)]
        with self.assertRaisesRegex(AtlasError, "Unicode"):
            build_export(data, NAMESPACE, STAMP, scope_encoding="base64url")

    def test_bounds_and_event_metadata(self):
        data = self.collect(".out:select px from .feed.trade", ["a", "b"])
        with self.assertRaisesRegex(AtlasError, "exceeds 1"):
            build_export(data, NAMESPACE, STAMP, max_events=1)
        for invalid in (0, -1, True, "10", 100001):
            with self.subTest(invalid=invalid), self.assertRaises(AtlasError):
                build_export(data, NAMESPACE, STAMP, max_events=invalid)
        for stamp in ("2000-02-31T00:00:00Z", "2000-01-01T00:00:00+01:60", "2000-01-01", "2000-01-01T00:00:00"):
            with self.subTest(stamp=stamp), self.assertRaises(AtlasError):
                build_export(data, NAMESPACE, stamp)
        for invalid in ("project", NAMESPACE + "?x", NAMESPACE + "#test", NAMESPACE + "/%ZZ", NAMESPACE + "/<q>", "a: "):
            with self.subTest(namespace=invalid), self.assertRaises(AtlasError):
                build_export(data, invalid, STAMP)

    def test_cli_exports_one_pinned_git_blob_and_preserves_previous_outputs_on_bad_input(self):
        cli = ArgumentParser()
        add_commands(cli.add_subparsers(required=True))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                return subprocess.check_output(["git", "-C", root, *args], text=True).strip()
            git("init", "-q")
            file = root / "flows.q"
            file.write_bytes(FIXTURE.read_bytes())
            git("add", file.name)
            git("-c", "user.name=Atlas", "-c", "user.email=atlas@example.invalid", "-c", "commit.gpgsign=false",
                "commit", "-qm", "synthetic")
            file.write_text(".uncommitted:select from .secret")
            ev, log = root / "events.jsonl", root / "report.json"
            args = cli.parse_args(["openlineage", "--repo", str(root), "--namespace", NAMESPACE, "--event-time", STAMP,
                                   "--path", file.name, "--output", str(ev), "--report", str(log)])
            args.cache = root / "cache.sqlite"
            with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
                args.action(args)
            encoded = ev.read_bytes()
            report = json.loads(log.read_bytes())
            self.assertEqual((report["events"], report["revision"], report["jsonl_sha256"]),
                             (3, git("rev-parse", "HEAD"), sha256(encoded).hexdigest()))
            self.assertNotIn(b".uncommitted", encoded)
            for patch in ({"path": "absent.q"}, {"report":ev}, {"cache":ev}, {"max_events":1}, {"report":root}):
                invalid = deepcopy(args)
                for k, value in patch.items():
                    setattr(invalid, k, value)
                with self.subTest(patch=patch), self.assertRaises(AtlasError):
                    invalid.action(invalid)
            self.assertEqual(ev.read_bytes(), encoded)
            self.assertEqual(json.loads(log.read_bytes()), report)
