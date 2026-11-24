"""Check adjacent functional qSQL forms against the installed q or a retained capture."""
from collections import Counter
from itertools import product
import json
from pathlib import Path
import subprocess

from atlas.analyze import analyze_file
from atlas.workspace import grammar


HERE = Path(__file__).resolve().parent
INITIAL = [{"v": 1}, {"v": 2}, {"v": 3}]
OPERANDS = {"value": ".wm.t", "name": "`.wm.t"}
PREDICATES = {"none": "()", "filter": "enlist (=;`v;2)"}
GROUPS = {"false": "0b", "true": "1b", "general empty": "()", "dictionary": "(enlist `g)!enlist `v"}
SPECS = {"general empty": "()", "typed empty symbols": "`symbol$()", "empty dictionary": "()!()",
         "value dictionary": "(enlist `v)!enlist (+;`v;1)"}


def expressions():
    for operand, predicate, group, spec in product(OPERANDS, PREDICATES, GROUPS, SPECS):
        yield ({"op": "!", "operand": operand, "predicate": predicate, "group": group, "spec": spec},
               f"![{OPERANDS[operand]};{PREDICATES[predicate]};{GROUPS[group]};{SPECS[spec]}]")
    for operand, predicate, values in product(OPERANDS, PREDICATES, ("()", "`symbol$()")):
        expr = f"![{OPERANDS[operand]};{PREDICATES[predicate]};0b;(`symbol$())!({values})]"
        yield ({"op": "!", "operand": operand, "predicate": predicate, "group": "false",
                "spec": "typed symbol-keyed empty dictionary"}, expr)
    for operand, predicate, spec in product(OPERANDS, PREDICATES, ("typed empty symbols", "value dictionary")):
        expr = f"![{OPERANDS[operand]};{PREDICATES[predicate]};(`symbol$())!();{SPECS[spec]}]"
        yield ({"op": "!", "operand": operand, "predicate": predicate, "group": "empty symbol-keyed dictionary",
                "spec": spec}, expr)
    for operand, group, spec in product(OPERANDS, ("false", "dictionary"), ("general empty", "value dictionary")):
        yield ({"op": "?", "operand": operand, "predicate": "none", "group": group, "spec": spec},
               f"?[{OPERANDS[operand]};();{GROUPS[group]};{SPECS[spec]}]")


def capture(binary):
    # Each expression has a fresh business table. Only this fixed program reaches q.
    script = [".wm.ok:{[r] `status`qtype`value!(`ok;type r;r)};",
              ".wm.err:{[e] `status`qtype`value!(`error;0Ni;e)};"]
    cohort = list(expressions())
    for _, expr in cohort:
        script.extend([".wm.t:([]v:1 2 3);",
                       f".wm.r:@[{{[] .wm.ok {expr}}};::;.wm.err];",
                       "-1 .j.j `returned`after`runtime!(.wm.r;.wm.t;string[.z.K],\" \",string .z.k);"])
    script.append("exit 0")
    p = subprocess.run([binary, "-q"], input="\n".join(script)+"\n", text=True,
                       capture_output=True, timeout=10, cwd=HERE)
    output = p.stdout.splitlines()
    if p.returncode or p.stderr or len(output) != len(cohort):
        raise ValueError(f"Unexpected native q control output: {p.stderr or p.stdout[:300]}")
    return [dict(labels, expression=expr, **json.loads(out)) for (labels, expr), out in zip(cohort, output)]


def summarize(rows):
    cohort = list(expressions())
    if len(rows) != len(cohort):
        raise ValueError("Unexpected number of functional controls.")
    for row, (labels, expr) in zip(rows, cohort):
        if row["expression"] != expr or any(row[k] != v for k, v in labels.items()):
            raise ValueError(f"Unexpected functional control at {expr}.")
    counts = Counter()
    for row in rows:
        ret = row["returned"]
        if row["op"] == "?" or row["spec"] == "typed symbol-keyed empty dictionary":
            if ret["status"] != "ok" or row["after"] != INITIAL:
                raise ValueError(f"The pass-through result changed: {row['expression']}")
            key = "select_successes" if row["op"] == "?" else "empty_symbol_keyed_update_successes"
            counts[key] += 1
        elif row["group"] == "empty symbol-keyed dictionary" and row["spec"] == "value dictionary":
            if ret != {"status": "error", "qtype": None, "value": "rank"} or row["after"] != INITIAL:
                raise ValueError(f"Unexpected result for the grouping shape: {row['expression']}")
            counts["unverified_write_controls"] += 1
        elif row["group"] == "general empty" or row["spec"] in {"general empty", "empty dictionary"}:
            if ret != {"status": "error", "qtype": None, "value": "type"} or row["after"] != INITIAL:
                raise ValueError(f"The invalid write control changed: {row['expression']}")
            counts["invalid_write_controls"] += 1
        else:
            if ret["status"] != "ok" or (row["after"] != INITIAL) != (row["operand"] == "name"):
                raise ValueError(f"The grouped update/delete control changed: {row['expression']}")
            counts["valid_write_controls"] += 1
        counts["trials"] += 1
    return dict(counts)


def compare_source(rows):
    """Check both possible-write surfaces against the observed successes and errors."""
    src = "\n".join(f".wm.case{i}:{{[] {r['expression']}}};" for i, r in enumerate(rows))
    with grammar() as lib:
        parsed = analyze_file(src.encode(), lib)
    if parsed["withheld"] or parsed["diagnostics"]:
        raise ValueError(f"Native controls did not parse cleanly: {parsed['diagnostics']}")
    defs = {d["name"]: d for d in parsed["definitions"]}
    for i, r in enumerate(rows):
        d = defs[f".wm.case{i}"]
        op, = d["lineage"]
        reject = r["returned"]["status"] == "error"
        unverified = r["group"] == "empty symbol-keyed dictionary" and r["spec"] == "value dictionary"
        if (op["effect"] == "unresolved-write-specification") != unverified:
            raise ValueError(f"Incorrect grouping uncertainty: {r['expression']}")
        if (op["effect"] == "invalid-write-specification") != (reject and not unverified):
            raise ValueError(f"Static specification classification disagrees with q: {r['expression']}")
        facts = {f["target"] for f in d["facts"] if f["kind"] == "write-table-by-name"}
        empty_update = r["spec"] == "typed symbol-keyed empty dictionary"
        if (op["effect"] == "empty-update-specification") != empty_update:
            raise ValueError(f"Incorrect empty-update classification: {r['expression']}")
        expected = {".wm.t"} if r["op"] == "!" and r["operand"] == "name" and not (reject or empty_update) else set()
        if facts != expected or (op["effect"] == "named-write") != bool(expected):
            raise ValueError(f"Incorrect named operand on the fixed controls: {r['expression']}")
