"""Create public TorQ startup-review materials from local pinned Git objects."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from atlas.repository import blob_reader, git

CASES = json.loads((HERE/"public_cases.json").read_bytes())
CAPTURE = HERE/"public_observations.json"


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def sha(raw):
    return sha256(raw).hexdigest()


def entries(repo, revision):
    for row in git(repo,"ls-tree","-rz","--full-tree",revision).split(b"\0"):
        if row:
            fields, name = row.split(b"\t",1)
            mode, kind, oid = fields.decode("ascii").split()
            path = name.decode("utf-8")
            if path.endswith(".q") or path in (".qatlas.json","LICENSE"):
                if kind != "blob" or mode not in ("100644","100755"):
                    raise ValueError("Unsupported participant source entry "+path)
                yield path, oid


def scenario_scripts(repo, case, side):
    ref = case[side]
    data = git(repo,"cat-file","blob",ref+":"+case["path"])
    first,last = case["lines"]
    excerpt = b"".join(data.splitlines(keepends=True)[first-1:last]).rstrip(b"\r\n")
    template = (HERE/"public_probes"/(case["key"]+".q.in")).read_bytes()
    scenarios = {"disabled":b"0b","enabled":b"1b"} if case["key"] == "gateway" else {"fixed-clock":b""}
    scripts = {name:template.replace(b"PROBE_REGISTER",value).replace(b"PROBE_SOURCE",excerpt) for name,value in scenarios.items()}
    stamp = dict(revision=ref,path=case["path"],lines=case["lines"],blob_sha256=sha(data),excerpt_sha256=sha(excerpt),
                 script_sha256={name:sha(payload) for name,payload in scripts.items()})
    return scripts,stamp


def observe(repo, q):
    native = subprocess.run([q,"-q"], input=b'-1 .j.j (string .z.K;string .z.k;string .z.o);\nexit 0\n',
                            capture_output=True,check=True,timeout=15)
    result = dict(kind="torq-startup-fragment-observations",q=json.loads(native.stdout), cases={})
    for case in CASES["cases"]:
        sides = result["cases"][case["name"]] = {}
        for side in ("base","head"):
            scripts,stamp = scenario_scripts(repo,case,side)
            values = {}
            for name, script in scripts.items():
                with TemporaryDirectory() as tmp:
                    path=Path(tmp)/"check.q"
                    path.write_bytes(script)
                    run = subprocess.run([q,path,"-q"],cwd=tmp,check=True,capture_output=True,timeout=10)
                    if run.stderr:
                        raise ValueError(run.stderr.decode(errors="replace"))
                    values[name] = json.loads(run.stdout)
            sides[side]=dict(stamp,values=values)
    return result


def create_materials(repo, out, cache, installation):
    if out.exists():
        raise ValueError("Choose a new materials directory")
    out.parent.mkdir(parents=True,exist_ok=True)
    measured = json.loads(CAPTURE.read_bytes())
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage=Path(tmp)/"materials"
        stage.mkdir()
        cases=[]
        analyzer=None
        for case in CASES["cases"]:
            if git(repo,"rev-parse",case["head"]+"^1").decode().strip()!=case["base"]:
                raise ValueError("The two commits are not the declared first-parent pair")
            base,head = case["base"],case["head"]
            raw=stage/case["key"]/"raw"
            raw.mkdir(parents=True)
            for side in ("base","head"):
                with blob_reader(repo) as read:
                    for path,oid in entries(repo,case[side]):
                        dest=raw/side/path
                        dest.parent.mkdir(exist_ok=True,parents=True)
                        dest.write_bytes(read(oid))
                probe=raw/"probe"/side
                probe.mkdir(parents=True)
                scripts,stamp=scenario_scripts(repo,case,side)
                recorded=measured["cases"][case["name"]][side]
                if {k:v for k,v in recorded.items() if k!="values"}!=stamp or scripts.keys()!=recorded["values"].keys():
                    raise ValueError("The committed source or probe differs from the retained native observation")
                for name,data in scripts.items():
                    (probe/(name+".q")).write_bytes(data)
                (probe/"observations.json").write_bytes(encode(dict(recorded,q=measured["q"])))
            (raw/"revisions.json").write_bytes(encode(dict(base=base,head=head,repository=CASES["repository"])))
            (raw/"change.diff").write_bytes(git(repo,"diff","--no-ext-diff","--no-textconv",base,head))
            info=(case["brief"]+"\n\nInspect `change.diff` and both committed q source trees under `base/` and `head/`. "
                  "Read the native boundary observations and exact q scripts under `probe/base/` and `probe/head/`. "
                  "Each script substitutes local functions for external effects. Source file line numbers are unchanged. "
                  "Cite upstream lines using the side, relative path and line or the corresponding pinned GitHub blob link.\n\n"
                  f"Public project: {CASES['repository']}. Each snapshot contains its upstream MIT license.\n")
            (raw/"MATERIALS.md").write_text(info)
            atlas=raw.parent/"atlas"
            cmd=[installation/"qatlas","bundle","--repo",repo,"--base",base,"--head",head,"--out",atlas]
            if cache: cmd.extend(["--cache",cache])
            subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
            report=json.loads((atlas/"data/review.json").read_bytes())
            if analyzer is not None and report["analyzer"]!=analyzer:
                raise ValueError("Both cases must use the same Atlas analyzer")
            analyzer=report["analyzer"]
            rubric={}
            for question,answer in case["rubric"].items():
                cites=[]
                for side,path,line in case["citations"][question]:
                    if not 1<=line<=len((raw/side/path).read_bytes().splitlines()):
                        raise ValueError("Invalid pinned line citation")
                    cites.append(f"[{side} {path} line {line}]({CASES['repository']}/blob/{case[side]}/{path}#L{line})")
                rubric[question]=answer+" "+" · ".join(cites)
            cases.append(dict(name=case["name"],raw_dir=raw.relative_to(stage).as_posix(),
                              atlas_dir=atlas.relative_to(stage).as_posix(),rubric=rubric))
        (stage/"materials.json").write_bytes(encode(dict(schema_version=1,cases=cases,questions=CASES["questions"])))
        stage.rename(out)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--torq",required=True,type=Path)
    p.add_argument("--verify-native",metavar="Q_BINARY",help="Re-run the public pinned fragments on local, licensed q")
    p.add_argument("--out",type=Path,help="Create raw source and Atlas material directories for pilot.py prepare")
    p.add_argument("--atlas-install",type=Path,default=ROOT,help="Trusted Atlas checkout or extracted installation")
    p.add_argument("--cache",type=Path,help="Reusable Atlas parse cache")
    args=p.parse_args()
    if not args.verify_native and not args.out:
        p.error("Supply --out and/or --verify-native")
    if args.verify_native:
        actual=observe(args.torq.resolve(),args.verify_native)
        old=json.loads(CAPTURE.read_bytes())
        if actual["cases"]!=old["cases"]:
            raise ValueError("The native results differ from the recorded run")
        print("Repeated both pinned cases and all six scenario/side observations with q",actual["q"])
    if args.out:
        create_materials(args.torq.resolve(),args.out.resolve(),args.cache and args.cache.resolve(),args.atlas_install.resolve())
