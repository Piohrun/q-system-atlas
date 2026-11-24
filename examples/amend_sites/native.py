"""Measure each prelabelled amend form in a fresh q and independently reopen its fixture files."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
LABELS = HERE / "labels.json"
FOLLOWUP = HERE / "followup.json"
INDEX = HERE / "index_controls.json"
BUSINESS = """
.am.tbl:([]sym:`a`b;qty:10 20);
.am.map:`sym`qty!(`a`b;10 20);
.am.vec:10 20;
.am.rel:50 60;
rel:10 20;
amflag:1;
.am.flag:2;
.am.alias:.am.tbl;
"""
STATE = """
.atlasprobe.box:{[v] (`type`value)!(type v;$[(type v) within 100 112h;.Q.s1 v;v])}
.atlasprobe.state:{[] (`table`map`vector`rootRel`nsRel`rootFlag`nsFlag`alias)!.atlasprobe.box each
  (.am.tbl;.am.map;.am.vec;get `..rel;.am.rel;get `..amflag;.am.flag;.am.alias)}
"""
FILES = """
.atlasprobe.read:{[p] @[{[path] .atlasprobe.box get path};p;{[e] (enlist `error)!enlist e}]}
-1 .j.j (`flat`vec`splay`missing)!.atlasprobe.read each `:flat`:vec`:splay/`:missing;
exit 0
"""


def run(q, directory, body, *, result=True):
    script = directory / "probe.q"
    script.write_text(body)
    proc = subprocess.run([q, script.name, "-q"], cwd=directory, capture_output=True, timeout=15)
    if proc.returncode or proc.stderr:
        raise RuntimeError(proc.stderr.decode() + proc.stdout.decode())
    return json.loads(proc.stdout) if result else None


def file_state(q, directory):
    hashes = {p.relative_to(directory).as_posix(): sha256(p.read_bytes()).hexdigest()
              for p in sorted(directory.rglob("*")) if p.is_file() and p.name != "probe.q"}
    return {"bytes": hashes, "values": run(q, directory, STATE + FILES)}


def intern(store, value):
    data = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()
    key = sha256(data).hexdigest()
    store[key] = value
    return key


def collect(q):
    plan = json.loads(LABELS.read_bytes())
    cases, states, files = [], {}, {}
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        seed = root / "seed"
        seed.mkdir()
        run(q, seed, BUSINESS + """
`:flat set .am.tbl;
`:vec set .am.vec;
`:splay/ set ([]qty:10 20;side:0 1);
exit 0
""", result=False)
        first_file = intern(files, file_state(q, seed))
        runtime = run(q, seed, '-1 .j.j (`version`date)!(.z.K;string .z.k);\nexit 0\n')
        controls = plan["cases"] + json.loads(FOLLOWUP.read_bytes())["cases"] + json.loads(INDEX.read_bytes())["cases"]
        for ident, name, source, args, _ in controls:
            directory = root / ident
            copytree(seed, directory)
            flag = ".am.alias:`.am.tbl;\n" if ident == "A40" else ""
            invocation = "`skipped" if args == "SKIP" else ".am." + name + args
            definition = ".am." + name + ":" + source
            script = BUSINESS + flag + STATE
            script += ".atlasprobe.compiled:@[{[src] value src;1b};" + json.dumps(definition)
            script += ";{[e] (enlist `error)!enlist e}];\n"
            script += ".atlasprobe.before:.atlasprobe.state[];\n"
            if ident == "A13":
                script += "\\d .am\n"
            script += ".atlasprobe.ret:$[99h=type .atlasprobe.compiled;.atlasprobe.compiled;@[{[dummy] .atlasprobe.box " + invocation
            script += "};::;{[e] (enlist `error)!enlist e}]];\n\\d .\n"
            script += '-1 .j.j (`before`after`returned`compiled)!(.atlasprobe.before;.atlasprobe.state[];.atlasprobe.ret;.atlasprobe.compiled);\nexit 0\n'
            try:
                observed = run(q, directory, script)
            except Exception as exc:
                raise ValueError(ident + " " + name) from exc
            cases.append(dict(id=ident, body_sha256=sha256(source.encode()).hexdigest(),
                              before=intern(states, observed["before"]), after=intern(states, observed["after"]),
                              compiled=observed["compiled"], returned=observed["returned"], file_before=first_file,
                              file_after=intern(files, file_state(q, directory))))
    return dict(protocol_sha256=sha256(LABELS.read_bytes()).hexdigest(), followup_sha256=sha256(FOLLOWUP.read_bytes()).hexdigest(),
                index_sha256=sha256(INDEX.read_bytes()).hexdigest(), runtime=runtime, cases=cases,
                states=states, file_states=files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q", default="q")
    print(json.dumps(collect(parser.parse_args().q), indent=2, sort_keys=True))
