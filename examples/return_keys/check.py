"""Verify the frozen return-key questions against the real q runtime or a pinned public review."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from examples.browser_scale.firefox import launch


def native(q):
    completed = subprocess.run([q, "fixture.q", "-q"], cwd=HERE, input=(HERE / "observe.q").read_bytes(),
                               check=True, capture_output=True, timeout=20)
    if completed.stderr:
        raise RuntimeError(completed.stderr.decode())
    result = json.loads(completed.stdout)
    reference = json.loads((HERE / "native.json").read_bytes())
    if any(value != result.get(key) for key, value in reference.items() if key not in {"runtime", "date"}):
        raise ValueError("Native semantic result differs from the recorded fixture")
    return result


def public(repo):
    if [n for _, n in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Run public browser verification with a private loopback interface.")
    plan = json.loads((HERE / "protocol.json").read_bytes())["external_case"]
    head, path = plan["revision"], plan["path"]
    with TemporaryDirectory() as scratch:
        out = Path(scratch) / "bundle"
        subprocess.run([ROOT / "qatlas", "bundle", "--repo", repo, "--base", head + "^", "--head", head, "--out", out],
                       check=True, capture_output=True)
        review = json.loads((out / "data/review.json").read_bytes())
        project = json.loads((out / "data/system.json").read_bytes())
        change = next(c for c in review["changes"] if c["name"] == ".sim.marketOrderImpact" and c["path"] == path)
        fn = change["head"]
        site, = fn["return_keys"]["sites"]
        keys = [f["name"] for f in site["fields"]]
        assert site["line"] == 59 and keys == ["book", "imbPre", "exPrice", "bestMktPrice"]
        assert fn["return_keys"]["omitted_sites"] == 0
        uses = [r for r in fn["return_key_consumers"] if r["caller"] == ".sim.runScenario" and r["key"] == "book"]
        assert [u["lookup"]["line"] for u in uses] == [70, 73, 75]
        assert all(u["assignment"]["line"] == 68 and u["matches"][0]["status"] == "listed" for u in uses)
        nodes = {f["name"]: f["id"] for f in project["functions"] if f["path"] == path}
        producer, caller = nodes[".sim.marketOrderImpact"], nodes[".sim.runScenario"]
        locations = [(producer, site["fields"][0]["key_site"], "key", "`"),
                     (producer, site["fields"][0]["value_site"], "value", "b"),
                     (caller, uses[0]["assignment"], "call assigned to res", "."),
                     (caller, uses[0]["lookup"], "first index", "`")]
        facts = []
        with launch() as browser:
            for dest, anchor, label, expected in locations:
                line, col = anchor["line"], anchor["column"]
                browser.command("Navigate", {"url": (out / "index.html").as_uri() + "#function/" + str(producer)})
                browser.wait("document.querySelector('.fn-title') !== null")
                browser.click('details summary', "Returned dictionary keys and possible caller uses")
                browser.click(f'a[href="#function/{dest}/{line}/{col}"]', f'{label} {line}:{col}')
                browser.wait("document.querySelector('.code-line.focused mark') !== null")
                assert browser.js("return document.querySelector('.code-line.focused mark').textContent") == expected
                facts.append(dict(role=label, line=line, byte_column=col, marked=expected))
            browser.command("Navigate", {"url": (out / "review.html").as_uri()})
            browser.click("summary", "Returned dictionary keys and possible caller uses")
            browser.click('a[href*="side=head"][href*="line=70&column=48"]')
            browser.wait("document.querySelector('.source-line.current mark') !== null")
            assert browser.js("return document.querySelector('.source-line.current mark').textContent") == "`"
        return dict(base=review["base"], head=review["head"], path=path, head_blob=change["source_edits"]["head_blob"],
                    analyzer=review["analyzer"], keys=keys, book_lookups=[u["lookup"] for u in uses],
                    explorer_destinations=facts, full_source_destination=uses[0]["lookup"],
                    firefox=subprocess.check_output(["firefox", "--version"], text=True).strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--q")
    group.add_argument("--public", type=Path)
    args = parser.parse_args()
    result = native(args.q) if args.q else public(args.public.resolve())
    output = dict(protocol_sha256=sha256((HERE / "protocol.json").read_bytes()).hexdigest(),
                  result=result)
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
