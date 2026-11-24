import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from atlas.evidence_store import open_store, store_snapshots, evidence_document
from atlas.explore import build_explorer, tour_document
from atlas.explorer_view import render_explorer
from atlas.guide_changes import changes
from atlas.repository import AtlasError
from atlas.workspace import snapshots


class WalkthroughSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.repo = Path(cls.tmp.name) / "demo"
        git = fixture_git(cls.repo)
        site = dict(kind="write-table-by-name", target=".feed.positions")
        step = dict(path="book.q", symbol=".desk.close", description="Read the write to the live book.", site=site)
        guide = dict(schema_version=1, tours={"A":dict(steps=[step]), "B":dict(steps=[
            dict(path="book.q", symbol=".desk.close", description="Inspect the close function.")])})
        (cls.repo / ".qatlas.json").write_text(json.dumps(guide))
        prefix = ".desk.close:{[]\n"
        body = " update mark:2*px from `.feed.positions;"
        def commit(text, subject):
            (cls.repo / "book.q").write_text(prefix + text + "\n 1}\n")
            git("add", ".")
            git("commit", "-qm", subject)
            return git("rev-parse", "HEAD")
        base = commit(body, "base")
        moved = commit(" / note\n" + body, "move site")
        many = commit(body + "\n" + body, "two writes")
        missing = commit(" update mark:px from .feed.positions;", "value instead of symbol")
        same_line = commit(' "£";' + body + body, "two writes on a UTF-8 line")
        cls.base, cls.moved, cls.many, cls.missing, cls.same_line = snapshots(cls.repo, [base, moved, many, missing, same_line])

    def test_lines_move_but_source_meaning_stays_and_export_pins_the_commit(self):
        model = build_explorer(self.moved)
        step = model["tours"][0]["steps"][0]
        self.assertEqual((step["line"], step["anchor_status"]), (3, "source located"))
        self.assertEqual(step["candidates"], [dict(line=3, column=24)])
        self.assertEqual(changes(self.base, self.moved), [])
        doc = tour_document(model, "A")
        self.assertEqual((doc["ref"], doc["steps"][0]["line"]), (self.moved.revision, 3))

    def test_multiple_or_missing_expression_keeps_the_function_inspectable(self):
        for snap, status, count in [(self.many, "multiple matching expressions", 2), (self.missing, "expression missing", 0)]:
            with self.subTest(status=status):
                model = build_explorer(snap)
                step = model["tours"][0]["steps"][0]
                self.assertIsNotNone(step["function"])
                self.assertIsNone(step["line"])
                self.assertEqual((step["anchor_status"], len(step["candidates"])), (status, count))
                with self.assertRaisesRegex(AtlasError, "unresolved source anchors"):
                    tour_document(model, "A")
                row = next(x for x in changes(self.base, snap) if x["name"] == "A")
                self.assertEqual((row["reason"], row["head"]["status"]), ("check source anchor", status))

    def test_index_retains_both_declared_step_and_source_and_withholds_ambiguous_link(self):
        store = Path(self.tmp.name) / "tours.sqlite"
        with open_store(store, create=True, write=True) as db:
            store_snapshots(db, "desk", [self.moved, self.many])
        with open_store(store) as db:
            moved = evidence_document(db, "desk", self.moved.revision, "A")
            many = evidence_document(db, "desk", self.many.revision, "A")
            reverse = evidence_document(db, "desk", self.moved.revision, ".desk.close")
        declared, source = moved["sites"]["rows"]
        self.assertEqual((declared["basis"], declared["blob"], declared["detail"]["pointer"]),
                         ("declared", self.moved.manifest_blob, "/tours/A/steps/0"))
        self.assertEqual((source["basis"], source["line"], source["column"], source["blob"]),
                         ("source", 3, 24, self.moved.blobs["book.q"]))
        self.assertIn("update mark:2*px", source["excerpt"])
        relation, = moved["relationships"]["rows"]
        self.assertEqual((relation["basis"], relation["target"], relation["site_id"]),
                         ("declared", ".desk.close", source["site_id"]))
        self.assertIn(relation, reverse["relationships"]["rows"])
        stale, = many["sites"]["rows"]
        self.assertEqual(stale["detail"]["status"], "multiple matching expressions")
        self.assertEqual(len(stale["detail"]["candidates"]), 2)
        self.assertEqual(many["relationships"]["total"], 0)

    def test_two_utf8_byte_columns_on_one_line_remain_distinct(self):
        step = build_explorer(self.same_line)["tours"][0]["steps"][0]
        self.assertIsNone(step["line"])
        self.assertEqual(len(step["candidates"]), 2)
        raw = self.same_line.source_lines["book.q"][1].encode("utf-8")
        for site in step["candidates"]:
            self.assertEqual(site["line"], 2)
            self.assertTrue(raw[site["column"]-1:].startswith(b"`.feed.positions"))

    def test_bundle_writes_each_resolved_tour_and_offers_other_report_types(self):
        exe = Path(__file__).resolve().parents[1] / "qatlas"
        dest = Path(self.tmp.name) / "bundle"
        subprocess.run([str(exe), "bundle", "--repo", self.repo, "--base", self.base.revision,
                        "--head", self.moved.revision, "--out", dest], check=True, capture_output=True)
        project = json.loads((dest/"data/system.json").read_bytes())
        for item, name in zip(project["tours"], ["walkthrough.tour", "walkthrough-2.tour"]):
            self.assertEqual(item["export_file"], name)
            self.assertEqual(json.loads((dest/name).read_bytes()), tour_document(project, item["title"]))
        project["related"] = [dict(title=n, href=n) for n in ["dispatch.html", "stacks-2.html", "../stacks-1.html"]]
        html = render_explorer(project)
        self.assertIn('href="dispatch.html"', html)
        self.assertIn('href="stacks-2.html"', html)
        self.assertNotIn('href="../stacks-1.html"', html)
