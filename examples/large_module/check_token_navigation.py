"""Verify source jumps in a pinned public change and the fallback on large synthetic bodies."""
import argparse
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from atlas.text_edits import add_executable_edits
from examples.browser_scale.firefox import launch


BASE = "11a99eb4575ca1fc52407fcd6110c239edc2f1d1"
HEAD = "fb5b268c7d9ab0b36d622485df7cd8ce9e0d3e41"
FILE = "refactor-claude-2026-05/ob_mosim.q"


def bundle(repo, base, head, output):
    subprocess.run([ROOT / "qatlas", "bundle", "--repo", repo, "--base", base, "--head", head,
                    "--out", output], check=True, stdout=subprocess.DEVNULL)
    return json.loads((output / "data" / "review.json").read_bytes())


def public_check(repo, output):
    review = bundle(repo, BASE, HEAD, output)
    change = next(c for c in review["changes"] if c["name"] == ".sim.marketOrderImpact" and c["path"] == FILE)
    edits = change["source_edits"]
    result = edits["executable"]
    assert result["operation"] == "insert" and "base" not in result
    assert result["head"]["tokens"] == 2 and result["base_context"]["relation"] == "next token"
    cells = []
    with launch() as browser:
        for side, field, ref, line, char in (("base", "base_context", BASE, 54, "."),
                                            ("head", "head", HEAD, 58, "1")):
            point = result[field]
            assert (point["line"], point["column"]) == (line, 10)
            blob = subprocess.check_output(["git", "-C", repo, "rev-parse", ref + ":" + FILE]).decode().strip()
            assert edits[side + "_blob"] == blob
            raw = subprocess.check_output(["git", "-C", repo, "cat-file", "blob", blob]).splitlines()[line - 1]
            assert chr(raw[point["column"] - 1]) == char
            browser.command("Navigate", {"url": (output / "review.html").as_uri()})
            selector = f'[id^="investigate-"] a[href*="side={side}"][href*="line={line}&column=10"]'
            browser.click(selector)
            browser.wait("document.querySelector('.source-line.current mark') !== null")
            shown = browser.js("return document.querySelector('.source-line.current mark').textContent")
            shown_line = browser.js("return document.querySelector('.source-line.current a').textContent")
            assert (shown, shown_line) == (char, str(line))
            cells.append(dict(side=side, blob=blob, line=line, byte_column=10, marked=shown))
    return dict(base=BASE, head=HEAD, file=FILE, executable=result, firefox_destinations=cells,
                analyzer=review["analyzer"])


def bounded_check(root):
    repo = root / "synthetic"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", repo, "-c", "user.name=Atlas Test",
                                        "-c", "user.email=atlas@example.invalid", "-c", "commit.gpgsign=false",
                                        "-c", "core.hooksPath=/dev/null", *args], stderr=subprocess.DEVNULL)

    git("init", "-q", "--template=")
    padding = (" / " + "p" * 1024 + "\n") * 260
    for revision, literal in (("before", "1"), ("after", "2")):
        (repo / "fixture.q").write_text("layout:{[a]\n / " + revision + "\n a+1}\n"
                                        + "large:{[a]\n" + padding + " a+" + literal + "}\n")
        git("add", "fixture.q")
        git("commit", "-qm", revision)
    result = bundle(repo, "HEAD~", "HEAD", root / "synthetic-report")
    assert not result["diagnostics"]
    rows = {}
    for c in result["changes"]:
        # Verify the fast paths never call the parser again. Time just that decision.
        with patch("atlas.text_edits._tokens", side_effect=AssertionError("Unexpected parser invocation")):
            start = perf_counter_ns()
            add_executable_edits([c], None)
            elapsed = perf_counter_ns() - start
        rows[c["name"]] = dict(status=c["source_edits"]["executable"]["status"],
                               source_bytes=len(c["head"]["source"].encode()),
                               decision_ns=elapsed, parser_calls=0)
    assert rows["layout"]["status"] == "same-syntax" and rows["large"]["status"] == "limited"
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    args = parser.parse_args()
    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        parser.error("Run in a private network namespace with only loopback enabled.")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        output = {"public": public_check(args.repo.resolve(), root / "public-report"),
                  "synthetic": bounded_check(root),
                  "firefox": subprocess.check_output(["firefox", "--version"], text=True).strip()}
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
