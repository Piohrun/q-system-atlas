"""Check prelabelled immutable Git lines using the ordinary lineage CLI. Never run the applications."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ATLAS = HERE.parents[1]
PINS = HERE / "labels.json"


def build(repos):
    labels = json.loads(PINS.read_text())["public"]
    results = []
    reports = {}
    with TemporaryDirectory() as tmp:
        for ident, name, revision, path, line, _ in labels:
            repo = repos[name]
            obj = revision + ":" + path
            raw = subprocess.check_output(["git", "-C", repo, "show", obj])
            oid = subprocess.check_output(["git", "-C", repo, "rev-parse", obj], text=True).strip()
            if name not in reports:
                out = subprocess.check_output([str(ATLAS / "qatlas"), "lineage", "--repo", repo, "--ref", revision,
                                               "--format", "json", "--cache", str(Path(tmp) / "cache.sqlite")])
                reports[name] = json.loads(out)
            report = reports[name]
            assert report["revision"] == revision
            rows = [s for s in report["amend_sites"] if s["path"] == path and s["line"] == line]
            assert all(s["blob"] == oid and s["source_sha256"] == sha256(raw).hexdigest() for s in rows)
            assert all("field_candidate" not in s for s in rows)
            result = dict(id=ident, repository=name, revision=revision, path=path, line=line, blob=oid,
                          line_sha256=sha256(raw.splitlines()[line-1]).hexdigest())
            if ident == "P6":
                assert not rows and raw.splitlines()[15].strip() == b"\\"
                assert not any(d["path"] == path for d in report["diagnostics"])
                result["terminator_line"] = 16
            else:
                check(ident, rows)
            result["sites"] = [{k:s[k] for k in ("line","column","end_line","end_column","form","operator","function")}
                               | ({"operand_kind":s["operand"]["kind"]} if "operand" in s else {})
                               | ({"binding":s["operand"]["binding"]} if "binding" in s.get("operand",{}) else {})
                               | ({"guard_forms":[g["form"] for g in s["guards"]]} if s["guards"] else {})
                               for s in rows]
            results.append(result)
    metadata = [r["analyzer"] for r in reports.values()]
    assert all(m == metadata[0] for m in metadata)
    return dict(protocol_sha256=sha256(PINS.read_bytes()).hexdigest(), analyzer=metadata[0], cases=results)


def check(ident, rows):
    def has(form, kind=None, binding=None, guard=None):
        return any(r["form"] == form and (not kind or r.get("operand", {}).get("kind") == kind)
                   and (not binding or r["operand"].get("binding") == binding)
                   and (not guard or any(g["form"] == guard for g in r["guards"])) for r in rows)
    if ident == "P1":
        assert has("dyadic amend", "qualified symbol handle", ".sort")
        assert rows[0]["selector"]["symbol"] == "params"
    elif ident == "P2":
        assert has("protected application", "literal function")
    elif ident == "P3":
        assert has("dyadic amend", "qualified symbol handle", ".u.w", "$")
        assert has("unary amend", "fresh value")
    elif ident == "P4":
        assert has("indexed assignment", "local binding", guard="if")
    elif ident == "P5":
        assert has("indexed assignment", "qualified binding", ".dqe.tosavedown")
        assert rows[0]["selector"]["symbol"] == ".dqe.results"
    elif ident == "P7":
        assert has("unary amend", "root namespace", ".")
    elif ident == "P8":
        assert has("projection")
    else:
        raise ValueError(ident)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for option in ("torq", "tick", "kdb", "orderbook"):
        cli.add_argument("--" + option, required=True, type=Path)
    args = cli.parse_args()
    print(json.dumps(build({"AquaQAnalytics/TorQ":args.torq, "KxSystems/kdb-tick":args.tick,
                            "KxSystems/kdb":args.kdb, "submartingle/orderbook-sim-q":args.orderbook}),
                     indent=2, sort_keys=True))
