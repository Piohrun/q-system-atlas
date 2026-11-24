import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from atlas.deployment import build_deployment, render_deployment_document
from atlas.lineage import collect_lineage, render_lineage_document
from atlas.render import effect_label
from atlas.review import difference
from atlas.workspace import snapshot


FIXTURE = Path(__file__).resolve().parents[1] / 'examples/disk_storage/sites.q'


class DiskStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        repo = Path(scratch.name)/'repo'
        git = fixture_git(repo)
        (repo/'writer.q').write_bytes(FIXTURE.read_bytes())
        (repo/'timed.q').write_bytes(FIXTURE.with_name('timed.q').read_bytes())
        (repo/'reader.q').write_text('diskRead:{[] get `:book};\nboot:get `:startup;\nfuture::get `:lazy\nif[0b;get `:never];\nabsRead:{[] get `:/mounted/book};\n')
        (repo/'.qatlas.json').write_text(json.dumps(dict(schema_version=1, processes={'writer':['writer.q'],'reader':['reader.q']},
             deployment={'tables':{'reader':{'book':{'storage':'book'}},'writer':{'book':{'storage':'a different volume'}}}})))
        git('add','.')
        git('commit','-qm','storage fixture')
        cls.snap = snapshot(repo,'HEAD')

    def test_table_literal_file_write_is_conditional_and_ordinary_objects_are_visible(self):
        result = collect_lineage(self.snap)
        sites = {s['function']:s for s in result['file_sites']}
        one = sites['.disk.flat']
        self.assertEqual((one['operation'],one['input_form'],one['expression'],one['literal_path']),('set','table literal','`:book','book'))
        self.assertEqual((one['path'],one['line'],one['column'],one['source'][one['column']-1:one['end_column']-1]),('writer.q',2,16,'`:book'))
        self.assertIn('serialize',one['layout_hint'])
        self.assertIn('splayed',sites['.disk.splay']['layout_hint'])
        self.assertNotIn('layout_hint',sites['.disk.loadTree'])
        self.assertEqual(sites['.disk.insertTree']['literal_path'],'tree')
        self.assertEqual(sites['.disk.appendTree']['literal_path'],'tree/')
        self.assertEqual(sites['.disk.lines']['raw_form'],'text lines')
        self.assertEqual(sites['.disk.rawBytes']['raw_form'],'binary output')
        self.assertEqual(sites['.disk.scalar']['input_form'],'other expression')
        self.assertEqual(sites['.disk.keyed']['input_form'],'table literal')
        computed = sites['.disk.computed']
        self.assertEqual((computed['literal_path'],computed['address'],computed['expression']),(None,'computed','hsym p'))
        self.assertEqual(sites['absRead']['address'],'absolute')
        self.assertFalse({'.disk.named','.disk.byValue','.disk.viaArgument','.disk.projection'} & sites.keys())
        self.assertFalse(any(s['literal_path'] in {'never','skipped'} for s in sites.values()))
        self.assertEqual(sites['future']['phase'],'view evaluation')
        self.assertEqual({s['phase'] for s in result['file_sites'] if s['function']=='<top level>'},
                         {'script load','timed script expression'})
        timed, = [s for s in result['file_sites'] if s['path']=='timed.q']
        self.assertEqual((timed['operation'],timed['literal_path'],timed['line'],timed['timing']['repetition_expression']),
                         ('upsert','daily/',3,'n'))
        rows = {row['function']:row for row in result['operations']}
        self.assertEqual(rows['.disk.insert']['destination'],{'kind':'file-handle','name':'`:book'})
        self.assertEqual(rows['.disk.insert']['effect'],'file-write-candidate')
        self.assertEqual(rows['.disk.named']['effect'],'named-write')
        self.assertEqual(rows['.disk.byValue']['effect'],'binding-dependent')
        self.assertIn('file handle',' '.join(rows['.disk.byValue']['unknown']))
        self.assertEqual(sites['.disk.query']['operation'],'select')
        self.assertEqual(sites['.disk.prices']['operation'],'exec')
        self.assertEqual(sites['.disk.functional']['operation'],'functional ?')
        self.assertEqual(sites['.disk.queryGet']['operation'],'get')
        self.assertEqual(rows['.disk.query']['columns'][0]['candidate_fields'],['v'])
        self.assertFalse(rows['.disk.query']['columns'][0]['inputs'])
        for fn in ('.disk.directUpdate','.disk.directDelete','.disk.functionalUpdate'):
            self.assertEqual(rows[fn]['effect'],'unverified-file-query-write')
            self.assertEqual(sites[fn]['access'],'unverified query write')

    def test_file_spelling_is_searchable_without_linking_processes_or_declared_storage(self):
        selected = collect_lineage(self.snap,'`:book','upstream')
        self.assertEqual({p for s in selected['file_sites'] for p in s['processes']},{'writer','reader'})
        self.assertFalse(selected['trace']['hops'])
        self.assertTrue(all(s['expression']=='`:book' for s in selected['file_sites']))
        self.assertIn('File access in source',render_lineage_document(selected))
        self.assertIn('writer.q:2:16',render_lineage_document(selected))
        deployment = build_deployment(self.snap,process='reader')
        self.assertTrue(all(s['processes']==['reader'] for s in deployment['file_sites']))
        self.assertIn('reader.q:1:',render_deployment_document(deployment))
        self.assertFalse(deployment['declarations'][0]['source_sites'])
        self.assertFalse(build_deployment(self.snap,storage='book')['file_sites'])

    def test_review_preserves_operation_changes_but_ignores_shifted_source_coordinates(self):
        def fact(owner):
            return self.snap.definitions[('writer.q', owner)]['facts'][0]
        before, after = fact('.disk.raw'), fact('.disk.lines')
        same_path_read = dict(after, file_operand=dict(after['file_operand'], operation='read1'))
        self.assertEqual(difference([after], [same_path_read]), [after])
        self.assertIn('read0', effect_label(after))
        self.assertIn('0:', effect_label(before))
        self.assertFalse(difference([after], [dict(after, line=after['line']+10)]))
