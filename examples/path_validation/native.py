"""Count actual target body entries for seven independent synthetic q callers."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent


def capture(q):
    names=["brackets","curried","bare","eachBoth","eachBrackets","shadowEach","constructed"]
    rows=[]
    for name in names:
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            # Keep source positions stable while a parse error in one candidate is local to it.
            lines=(HERE/"worker.q").read_text().splitlines(keepends=True)
            for i,line in enumerate(lines):
                decl=line.partition(":")[0]
                if decl in names and decl!=name:
                    lines[i]="\n"
            (root/"case.q").write_text("".join(lines))
            args={"eachBoth":"(1 2;10 20)","eachBrackets":"(1 2;10 20)","shadowEach":"(1 2;10 20;{x-y})",
                  "constructed":"enlist 2"}.get(name,"2 5")
            script='''loaded:@[{[x]system "l case.q";(1b;"")};0;{[e](0b;e)}];
r:@[{[x](1b;(value first x) . last x)};(`.pathcheck.NAME;ARGS);{[e](0b;e)}];
v:last r;
out:`name`q_release`loaded`load_error`ok`hits`result_type`result`error!("NAME";string .z.k;first loaded;last loaded;first r;.pathcheck.hits;type v;$[first r;-3!v;""];$[first r;"";v]);
-1 .j.j out;
exit 0
'''.replace("NAME",name).replace("ARGS",args)
            result=subprocess.run([q,"-q"],input=script.encode(),cwd=root,capture_output=True,timeout=8,check=True)
            if result.stderr or len(result.stdout.splitlines())!=1:
                raise ValueError((name,result.stdout,result.stderr))
            rows.append(json.loads(result.stdout))
    return rows


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q",default="q")
    args=parser.parse_args()
    print(json.dumps(capture(args.q),sort_keys=True,indent=2))
