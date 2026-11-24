from pathlib import Path
import unittest

from atlas.analyze import analyze_file
from atlas.lineage_walk import endpoints
from atlas.openlineage import _event
from atlas.query_compare import identity
from atlas.workspace import grammar

FIXTURE = Path(__file__).resolve().parents[1]/"examples"/"acceptance_joins"/"queries.q"


class JoinFieldsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = grammar()
        cls.lib = g.__enter__()
        cls.addClassCleanup(g.__exit__, None, None, None)
        cls.defs = cls.parse(FIXTURE.read_bytes())

    @classmethod
    def parse(cls, raw):
        result = analyze_file(raw, cls.lib)
        assert not result["withheld"],result["diagnostics"]
        return {d["name"]:d for d in result["definitions"]}

    def test_invalid_equi_literal_is_not_a_successful_read_or_export(self):
        d = self.defs['.j.equiNamed']
        op, = d['lineage']
        self.assertEqual(op['destination']['kind'], 'invalid-result')
        self.assertEqual(op['effect'], 'invalid-join-input')
        self.assertFalse(op['columns'])
        self.assertNotIn('declared_join_fields',op)
        self.assertEqual(list(endpoints(op)), [])
        event, note = _event(op,'scope',{},'2000-01-01T00:00:00Z')
        self.assertIsNone(event)
        self.assertIn('type error',' '.join(note['limitations']))
        self.assertEqual(d['facts'][0]['kind'],'q-join-application')
        for name in ('.j.asofNamed','.j.leftNamed'):
            self.assertEqual([f["target"] for f in self.defs[name]["facts"] if f["kind"]=="version-dependent-join-write"],[".j.left"])
        for name in ('.j.asofValue','.j.equiNamed','.j.asofPartial','.j.leftDynamic'):
            self.assertFalse(any(f["kind"]=="version-dependent-join-write" for f in self.defs[name]["facts"]))
        rhs = self.parse(b'f:{[] ej[`id;l;`.r]}\n')['f']['lineage'][0]
        self.assertEqual(rhs['effect'],'invalid-join-input')
        projected = self.defs['.j.asofPartial']
        self.assertFalse(projected["lineage"])
        self.assertTrue(any(f["kind"]=="projection-candidate" for f in projected["facts"]))
        short = self.parse(b'f:{[]aj[`id`ts;l]}\n')["f"]
        self.assertFalse(short["lineage"])
        self.assertTrue(any(f["kind"]=="projection-candidate" for f in short["facts"]))

    def test_nested_join_prefers_sourced_candidates_and_walk_preserves_conditions(self):
        outer, op = self.defs['.j.joinFilter']['lineage']
        model = op['declared_join_fields']
        self.assertEqual(model['keys'],['id'])
        self.assertEqual([s['line'] for s in model['declarations']],[2,3])
        value, predicate = outer['columns']
        groups = {g['field']:g['origins'] for g in value['join_field_candidates']}
        self.assertEqual([x['table'] for x in groups['px']],['.j.keyed','.j.left'])
        self.assertEqual([x['table'] for x in groups['lots']],['.j.left'])
        self.assertEqual(predicate['join_field_candidates'][0]['origins'],groups['px'])
        self.assertEqual(value['inputs'],[])
        trail = list(endpoints(outer))
        self.assertIn((('dataset','.j.keyed','px'),('function-return','.j.joinFilter','cost'),
                       'value via declared join candidate · matching right row'),trail)
        self.assertTrue(all('candidate' in role for _,_,role in trail))

    def test_time_match_and_fill_behaviour_preserve_native_cases(self):
        normal = self.defs['.j.asofValue']['lineage'][0]
        actual = self.defs['.j.asofActual']['lineage'][0]
        self.assertEqual([c['comparison'] for c in normal['columns']],['equality','as-of'])
        self.assertIn('boundary time from the left',normal['columns'][-1]['result_time'])
        self.assertIn('original left time without a match',actual['columns'][-1]['result_time'])
        fields = actual['declared_join_fields']['fields']
        self.assertEqual([s['side'] for s in next(f for f in fields if f['field']=='ts')['origins']],['right','left'])
        filled = self.defs['.j.fillRight']['lineage'][0]
        px = next(f for f in filled['declared_join_fields']['fields'] if f['field']=='px')
        self.assertIn('null right value',px['origins'][1]['when'])

    def test_changed_input_schema_competing_declarations_and_local_names(self):
        base = FIXTURE.read_bytes()
        first = self.defs['.j.joinFilter']['lineage'][0]
        p = self.parse(base.replace(b'px:enlist 80',b'amount:enlist 80'))
        after = p['.j.joinFilter']['lineage'][0]
        self.assertNotEqual(identity(dict(first,processes=[])),identity(dict(after,processes=[])))
        duplicate = self.parse(base + b'\n.j.keyed:([id:enlist 3]x:enlist 4)\n')
        self.assertNotIn('declared_join_fields',duplicate['.j.leftValue']['lineage'][0])
        dynamic = self.defs['.j.asofDynamic']['lineage'][0]
        self.assertNotIn('declared_join_fields', dynamic)
        expr = self.parse(b'f:{[x;y]ej[`id;`id`x xcol x;`id xcol y]}\n')['f']['lineage'][0]
        self.assertEqual([s['reshape']['input']['kind'] for s in expr['inputs']],['argument-or-local']*2)

    def test_wide_source_shape_is_bounded_and_prioritizes_queried_field(self):
        fields = ';'.join(f'f{i}:enlist {i}' for i in range(160))
        source = f'.a:([]id:enlist 1;{fields})\n.b:([id:enlist 1]q:enlist 2)\n.f:{{[]select f159 from (.a lj .b)}}\n'
        outer, joined = self.parse(source.encode())['.f']['lineage']
        model = joined['declared_join_fields']
        self.assertEqual(len(model['fields']),128)
        self.assertEqual(model['omitted_fields'],34)
        self.assertEqual(outer['columns'][0]['join_field_candidates'][0]['field'],'f159')
