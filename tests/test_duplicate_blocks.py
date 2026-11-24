import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas import duplicate_blocks
from atlas.duplicates import find_duplicate_blocks, find_duplicates, render_duplicates
from atlas.repository import AtlasError
from atlas.workspace import snapshot

ROOT = Path(__file__).resolve().parents[1]


class DuplicateBlockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name)
        def git(*args):
            subprocess.run(["git", "-C", cls.repo, "-c", "user.name=Audit", "-c", "user.email=audit@example.invalid",
                            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                           check=True, capture_output=True)
        git("init", "-q", "--template=")
        (cls.repo / "original.q").write_text(
            '.lib.a:{[s] lead:"€"; a:s+1;\n / human note about steps\n b:a*2; v:"</script>"}\n'
            '.lib.inner:{[s] a:s+1; {[w]w+1}[s]; b:a*2; v:"</script>"}\n'
            '.lib.brackets:{[s] q:if[s; a:s+1; b:a*2; v:"</script>"]; s}\n'
            '.lib.diffvalue:{[s] a:s+1; b:a*2; v:"changed"}\n'
            '.lib.diffoperand:{[s] a:1+s; b:a*2; v:"</script>"}\n'
            '.lib.diffassignment:{[s] a::s+1; b:a*2; v:"</script>"}\n'
            '.lib.locals:{[s] c:s+1; b:c*2; v:"</script>"}\n'
            '.lib.boiler:{[s] s;s;s;s}\n'
            '.lib.other:{[s] s;s;s;s;s}\n', encoding="utf-8")
        (cls.repo / "copy.q").write_text(
            '.lib.b:{[s] a: s+1; b: a*2; v:"</script>"; s+400}\n'
            '.lib.only:{[k] m:k*7;n:m-5;j:m+n;j*2}\n'
            '.lib.solo:{[k] m:k*7;n:m-5;j:m+n;j%3}\n'
            '.lib.glue:{[s] a:s+1; b:a*2} \n'
            '.lib.glueTail:{[s] v:"</script>"; s+240}\n', encoding="utf-8")
        (cls.repo / "opaque.q").write_text('.lib.broken:{[s] broken\n')
        git("add", ".")
        git("commit", "-qm", "synthetic q statements")
        cls.snap = snapshot(cls.repo, "HEAD")
        cls.data = find_duplicate_blocks(cls.snap, min_tokens=8)

    def test_exact_complete_statements_and_original_utf8_ranges(self):
        self.assertEqual(len(self.data["groups"]), 2)
        block, = (g for g in self.data["groups"] if any(m["name"] == ".lib.a" for m in g["members"]))
        self.assertEqual({m["name"] for m in block["members"]}, {".lib.a", ".lib.b"})
        self.assertEqual(block["statements"], 3)
        original, = (m for m in block["members"] if m["name"] == ".lib.a")
        self.assertEqual((original["line"], original["column"]), (1, len('.lib.a:{[s] lead:"€"; '.encode()) + 1))
        self.assertEqual((original["end_line"], original["end_column"]), (3, len(' b:a*2; v:"</script>"') + 1))
        self.assertEqual(original["source"], 'a:s+1;\n / human note about steps\n b:a*2; v:"</script>"')
        self.assertFalse(original["source_truncated"])
        self.assertTrue(any(d["path"] == "opaque.q" for d in self.data["diagnostics"]))
        self.assertGreaterEqual(self.data["nested_scope_barriers"], 1)
        self.assertEqual(self.data["search_limits"], [])
        self.assertFalse(any(m["name"] == ".lib.a" for g in find_duplicates(self.snap)["groups"] for m in g["members"]))

    def test_two_unrelated_blocks_survive_identical_display_digests(self):
        class Collision:
            def update(self, _): pass
            def hexdigest(self): return "0" * 64
        with patch.object(duplicate_blocks, "sha256", Collision):
            rows = find_duplicate_blocks(self.snap, min_tokens=8)["groups"]
        self.assertEqual([{m["name"] for m in g["members"]} for g in rows],
                         [{m["name"] for m in g["members"]} for g in self.data["groups"]])
        self.assertEqual(len({g["fingerprint"] for g in rows}), 1)

    def test_bounds_have_distinct_visibility(self):
        with patch.object(duplicate_blocks, "MAX_SEED_OCCURRENCES", 1):
            limited = find_duplicate_blocks(self.snap)
        self.assertTrue(any("seed patterns" in reason for reason in limited["search_limits"]))
        with patch.object(duplicate_blocks, "MAX_GROUPS", 1), patch.object(duplicate_blocks, "SNIPPET_CHARS", 3):
            limited = find_duplicate_blocks(self.snap, min_tokens=8)
        self.assertEqual(limited["omitted_groups"], 1)
        self.assertTrue(all(m["source_truncated"] and len(m["source"]) == 3 for m in limited["groups"][0]["members"]))
        for length, tokens in ((1, 16), (33, 16), (3, 0)):
            with self.assertRaises(AtlasError):
                find_duplicate_blocks(self.snap, length, tokens)
        self.assertEqual(duplicate_blocks.nonoverlapping({(0, 0), (0, 1), (0, 3), (1, 0)}, 3),
                         [(0, 0), (0, 3), (1, 0)])

    def test_cli_and_html(self):
        cmd = [ROOT / "qatlas", "duplicates", "--repo", self.repo]
        result = subprocess.run([*cmd, "--mode", "blocks", "--min-tokens", "8", "--format", "json"],
                                check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(result.stdout), self.data)
        self.assertEqual(find_duplicate_blocks(self.snap, min_tokens=8), self.data)
        html = render_duplicates(self.data)
        self.assertIn('b:a*2;', html)
        self.assertIn('&lt;/script&gt;', html)
        self.assertNotIn('</script>', html)
        self.assertIn('opaque.q', html)
        bad = subprocess.run([*cmd, "--min-statements", "2"], capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("requires --mode blocks", bad.stderr)


if __name__ == "__main__":
    unittest.main()
