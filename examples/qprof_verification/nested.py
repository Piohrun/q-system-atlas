"""Exercise three identical clipped conditional prefixes, two closed groups and one interior branch."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from capture import HERE, PROFILER, digest, fixture_git, save


def project(repo):
    git=fixture_git(repo)
    (repo/"nested.q").write_bytes((HERE/"nested.q").read_bytes())
    git("add","nested.q")
    git("commit","-qm","Observe repeated nested conditional prefixes")
    return git("rev-parse","HEAD")


def capture(binary,upstream,dest):
    dest.mkdir()
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        repo=root/"app"
        rev=project(repo)
        prof=root/"prof.q"
        prof.write_bytes(subprocess.check_output(["git","-C",upstream,"show",PROFILER+":prof.q"]))
        code="""system "l nested.q";
.nm.before:.pv.twice each 0 12 21;
.nm.original:value .pv.twice;
.prof.LL:8;
.prof.prof enlist `.pv.twice;
.nm.during:.pv.twice each 0 12 21;
`:rows.json 0:enlist .j.j .prof.data enlist `.pv.twice;
.prof.unprof enlist `.pv.twice;
.nm.after:.pv.twice each 0 12 21;
.nm.file:last "/" vs .nm.original[count[.nm.original]-3];
.nm.line:.nm.original[count[.nm.original]-2];
-1 .j.j `before`during`after`file`line`original`restored`q`build!(.nm.before;.nm.during;.nm.after;.nm.file;.nm.line;last .nm.original;.nm.original~value .pv.twice;.z.K;string .z.k);
exit 0
"""
        proc=subprocess.run([binary,prof,"-q"],input=code.encode(),cwd=repo,capture_output=True,check=True,timeout=20)
        assert not proc.stderr
        data=json.loads(proc.stdout)
        assert data["before"]==data["during"]==data["after"]==[0,3,5] and data["restored"]
        (dest/"native.json").write_bytes(proc.stdout)
        (dest/"rows.json").write_bytes((repo/"rows.json").read_bytes())
        save(dest/"capture.json",dict(kind="atlas-qprof",schema_version=1,run_id="nested-prefix",process="branch-worker",
             scenario="three signed threshold cases",revision=rev,data_sha256=digest(dest/"rows.json"),profiler_revision=PROFILER,
             runtime=f'q {data["q"]} {data["build"]}',display_limit=8,
             sources=[dict(file="nested.q",path="nested.q",sha256=digest(repo/"nested.q"))],
             functions=[dict(name=".pv.twice",file=data["file"],line=data["line"],text_sha256=sha256(data["original"].encode()).hexdigest())]))


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("--dest",type=Path,required=True)
    cli.add_argument("--profiler-repo",type=Path,required=True)
    cli.add_argument("--q",default="q")
    opt=cli.parse_args()
    capture(opt.q,opt.profiler_repo,opt.dest)
