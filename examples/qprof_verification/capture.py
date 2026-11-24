"""Capture a native qprof experiment on the same synthetic source under LF, CRLF and runtime replacement."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import fixture_git


PROFILER = "4d48be20f093337f0d88f842a0b1565b8abbb95c"


def save(path, value):
    path.write_text(json.dumps(value,sort_keys=True,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fixture(repo):
    git = fixture_git(repo)
    (repo/".gitattributes").write_text("*.q -text\n")
    lexical = (HERE/"lexical.q").read_bytes()
    (repo/"lexical.q").write_bytes(lexical)
    original = (HERE/"worker.q").read_bytes()
    (repo/"worker.q").write_bytes(original)
    git("add",".")
    git("commit","-qm","Calculate the synthetic adjusted quote using LF")
    base = git("rev-parse","HEAD")
    (repo/"worker.q").write_bytes(original.replace(b"price+4}",b"price+5}").replace(b"\n",b"\r\n"))
    (repo/"lexical.q").write_bytes(lexical.replace(b"\n",b"\r\n"))
    git("commit","-qam","Change a routing fee and use CRLF")
    return {"base":base,"head":git("rev-parse","HEAD")}


def capture(binary, upstream, dest):
    dest.mkdir()
    profiler = subprocess.check_output(["git","-C",upstream,"show",PROFILER+":prof.q"])
    profiler_blob = subprocess.check_output(["git","-C",upstream,"rev-parse",PROFILER+":prof.q"],text=True).strip()
    with TemporaryDirectory() as temp:
        tmp = Path(temp)
        (tmp/"prof.q").write_bytes(profiler)
        sample = subprocess.run([binary,"-q"],cwd=tmp,input=b'-1 .j.j (0Nn;-0D00:00:00.000000001;0D00:00:00.000000001);\nexit 0\n',
                                capture_output=True,check=True,timeout=12)
        assert not sample.stderr
        (dest/"duration-examples.json").write_bytes(sample.stdout)
        repo = tmp/"app"
        refs = fixture(repo)
        summary = {}
        for run,side in (("lf","base"),("crlf","head"),("replaced","head"),("clipped-spaces","head"),
                         ("lexical-lf","base"),("lexical-crlf","head")):
            rev = refs[side]
            subprocess.run(["git","-C",repo,"checkout","--quiet","--detach",rev],check=True)
            lexical = run.startswith("lexical-")
            filename = "lexical.q" if lexical else "worker.q"
            source = (repo/filename).read_bytes()
            statements = [f'system "l {filename}";']
            if run in ("replaced","clipped-spaces"):
                # Reload different bytes at exactly the same runtime pathname, then restore the committed file.
                (repo/"expected.qbytes").write_bytes(source)
                changed = source.replace(b"price+5}",b"price+500}") if run=="replaced" else source.replace(b'"a  b"',b'"a b"')
                assert changed != source
                (repo/"changed.qbytes").write_bytes(changed)
                statements += ['`:worker.q 1:read1 `:changed.qbytes;', 'system "l worker.q";', '`:worker.q 1:read1 `:expected.qbytes;']
            driver = "lex-measure.q" if lexical else "measure.q"
            (repo/"measure.q").write_bytes((HERE/driver).read_bytes())
            statements += ['system "l measure.q";','exit 2']
            result = subprocess.run([binary,tmp/"prof.q","-q"],cwd=repo,input=("\n".join(statements)+"\n").encode(),
                                    capture_output=True,timeout=25)
            if result.returncode or result.stderr:
                raise RuntimeError((result.stderr+result.stdout).decode(errors="replace"))
            assert (repo/filename).read_bytes()==source
            raw = json.loads(result.stdout)
            assert raw["restored"] and raw["before"]==raw["after"]
            if lexical:
                assert raw["before"]==["a\tb","a\tb","a  b",3]
                assert raw["during"]==["a b","a\tb","a  b",3]
            else:
                length = 3 if run=="clipped-spaces" else 4
                expected = [(n*n+length) if n<0 else 2*(n*n+length+(10 if n>1 else 0)) for n in (-2,0,2)]
                offset = 500 if run=="replaced" else 4 if side=="base" else 5
                assert raw["before"]==raw["during"]==[expected,[1+offset,2+offset],4+length], (run,raw["before"])
            out = dest/run
            out.mkdir()
            (out/"native.json").write_bytes(result.stdout)
            (out/"rows.json").write_bytes((repo/"rows.json").read_bytes())
            functions = [dict(name=f["name"],file=f["file"],line=f["line"],text_sha256=sha256(f["text"].encode()).hexdigest())
                         for f in raw["functions"]]
            metadata = dict(kind="atlas-qprof",schema_version=1,run_id=run,process="quote-reader",scenario="literal and escaped whitespace" if lexical else "three signed prices and two fixed routing checks",
                            revision=rev,profiler_revision=PROFILER,runtime=f'q {raw["version"]} {raw["build"]}',display_limit=10,
                            data_sha256=digest(out/"rows.json"),functions=functions,
                            sources=[dict(file=filename,path=filename,sha256=digest(repo/filename))])
            save(out/"capture.json",metadata)
            summary[run] = {"raw_sha256":digest(out/"rows.json"),"source_sha256":digest(repo/filename),"revision":rev,
                            "rows":len(json.loads((out/"rows.json").read_bytes())),"before":raw["before"],"during":raw["during"],"after":raw["after"],"restored":raw["restored"]}
    save(dest/"receipt.json",dict(profiler_revision=PROFILER,profiler_blob=profiler_blob,profiler_sha256=sha256(profiler).hexdigest(),
                                  protocol_sha256=digest(HERE/"protocol.json"),runs=summary))


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("--q",default="q")
    cli.add_argument("--profiler-repo",type=Path,required=True)
    cli.add_argument("--dest",type=Path,required=True)
    opt=cli.parse_args()
    capture(opt.q,opt.profiler_repo,opt.dest)
