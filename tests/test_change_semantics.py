"""Review the downstream consequences of ordinary q edits on immutable revision pairs."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.render import render_html, render_text
from atlas.brief import render_brief
from atlas.review import compare
from atlas.workspace import snapshots


class ChangeSemanticsTests(unittest.TestCase):
    def review(self, before, after):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                subprocess.run(["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                               check=True, capture_output=True)
            git("init", "-q", "--template=")
            for label, code in (("base", before), ("head", after)):
                (repo / "book.q").write_text(code + "\n")
                git("add", "book.q")
                git("commit", "-qm", label)
            a, b = snapshots(repo, ("HEAD~", "HEAD"))
            self.assertFalse(a.unavailable | b.unavailable)
            return b, compare(a, b, {"base": None, "head": None}, ({}, {}))

    def test_only_relevant_consumers_follow_a_rewritten_formula(self):
        old = ('.book.mark:{[] update mark:px*2,size:qty+1 from `.book.trade where active}\n'
               '.book.risk:{[] select gross:sum mark from .book.trade}\n'
               '.book.counts:{[] select n:sum size from .book.trade}')
        _, r = self.review(old, old.replace('px*2', 'px*3'))
        q, = r['query_changes']
        self.assertEqual(q['status'], 'changed')
        self.assertEqual(q['head'][0]['columns'][0]['expression'], 'px*3')
        for g in r['impact']['groups']:
            self.assertEqual([(w['field'], w['change']) for w in g['writes']], [('mark','query-changed')])
            self.assertEqual([c['name'] for c in g['consumers']], ['.book.risk'])
        for doc in (render_text(r), render_html(r)):
            self.assertIn('Revised write site', doc)
            self.assertIn('.book.risk', doc)
            self.assertIn('px*3', doc)

    def test_filter_change_affects_both_written_fields_and_layout_affects_neither(self):
        old = '.book.mark:{[] update mark:px*2,size:qty+1 from `.book.trade where qty>0}'
        _, r = self.review(old, old.replace('qty>0','qty>2'))
        self.assertEqual({w['field'] for w in r['impact']['groups'][0]['writes']}, {'mark','size'})
        _, layout = self.review(old, old.replace('px*2', 'px * 2'))
        self.assertFalse(layout['query_changes'])
        self.assertFalse(layout['impact']['groups'])

    def test_functional_qsql_and_multiple_unmatched_sites(self):
        fn = '.book.mark:{[] ![`.book.trade;();0b;(enlist `mark)!enlist (*;`px;2)]}'
        _, q = self.review(fn, fn.replace(';2)', ';3)'))
        self.assertEqual(q['impact']['groups'][0]['writes'][0]['change'], 'query-changed')
        old = '.book.edit:{[] update px:1 from `.book.trade;update px:2 from `.book.trade}'
        _, r = self.review(old, old.replace('px:1','px:3').replace('px:2','px:4'))
        self.assertEqual(r['query_changes'][0]['status'], 'multiple unmatched sites')
        self.assertTrue(all(w['change']=='unmatched-sites' for g in r['impact']['groups'] for w in g['writes']))

    def test_brief_shows_the_query_that_changed_and_handles_utf8_byte_columns(self):
        old = '.book.price:{[] note:"€";update mark:px*2 from `.book.t}\n.book.start:10'
        _, report = self.review(old, old.replace('px*2', 'px*3').replace('start:10', 'start:11'))
        operation = report["query_changes"][0]["head"][0]
        self.assertEqual(operation["source_excerpt"], "update mark:px*3 from `.book.t")
        self.assertFalse(operation["source_truncated"])
        summary = render_brief(report)
        for text in ("no run attached", "base update mark:px*2", "head update mark:px*3", "Top-level source"):
            self.assertIn(text, summary)
        self.assertIn('href="#query-changes"', render_html(report))
        self.assertIn('href="#startup"', render_html(report))
        limited = render_brief(report, limit=0)
        self.assertIn('1 more in the full review', limited)
        self.assertNotIn('mark:px*3', limited)

    def test_swapped_writes_surface_source_order_and_downstream_readers(self):
        a, b = "update px:2 from `.book.t", "update px:3 from `.book.t"
        make = lambda statements: ".book.set:{[]" + ";".join(statements) + ";0}\n.book.read:{[]select px from .book.t}"
        _, r = self.review(make([a, b]), make([b, a]))
        sequence, = r["query_changes"]
        self.assertEqual(sequence["status"], "write order changed")
        self.assertEqual([o["columns"][0]["expression"] for o in sequence["head"]], ["3", "2"])
        for g in r["impact"]["groups"]:
            self.assertEqual({w["change"] for w in g["writes"]}, {"reordered"})
            self.assertEqual({c["name"] for c in g["consumers"]}, {".book.read"})

    def test_runtime_assignment_is_source_located_and_never_declared_removed(self):
        old = '\\d .book\ncallback:{[x] x*2}\nrun:{[x] callback[x]}'
        snap, r = self.review(old, old.replace('callback:{[x] x*2}', 'callback:@[value;`callback;{{[x] 0}}]'))
        c, = [d for d in r['changes'] if d['name'] == '.book.callback']
        self.assertEqual(c['status'], 'uncertain')
        self.assertEqual(c['removed'], [])
        self.assertEqual(c['runtime_bindings']['head'][0]['line'], 2)
        self.assertIn('callback:@[value;', render_html(r))
        self.assertNotIn(('book.q','.book.callback'), snap.definitions)
        self.assertTrue(r['startup_changes'])
        self.assertIn('callback:@[value;', render_text(r))

    def test_projection_caller_and_named_and_inline_iterator_scopes(self):
        old = ('\\d .book\ncheck:{[a;b] a+b}\n'
               'dispatch:{[f;a;b] check[a;b]}[+];\nrun:{[xs] {check[x;2]}each xs}\n'
               'other:{[xs] .book.check\\:[xs;2]}\n'
               'applyAll:{[a;b] a+b}[2;3]\nshadow:{[xs] {[check] check[1]}each xs}')
        snap, r = self.review(old, old.replace('check[a;b]}[+]', 'check[a;b]}[*]'))
        definition = snap.definitions['book.q','.book.dispatch']
        self.assertEqual(definition['projection'], {'bound':{'f':'*'}, 'remaining':['a','b']})
        self.assertTrue(definition['source'].endswith('[*]'))
        self.assertNotIn(('book.q','.book.applyAll'), snap.definitions)
        self.assertIn('.book.dispatch', [c['name'] for c in r['changes']])
        for who in ['.book.run','.book.other','.book.dispatch']:
            self.assertTrue(any(f['target']=='.book.check' for f in snap.definitions['book.q',who]['facts']))
        self.assertFalse(any(f['target']=='.book.check' for f in snap.definitions['book.q','.book.shadow']['facts']))

    def test_mixed_binding_withholds_path_only_test_attribution(self):
        from atlas.explore import build_explorer
        old = "f:{x+10}; f:100 200; c:{f[x]}"
        snap, _ = self.review(old, old + "\n/ note")
        f = snap.definitions["book.q", "f"]
        self.assertTrue(f["ambiguous"])
        evidence = {"tests":[dict(id="case_f", label="one", status="pass", functions=["f"], locations={"f":["book.q"]})]}
        item, = [d for d in build_explorer(snap, evidence)["functions"] if d["name"]=="f"]
        self.assertFalse(item["tests"])
        self.assertTrue(any("non-lambda assignment" in d["message"] for d in snap.diagnostics))

    def test_opaque_parenthesized_calls_preserve_inner_evidence(self):
        code = '.desk.apply:{[fn] (get fn)[.risk.report[]]}\n.desk.send:{[h] (neg h)(`quotes;.risk.report[])}'
        snap, _ = self.review(code, code+'\n/ note')
        facts = {d['name']:{(f['kind'],f['target']) for f in d['facts']} for d in snap.definitions.values()}
        self.assertIn(('unresolved-peer','h'), facts['.desk.send'])
        self.assertIn(('unresolved-get','fn'), facts['.desk.apply'])
        self.assertIn(('application-candidate','.risk.report'), facts['.desk.apply'])
