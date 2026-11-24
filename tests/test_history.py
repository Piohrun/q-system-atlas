"""Acceptance cases for bounded, revision-backed history."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.history import build_history, first_parent_range
from atlas.history_view import render_html, render_text
from atlas.repository import AtlasError
from atlas.workspace import grammar


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "app"
        self.repo.mkdir()
        self.git("init", "-qb", "main", "--template=")
        self.cache = Path(tmp.name) / "cache.sqlite"

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, "-c", "commit.gpgsign=false",
                                       "-c", "user.name=History", "-c", "user.email=h@example.invalid",
                                       "-c", "core.hooksPath=/dev/null", *args], text=True).strip()

    def commit(self, message, **files):
        for name, code in files.items():
            p = self.repo / name
            if code is None:
                p.unlink()
            else:
                p.parent.mkdir(exist_ok=True, parents=True)
                p.write_text(code + "\n")
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def history(self, name, base, **kwargs):
        return build_history(self.repo, name, base, cache=self.cache, **kwargs)

    def test_range_ignores_churn_and_keeps_moves_layout_syntax_and_real_source_positions(self):
        src = '.desk.mark:{[t] select px from t}'
        start = self.commit("start", **{"a.q":src})
        self.commit("new comments above", **{"a.q":"/ brief\n" + src})
        syntax = self.commit("<b>update</b>", **{"a.q":"/ brief\n"+src.replace("px", "qty")})
        layout = self.commit("layout", **{"a.q":"/ brief\n"+src.replace("px", "qty").replace("select ", "select   ")})
        move = self.commit("move", **{"a.q":None,"b.q":(self.repo / "a.q").read_text().rstrip()})
        with patch("atlas.workspace.grammar", wraps=grammar) as compiles:
            report = self.history(".desk.mark", start)
        self.assertEqual(compiles.call_count,1)
        self.assertEqual([e["revision"] for e in report["events"]], [syntax,layout,move])
        self.assertEqual([e["changes"][0]["change"] for e in report["events"]],
                         ["q syntax changed","layout or comments changed","possible source move"])
        old = report["events"][0]["changes"][0]["before"][0]
        self.assertEqual(old["line"],2)
        self.assertEqual(report["events"][0]["changes"][0]["first_edit"]["after"]["excerpt"],
                         src.replace("px","qty"))
        self.assertEqual(report["baseline"]["sites"][0]["line"],1)
        self.assertEqual(report["head_state"]["sites"][0]["path"],"b.q")
        self.assertNotIn('"_source"',json.dumps(report))
        self.assertIn("&lt;b&gt;update&lt;/b&gt;",render_html(report))
        self.assertIn('href="#site-1"',render_html(report))
        self.assertEqual(report,self.history(".desk.mark",start))

    def test_source_resolution_change_and_ambiguous_bindings(self):
        start = self.commit("start", **{"a.q":".desk.use:{[x] .desk.consume[x]}"})
        resolves = self.commit("new implementation", **{"b.q":".desk.consume:{[x] x+1}"})
        ambiguous = self.commit("another implementation", **{"c.q":".desk.consume:{[x] x*2}"})
        report = self.history(".desk.use",start)
        self.assertEqual([e["revision"] for e in report["events"]], [resolves,ambiguous])
        for e in report["events"]:
            self.assertEqual(e["changes"][0]["change"],"source resolution or declared context changed")
        last = self.history(".desk.consume",resolves)["events"][0]
        self.assertTrue(all(c["change"]=="binding or source uncertain" for c in last["changes"]))

    def test_withheld_recovered_and_dynamic_hook(self):
        start = self.commit("start", **{"book.q":".desk.hook:{[x] x}"})
        bad = self.commit("unreadable", **{"book.q":".desk.hook:{[x]"})
        hook = self.commit("runtime", **{"book.q":".desk.hook:@[value;`.desk.hook;{{[x] x+1}}]"})
        r = self.history(".desk.hook",start)
        self.assertEqual([e["revision"] for e in r["events"]], [bad,hook])
        self.assertEqual([e["changes"][0]["change"] for e in r["events"]],["binding or source uncertain"]*2)
        self.assertEqual(r["coverage"][1]["withheld_paths"],["book.q"])
        self.assertEqual(r["head_state"]["sites"][0]["role"],"runtime binding")

    def test_history_of_one_field_ignores_neighbor_and_tracks_selection_and_schema(self):
        schema = '.book.tab:([sym:`symbol$()] px:`float$();qty:`long$())'
        query = '.book.mark:{[] update px:px*2,qty:qty+1 from `.book.tab where active}'
        start = self.commit("start", **{"s.q":schema,"p.q":query})
        self.commit("edit neighbor", **{"s.q":schema.replace('qty:`long','qty:`int'),"p.q":query.replace("qty+1","qty+2")})
        formula = self.commit("price", **{"p.q":query.replace('px*2','px*3').replace('qty+1','qty+2')})
        filt = self.commit("wider scope", **{"p.q":query.replace('px*2','px*3').replace('qty+1','qty+2').replace('where active','where live')})
        dtype = self.commit("field type", **{"s.q":schema.replace('px:`float','px:`int').replace('qty:`long','qty:`int')})
        r = self.history(".book.tab.px",start,kind="field")
        self.assertEqual([e["revision"] for e in r["events"]], [formula,filt,dtype])
        self.assertEqual({row["role"] for row in r["baseline"]["sites"]},{"declared value column","update"})
        whole = self.history(".book.tab",start,kind="table")
        self.assertEqual(len(whole["events"]),4)
        self.assertFalse(self.history(".book.tab.sym",start,kind="field")["events"])
        self.assertEqual(self.history(".book.tab.sym",start,kind="field")["baseline"]["sites"][0]["role"],"declared key column")
        self.assertEqual(len(self.history(".book.tab.px",start,kind="field",path="s.q")["events"]),1)
        permute = self.commit("column order", **{"s.q":'.book.tab:([sym:`symbol$()] qty:`int$();px:`int$())'})
        moved = self.history(".book.tab.px",dtype,kind="field")["events"][0]
        self.assertEqual(moved["revision"],permute)
        self.assertEqual(moved["changes"][0]["after"][0]["context"]["declaration_ordinal"],3)

    def test_bound_root_shallow_merge_and_read_only_worktree(self):
        root = self.commit("base", **{"a.q":"f:{x+1}"})
        self.git("checkout","-qb","topic")
        branch = self.commit("feature", **{"b.q":"z:{x+2}"})
        self.git("checkout","-q","main")
        first = self.commit("documentation", **{"README":"not q"})
        self.git("merge","--no-ff","-qm","merge","topic")
        head = self.git("rev-parse","HEAD")
        (self.repo/"b.q").write_text("z:{[x] 999}\n")
        sha = self.history("z",root)["events"][0]
        self.assertEqual((sha["parent"],sha["revision"]),(first,head))
        self.assertIn("x+2",sha["changes"][0]["after"][0]["excerpt"])
        self.assertIn("999",(self.repo/"b.q").read_text())
        with self.assertRaises(AtlasError):
            first_parent_range(self.repo, branch, head, 10)
        with self.assertRaises(AtlasError):
            first_parent_range(self.repo, root, head, 1)
        self.assertEqual(self.history("z",root,head=root)["transitions_examined"],0)
        clone = self.repo.parent / "shallow"
        self.git("clone","-q","--depth","1",self.repo.as_uri(),str(clone))
        self.assertFalse(build_history(clone,"z","HEAD")["events"])
        with self.assertRaises(AtlasError):
            build_history(clone,"z",root)

    def test_repeated_query_owner_marks_field_source_uncertain(self):
        source = ".book.read:{[] select px from .book.t}"
        start = self.commit("known", **{"b.q":source})
        self.commit("two definitions", **{"b.q": source + "\n" + source})
        r = self.history(".book.t.px", start, kind="field")
        self.assertEqual(r["events"][0]["changes"][0]["change"], "binding or source uncertain")
        self.assertEqual(r["coverage"][-1]["withheld_bindings"], [{"path":"b.q", "name":".book.read"}])
        self.assertIn("1 repeated bindings", render_html(r))

    def test_first_edit_locates_deep_changes_and_utf8(self):
        prefix = '\n '.join(['.desk.deep:{[t]']+['t:"€",t;']*200)
        start = self.commit("base", **{"file.q":prefix+'\n "é",t,"a"}'})
        self.commit("last line", **{"file.q":prefix+'\n "é",t,"b"}'})
        r = self.history(".desk.deep",start)
        edit = r["events"][0]["changes"][0]["first_edit"]["after"]
        self.assertTrue(r["head_state"]["sites"][0]["truncated"])
        self.assertEqual(edit["line"],202)
        self.assertEqual(edit["column"],len(' "é",t,"'.encode())+1)
        self.assertIn('t,"b"',edit["excerpt"])
        self.assertIn("first source edit",render_text(r))
        self.assertIn("<mark>b</mark>", render_html(r))

    def test_first_edit_highlight_handles_clipping_multibyte_and_line_boundaries(self):
        from atlas.history import first_edit
        from atlas.history_view import marked_excerpt

        def marks(before, after):
            rows = [dict(line=1, column=7, _source=item) for item in (before, after)]
            return first_edit(*rows)

        prefix = "界" * 80
        edit = marks(prefix + "<α", prefix + "β")
        for side in edit.values():
            self.assertEqual(side["column"], 7 + 3 * 80)
            self.assertEqual(side["excerpt_start_column"], 7 + 3 * 15)
        self.assertIn("<mark>&lt;</mark>α", marked_excerpt(edit["before"]))
        self.assertIn("<mark>β</mark>", marked_excerpt(edit["after"]))
        edit = marks("abc", "abc\nnext")
        self.assertEqual(edit["before"]["focus"], "end of source site")
        self.assertEqual(edit["after"]["focus"], "line break")
        for side in edit.values():
            self.assertIn(f'<mark class="boundary">{side["focus"]}</mark>', marked_excerpt(side))
