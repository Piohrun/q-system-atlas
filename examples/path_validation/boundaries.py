"""Run predeclared known-arity, returned-function and held-projection boundaries."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent


def capture(q):
    rows=[]
    for name in json.loads((HERE/"followup.json").read_bytes())["cases"]:
        with TemporaryDirectory() as folder:
            p=Path(folder)
            (p/"boundaries.q").write_bytes((HERE/"boundaries.q").read_bytes())
            args="enlist 2" if name=="stillShort" else "2 5"
            program='''system "l boundaries.q";
r:@[{[x](1b;(value first x) . last x)};(`.bound.NAME;ARGS);{[e](0b;e)}];
v:last r;
out:`function`ok`type`value`target`maker`anonymous!("NAME";first r;type v;-3!v;.bound.targetHits;.bound.makerHits;.bound.anonymousHits);
-1 .j.j out;
exit 0
'''.replace("NAME",name).replace("ARGS",args)
            result=subprocess.run([q,"-q"],input=program.encode(),cwd=p,capture_output=True,timeout=8,check=True)
            if result.stderr or len(result.stdout.splitlines())!=1:
                raise ValueError((name,result.stdout,result.stderr))
            rows.append(json.loads(result.stdout))
    return rows


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--q",default="q")
    print(json.dumps(capture(p.parse_args().q),sort_keys=True,indent=2))
