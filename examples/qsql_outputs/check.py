"""Compare Atlas field labels against native q's template lowering on synthetic expressions."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.demo import fixture_git

HERE = Path(__file__).resolve().parent
ORACLE = HERE / "q-4.1-labels.json.gz"
BASE = ["px", "qt", "px1", "amount:px", "px:qt", "px1:qt", "i", "avg px", "count i", "2*px",
        "px*qt", "5 xbar stamp.minute", "stamp.minute", "px wavg qt", "casted:`minute$stamp", "u:value code",
        "f[px;qt]", "px within 0 2"]
PROBE = '''probe:{[s]r:@[parse;s;{x}];$[10h=type r;(`error`keys`values)!(r;();());(`error`keys`values)!("" ;$[99h=type r 3;key r 3;()];$[99h=type r 4;key r 4;()])]}
'''


def cases():
    verbs = ("select", "exec", "update")
    original = [f"{v} {x} from .feed" for v in verbs for x in BASE]
    for join in (",", " by "):
        original += [f"{v} {a}{join}{b} from .feed" for v in verbs for a in BASE[:8] for b in BASE[:8]]
    original += ["select px,px1,px from .feed", "select px,px,px1 from .feed", "select px1,px1,px1 from .feed",
                 "select .demo.vec from .feed", "select px by grp:qt,grp:qt from .feed"]
    # Additional checks use new expression combinations and a result-name collision between clauses.
    extra = []
    for op in ["+", "-", "*", "%", "&", "|", "<", ">", "=", "<=", ">=", "<>", "~", "!", "^", "#", "?",
               "@", "$", " in ", " div ", " mod ", " like ", " xbar ", " xprev ", " wavg ", " wsum ", " within "]:
        for left, right in [("p", "q"), ("i", "stamp.hh"), ("(avg px)", "qt")]:
            extra.append(f"select {left}{op}{right},n:{left}{op}{right} from .feed")
    for term in ["+[p;q]", "qty[p;q]", "p[1]", "first sum p", "(p;q)", "p.i", "i:p", "a.b:p", "9h$qty",
                 "(`minute$stamp)", "5 xbar stamp.minute", "p wsum q"]:
        extra.extend(f"{v} {term},{term} from .feed" for v in verbs)
    for verb in verbs:
        extra.append(f"{verb} amount:px,amount:qt by amount1:qt from .feed")
    return original, extra


def canonical(doc):
    return json.dumps(doc, separators=(",", ":"), sort_keys=True).encode()


def oracle(exe, queries):
    meta = '-1 .j.j (`version`release`os)!(string .z.K;string .z.k;string .z.o);\n'
    program = meta + PROBE + "".join(f'-1 .j.j probe[{json.dumps(q)}];\n' for q in queries)
    with TemporaryDirectory(prefix="atlas-qsql-names-") as tmp:
        run = subprocess.run([exe, "-q"], input=program+'-1 "ATLAS_QSQL_DONE";\nexit 0\n', cwd=tmp,
                             capture_output=True, text=True, timeout=60)
    lines = run.stdout.splitlines()
    if run.returncode or run.stderr.strip() or len(lines) != len(queries)+2 or lines[-1] != "ATLAS_QSQL_DONE":
        raise ValueError("Native q did not finish the synthetic parse matrix")
    return dict(runtime=json.loads(lines[0]), cases_sha256=sha256(canonical(queries)).hexdigest(),
                lowered=[json.loads(line) for line in lines[1:-1]])


def shape(op):
    if op["effect"] == "version-dependent-invalid-query":
        return dict(invalid=True, keys=[], values=[])
    def labels(role):
        values = [c.get("projection_label", c["output"]) for c in op["columns"] if c["role"] == role]
        return [v for v in values if v is not None]
    return dict(invalid=False, keys=labels("group"), values=labels("value"))


def score(atlas, expected, first, extra):
    queries = first + extra
    if expected["cases_sha256"] != sha256(canonical(queries)).hexdigest() or len(expected["lowered"]) != len(queries):
        raise ValueError("Native labels do not match this set of source expressions")
    with TemporaryDirectory(prefix="atlas-synthetic-selects-") as tmp:
        repo = Path(tmp) / "repo"
        git = fixture_git(repo)
        for i, query in enumerate(queries):
            # One case per script keeps invalid syntax in its own source file.
            (repo / f"case{i:04d}.q").write_text(f".trial.case{i}:{{[] {query}}}\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-qm", "Synthetic query name matrix")
        proc = subprocess.run([atlas, "lineage", "--repo", repo, "--format", "json"], check=True, capture_output=True)
        result = json.loads(proc.stdout)
    by_file = {op["path"]: op for op in result["operations"]}
    mismatches, counts, raw = [], {}, []
    for i, (query, label) in enumerate(zip(queries, expected["lowered"])):
        group = "initial" if i < len(first) else "additional"
        verb = query.split()[0]
        target = dict(invalid=bool(label["error"]), keys=label["keys"], values=label["values"])
        op = by_file.get(f"case{i:04d}.q")
        got = shape(op) if op else None
        status = "matched" if got == target else "mismatched"
        counts.setdefault(group, {}).setdefault(verb, Counter())[status] += 1
        raw.append(got)
        if got != target:
            mismatches.append(dict(case=i, query=query, expected=target, actual=got))
    return dict(analyzer=result["analyzer"], revision=result["revision"], native=expected["runtime"],
                counts=counts, queries=len(queries), cases_sha256=expected["cases_sha256"],
                actual_sha256=sha256(canonical(raw)).hexdigest(), mismatch_count=len(mismatches),
                mismatch_examples=mismatches[:12])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--native-q", help="Regenerate the native labels with a locally licensed q")
    cli.add_argument("--oracle", type=Path, default=ORACLE)
    cli.add_argument("--atlas", type=Path, default=ROOT / "qatlas")
    cli.add_argument("--strict", action="store_true")
    args = cli.parse_args()
    first, extra = cases()
    if args.native_q:
        data = oracle(args.native_q, first+extra)
        args.oracle.write_bytes(gzip.compress(canonical(data), mtime=0))
    ref = json.loads(gzip.decompress(args.oracle.read_bytes()))
    result = score(args.atlas.resolve(), ref, first, extra)
    print(json.dumps(result, sort_keys=True, indent=2))
    return int(bool(args.strict and result["mismatch_count"]))


if __name__ == "__main__":
    raise SystemExit(main())
