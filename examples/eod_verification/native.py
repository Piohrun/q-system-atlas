"""Compare local q EOD helper results with physical hashes and independent fresh q readers."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
EARLY = "2040.01.02"
LATE = "2040.01.03"
PRIMITIVES = """
.evprobe.safe:{[f] @[{[fn] (enlist `ok)!enlist fn[]};f;{[e] (enlist `error)!enlist e}]}
.evprobe.box:{[v] $[0h=type v;(`qtype`member_types)!(0h;type each v);(`qtype`text)!(type v;string v)]}
"""


def qrun(q, cwd, code):
    # The q program executes in an isolated temporary working directory. Every invocation is a new process.
    script = cwd / "verify.q"
    script.write_text(code+"\nexit 0\n")
    result = subprocess.run([q,script.name,"-q"],cwd=cwd,capture_output=True,text=True,timeout=12)
    if result.returncode or result.stderr:
        raise RuntimeError(result.stderr+result.stdout)
    return json.loads(result.stdout)


def write(q, cwd, setup, action, source=None):
    (cwd/"sites.q").write_bytes(source if source is not None else (HERE/"sites.q").read_bytes())
    return qrun(q,cwd,"\\l sites.q\n"+PRIMITIVES+setup+"\n-1 .j.j .evprobe.safe {[] .evprobe.box "+action+"};")


def inventory(cwd):
    root = cwd/"db"
    records = {}
    if root.exists():
        for path in sorted(root.rglob("*")):
            if path.is_file():
                data = path.read_bytes()
                records[path.relative_to(root).as_posix()] = dict(bytes=len(data),sha256=sha256(data).hexdigest())
    return records


def read(q, cwd, date=EARLY, table="trades"):
    # Read exact splayed files, separately from a loaded-HDB query. q's get on a directory is not a .d check.
    folder = f"`:db/{date}/{table}/"
    domain = 'sym:get `:db/sym;\n' if (cwd/"db/sym").is_file() else ""
    body = PRIMITIVES + domain + f"""
