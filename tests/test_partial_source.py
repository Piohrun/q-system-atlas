import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from atlas.evidence_store import evidence_document, open_store, store_snapshots
from atlas.explore import build_explorer
from atlas.gaps import inventory as gaps
from atlas.index import source_coverage
from atlas.lineage import collect_lineage
from atlas.render import render_html, render_text
from atlas.review import compare
from atlas.schema_analysis import inventory as schema
from atlas.script_text import read_q_text
from atlas.source_browser import available_link, bundle_citations, search, source_model
from atlas.workspace import snapshots


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class PrefixTextTests(unittest.TestCase):
    def test_requires_proven_column_zero_q_script_end_before_first_invalid_byte(self):
        footer = b'\xffnot text\n'
        for before in (b'', b' \\\n', b'/\nblock\n\\\n', b'/\n\\\n/\n',
                       b'f:{[x]\n \\\n', b'f:{[x]\n\\\n', b'f:(x]\n\\\n', b'a:0\rb:1\n\\\n',
                       b'q:"open\n\\\n', b'#!something\n\\\n', b'p)tab()\n\\\n',
                       b' p)tab()\n\\\n', b'\\!echo 0\n\\\n', b'f:x\\\n\\\n',
                       b'f:{x+1}\n\\ / not a standalone delimiter\n',
                       b'\xff\n\\\n', b'\\', b'\\\t'):
            with self.subTest(before=before):
                self.assertEqual(read_q_text(before + footer), (None, None))
        self.assertEqual(read_q_text(b'\\\n\xff\0'), (None, None))
        for line in (b'\\\n', b'\\  \n', b'\\\t\r\n'):
            before = b'/\nblock "\n\\\n' + b'f:{"[x\\\"/"}  / dangling { ignored\n' + line
            s, meta = read_q_text(before + footer)
            self.assertEqual(s.encode(), before)
            self.assertEqual((meta['parsed_bytes'], meta['raw_bytes'], meta['terminator_line']),
                             (len(before), len(before + footer), 5))
        s, meta = read_q_text(b'\\\nall UTF-8\n')
        self.assertEqual(s, '\\\nall UTF-8\n')
        self.assertIsNone(meta)


class PrefixIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name, 'repo')
        git = fixture_git(cls.repo)
        cls.prefix = '/ € NEEDLE\r\n/\r\nignored }\r\n\\\r\n.f:{value x}\r\n\\\r\n'.encode()
        (cls.repo / '.qatlas.json').write_text(json.dumps({"schema_version":1, "processes":{"Reader":["script.q"]},
            "load_contexts":{"Reader":{"entrypoint":"script.q"}}}))
        cls.raw = cls.prefix + b'FOOTER_NEEDLE\xb7\n.ghost:{x}\n'
        (cls.repo / 'script.q').write_bytes(cls.prefix + b'OLD\xb7\n')
        (cls.repo / 'cleanup.q').write_bytes(cls.raw)
        (cls.repo / 'broken.q').write_bytes(b'/\ncomment\n\\\nstill\xb7 live\n')
        (cls.repo / 'other.q').write_bytes(b'.g:{2*x}\n')
        (cls.repo / 'recovered.q').write_bytes(b'}\n\\\n\xff')
        (cls.repo / 'bad-query.q').write_bytes(b'.x:select from\n\\\n\xff')
        (cls.repo / 'nul.q').write_bytes(b'\\\n\x00\xff')
        (cls.repo / 'too-large.q').write_bytes(b'\\\n\xff' + b'A' * (4 *1024 * 1024))
        (cls.repo / 'link.q').symlink_to('script.q')
        git('add', '.'); git('commit', '-qm', 'base')
        (cls.repo / 'script.q').write_bytes(cls.raw)
        (cls.repo / 'cleanup.q').write_bytes(cls.prefix + b'clean footer\n')
        git('add', '.'); git('commit', '-qm', 'head')
        cls.base, cls.head = snapshots(cls.repo, ['HEAD~', 'HEAD'], Path(tmp.name, 'cache.sqlite'))
        cls.model = source_model(cls.base, cls.head)

    def test_git_text_and_byte_ranges_preserve_utf8_crlf_and_raw_object(self):
        snap = self.head
        info = snap.partial_sources['script.q']
        self.assertEqual(info, dict(kind='terminated-script-prefix', oid=snap.blobs['script.q'], parsed_bytes=len(self.prefix), raw_bytes=len(self.raw),
            omitted_bytes=len(self.raw)-len(self.prefix), terminator_line=6, first_omitted_line=7,
            raw_sha256=digest(self.raw), parsed_sha256=digest(self.prefix)))
        self.assertEqual(snap.hashes['script.q'], digest(self.raw))
        self.assertEqual(subprocess.check_output(['git', '-C', self.repo, 'cat-file', 'blob', snap.blobs['script.q']]), self.raw)
        f = snap.definitions['script.q', '.f']
        self.assertEqual((f['line'], f['column'], f['source']), (5, 1, '.f:{value x}'))
        self.assertNotIn(('script.q', '.ghost'), snap.definitions)
        self.assertEqual(source_coverage(snap), dict(tracked=9, fully_indexed=2, prefix_indexed=1, withheld=6))
        self.assertIn("bad-query.q", snap.unavailable)
        self.assertIn("bad-query.q", snap.partial_sources)
        self.assertNotIn("bad-query.q", snap.unreadable)
        self.assertTrue(self.model["paths"]["bad-query.q"]["head"]["analysis_withheld"])
        self.assertEqual(set(snap.unreadable), {'broken.q', 'recovered.q', 'nul.q', 'too-large.q', 'link.q'})

    def test_search_partial_source_scope_and_browser_diff(self):
        hits = search(self.repo, 'HEAD', 'NEEDLE', path='script.q')
        self.assertEqual([(r['line'], r['column']) for r in hits['matches']], [(1, 7)])
        self.assertEqual(hits['partial_sources'][0]['raw_sha256'], digest(self.raw))
        self.assertEqual(search(self.repo, 'HEAD', 'FOOTER_NEEDLE')['matching_lines'], 0)
        record = self.model['paths']['script.q']
        self.assertEqual(record['edits'], [])
        displayed = self.model['blobs'][record['head']['oid']]
        self.assertIsNone(displayed['final_lf'])
        self.assertTrue(displayed['prefix_final_lf'])
        self.assertEqual(displayed['partial_source'], self.head.partial_sources['script.q'])
        self.assertIn('differ in the omitted footer', record['diff_note'])
        self.assertEqual(self.model['paths']['cleanup.q']['edits'], [])
        self.assertIn('comparison is unavailable', self.model['paths']['cleanup.q']['diff_note'])
        with bundle_citations(self.model):
            self.assertTrue(available_link('head', 'script.q', 6))
            self.assertIsNone(available_link('head', 'script.q', 7))

    def test_verified_capture_locations_use_full_digest_and_enforce_prefix_boundary(self):
        from atlas.repository import AtlasError
        from atlas.runtime import _location, _source_map
        doc = {"sources": [{"id":"script", "scope":"revision", "path":"script.q", "sha256":digest(self.raw)}]}
        source = _source_map(doc, self.head.revision, self.repo)
        self.assertEqual(source["script"]["partial_source"], self.head.partial_sources["script.q"])
        self.assertEqual(_location(dict(source="script", line=5), source)["line"], 5)
        with self.assertRaisesRegex(AtlasError, "remaining footer"):
            _location(dict(source="script", line=7), source)
        doc["sources"][0]["sha256"] = digest(self.prefix)
        with self.assertRaisesRegex(AtlasError, "digest disagrees"):
            _source_map(doc, self.head.revision, self.repo)

    def test_explorer_inventory_review_and_stored_sites(self):
        info = self.head.partial_sources['script.q']
        from atlas.load_context import context_diff, context_lines
        self.assertEqual(self.head.load_contexts["Reader"]["loads"][0]["partial_source"], info)
        self.assertIn("Partial source", "\n".join(context_lines(self.head.load_contexts)))
        self.assertEqual(context_diff(self.base.load_contexts, self.head.load_contexts), [])
        project = build_explorer(self.head)
        self.assertEqual(project['source_coverage']['prefix_indexed'], 1)
        self.assertEqual(next(s for s in project['scripts'] if s['path']=='script.q')['partial_source'], info)
        for inventory in (gaps(self.head), schema(self.head), collect_lineage(self.head)):
            self.assertEqual(inventory['partial_sources']['script.q'], info)
        review = compare(self.base, self.head, {"base": None, "head": None}, ({}, {}))
        self.assertEqual(review['partial_sources']['head']['script.q'], info)
        self.assertIn('indexed through the script terminator', render_text(review))
        self.assertIn('indexed through the script terminator', render_html(review))
        with TemporaryDirectory() as tmp, open_store(Path(tmp, 'index.sqlite'), write=True, create=True) as conn:
            store_snapshots(conn, 'example', [self.head])
            doc = evidence_document(conn, 'example', self.head.revision, 'script.q')
            stored = next(r for r in doc['files']['rows'] if r['path']=='script.q')
            self.assertEqual((stored['status'], stored['sha256'], stored['blob']),
                             ('indexed prefix', digest(self.raw), self.head.blobs['script.q']))
            site = next(r for r in doc['sites']['rows'] if r['rule']=='terminated script prefix')
            self.assertEqual((site['byte_start'], site['byte_end'], site['detail']), (0, len(self.prefix), info))