.evprobe.dir:{folder};
.evprobe.raw:{{[] t:get .evprobe.dir;(`type`cols`meta`rows)!(type t;cols t;0!meta t;0!t)}};
.evprobe.schema:{{[] get {folder}.d}};
.evprobe.col:{{[n] y:get .Q.dd[.evprobe.dir;n];(`name`qtype`attribute`domain)!(n;type y;attr y;$[(type y)within 20 76h;key y;`])}};
.evprobe.physical:{{[] .evprobe.col each .evprobe.schema[]}};
-1 .j.j (`raw`directory_columns`physical)!(.evprobe.safe .evprobe.raw;.evprobe.safe .evprobe.schema;.evprobe.safe .evprobe.physical);
"""
    return qrun(q,cwd,body)


def hdb(q, cwd, build_views=False):
    return qrun(q,cwd,PRIMITIVES+'system "l db";\n'+('.Q.bv[];\n' if build_views else '')+f"""
.evprobe.selection:{{[] a:select from trades where date={EARLY};(`cols`meta`count`rows)!(cols a;0!meta a;count a;0!a)}};
-1 .j.j .evprobe.safe .evprobe.selection;
""")


def snapshot(q, root):
    result = dict(files=inventory(root),reader=read(q,root))
    if EARLY+"/trades/.d" in result["files"]:
        result["hdb"] = hdb(q,root)
    return result


def run(q):
    with TemporaryDirectory() as tmp:
        base=Path(tmp)
        from cases import project
        repo=base/"committed-source"
        old,head=project(repo)
        committed={rev:subprocess.check_output(["git","-C",repo,"show",rev+":sites.q"]) for rev in (old,head)}
        assert committed[head]==(HERE/"sites.q").read_bytes()
        version=qrun(q,base,'-1 .j.j (`version`date)!(.z.K;string .z.k);')
        data={}
        for label in ("overwrite","blocked-column","nested","absent","inert"):
            root=base/label
            root.mkdir()
            if label=="overwrite":
                first=write(q,root,'trades:([]sym:`EUR`GBP;qty:1 2;retired:8 9);',
                            f'.ev.dynamic[`:db;{EARLY};`trades]')
                initial=snapshot(q,root)
                second=write(q,root,'trades:([]sym:enlist `CHF;qty:enlist 4);',
                             f'.ev.dynamic[`:db;{EARLY};`trades]')
                data[label]=dict(first=first,before=initial,second=second,after=snapshot(q,root),hdb=hdb(q,root))
            elif label in ("blocked-column","nested"):
                if label=="blocked-column":
                    (root/"db"/EARLY/"trades"/"blocked").mkdir(parents=True)
                    setup='trades:([]sym:`EUR`GBP;qty:4 5;blocked:6 7);'
                else:
                    setup='trades:([]sym:`EUR`GBP;qty:4 5;bad:(enlist 1;(1;2 3)));'
                before=snapshot(q,root)
                outcome=write(q,root,setup,'.ev.literal[]')
                data[label]=dict(before=before,outcome=outcome,after=snapshot(q,root))
            elif label=="absent":
                first=write(q,root,'anchor:([]n:enlist 1);',f'.ev.dynamic[`:db;{EARLY};`anchor]')
                second=write(q,root,'anchor:([]n:enlist 2);',f'.ev.dynamic[`:db;{LATE};`anchor]')
                third=write(q,root,'trades:([]prototype:enlist 47;unrelated:enlist 99);',f'.ev.dynamic[`:db;{LATE};`trades]')
                data[label]=dict(writes=[first,second,third],files=inventory(root),early=read(q,root),late=read(q,root,LATE),
                                 direct=hdb(q,root),virtual=hdb(q,root,True))
            elif label=="inert":
                before=inventory(root)
                result=write(q,root,'trades:([]sym:`GBP`EUR;qty:12 7);', '(.ev.plan[];.ev.defer[];.ev.skipped[];.ev.text[];.ev.other[])')
                after=inventory(root)
                setup='trades:([]sym:`GBP`EUR;qty:12 7);'
                actual=write(q,root,setup,f'.ev.dynamic[`:db;{EARLY};`trades]')
                written=snapshot(q,root)
                sorted_result=write(q,root,setup,'.ev.literal[]')
                data[label]=dict(before=before,outcome=result,after=after,actual=actual,written=written,
                                 sorted_result=sorted_result,sorted_after=snapshot(q,root))
        for label in ("root-a","root-b"):
            (base/label).mkdir()
            data[label] = dict(before=snapshot(q,base/label))
        # One live q process writes to two directories using the same relative handle. A fresh process then reopens root A.
        (base/"sites.q").write_bytes((HERE/"sites.q").read_bytes())
        command = "\\l sites.q\n" + PRIMITIVES
        for variable,label,value in (("one","root-a",41),("two","root-b",87)):
            node=label if variable=="one" else "../"+label
            command+=f'system "cd {node}";\ntrades:([]sym:enlist `USD;qty:enlist {value});\n'
            command+=f'.evprobe.{variable}:.evprobe.safe {{[] .evprobe.box .ev.dynamic[`:db;{EARLY};`trades]}};\n'
        outcomes=qrun(q,base,command+'-1 .j.j (.evprobe.one;.evprobe.two);')
        assert len(outcomes) == 2
        for label,outcome in zip(("root-a","root-b"),outcomes):
            data[label].update(outcome=outcome,**snapshot(q,base/label))
        first=base/"root-a"
        before=snapshot(q,first)
        outcome=write(q,first,'trades:([]sym:enlist `USD;qty:enlist 56);',f'.ev.dynamic[`:db;{EARLY};`trades]')
        data["root-a-restarted"]=dict(before=before,outcome=outcome,**snapshot(q,first))
        assert data["root-b"]["reader"] == read(q,base/"root-b")
        older=base/"old-source"
        older.mkdir()
        before=snapshot(q,older)
        action = write(q,older,'trades:([]sym:enlist `OLD;qty:enlist 33);',f'.ev.dynamic[`:db;{EARLY};`trades]',committed[old])
        data["base-native"]=dict(before=before,outcome=action,**snapshot(q,older))
        bound={name:dict(revision=rev,source_sha256=sha256(committed[rev]).hexdigest(),
                         blob=subprocess.check_output(["git","-C",repo,"rev-parse",rev+":sites.q"],text=True).strip())
               for name,rev in (("base",old),("head",head))}
        return dict(runtime=version,source_revisions=bound,protocol_sha256=sha256((HERE/"protocol.json").read_bytes()).hexdigest(),
                    source_sha256=sha256((HERE/"sites.q").read_bytes()).hexdigest(),cases=data)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q",default="q")
    print(json.dumps(run(parser.parse_args().q),sort_keys=True,indent=2))
