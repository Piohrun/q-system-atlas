"""Write only the synthetic EOD fixture in new private scratch directories."""
import hashlib, json, shutil, subprocess, sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
PROTOCOL=json.loads((HERE/'protocol.json').read_bytes())
BASE='trade:([]px:101 202 303;sym:`B`A`B;qty:10 20 30;venue:`X`Y`X);'
NEW='trade:([]px:707 909;sym:`C`Z;qty:7 9;venue:`M`N);'
PRE='\n'.join([BASE,'scalar:17;','keyed:1!trade;', 'broken:([]sym:`B`A;bad:(1;enlist "a"));',
 'numbers:([]px:2 4;qty:7 9);', '.desk.trade:([]alternate:enlist 777);'])
READER='''z:@[{[x] system "l db";(1b;"")};0;{[e](0b;e)}];
readtab:{[t] @[ { [n]
 v:?[n;();0b;()];
 `name`columns`meta`rows!(string n;cols v;0!meta value n;v)
 };t;{[e] enlist[`error]!enlist e}]};
out:`ok`error`tables!(first z;last z;readtab each tables`.);
-1 "ATLAS ",.j.j out;
exit 0
'''
def run(folder,code,name):
 script=folder/(name+'.q')
 script.write_text(code)
 p=subprocess.run([shutil.which('q'),script,'-q'],cwd=folder,input=b'\\\\\n',stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=12)
 lines=p.stdout.decode(errors='replace').splitlines()
 rec=[x[6:] for x in lines if x.startswith('ATLAS ')]
 if p.returncode or len(rec)!=1:
  raise ValueError((name,p.returncode,p.stdout[:750]))
 return json.loads(rec[0])

def files(db):
 return {p.relative_to(db).as_posix():dict(bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest())
         for p in sorted(db.rglob('*')) if p.is_file()}

def run_case(root, spec):
 cid,call=spec['id'],spec['source']
 path=root/cid
 path.mkdir()
 db=path/'db'
 preamble=PRE
 if cid.startswith('repeat-'):
  prior=run(path,PRE+'\n.Q.dpft[`:db;2025.02.03;`sym;`trade];\n-1 "ATLAS ",.j.j 1b;\nexit 0\n','seed')
  assert prior
  preamble+='\n'+NEW
 if cid=='dynamic':
  preamble+='\n.eod.save:{[d;p;f;t]'+call+'};'
  call='.eod.save[`:db;2025.02.03;`sym;`trade]'
 if cid=='relative-namespace':
  preamble+='\n\\d .desk\nwrite:{[]'+call+'}\n\\d .\n'
  call='.desk.write[]'
 before=files(db)
 wrapped=preamble+'\nr:@[{[x](1b;'+call+')};0;{[e](0b;e)}];\n'+'''
 v:last r;
 out:`ok`q_type`result`q_version`q_release!(first r;type v;$[first[r];$[-11h=type v;string v;""];v];string .z.K;string .z.k);
 -1 "ATLAS ",.j.j out;
 exit 0
'''.replace('\n ','\n')
 receipt=run(path,wrapped,'writer')
 after=files(db)
 if db.is_dir():
  reader=run(path,READER,'reader')
  disk={}
  for p in sorted(db.rglob('.d')):
   lookup='readcol:{[h]@[{[n](1b;get n)};h;{[e](0b;e)}]};\n'
   # Fresh q process reads the directory's .d and root enumeration domains directly.
   disk[p.relative_to(db).as_posix()]=run(path,'-1 "ATLAS ",.j.j get `:'+p.relative_to(path).as_posix()+';\nexit 0\n','cold-dot-d')
  domains={}
  for p in sorted(db.iterdir()):
   if p.is_file():
    domains[p.name]=run(path,'-1 "ATLAS ",.j.j get `:'+p.relative_to(path).as_posix()+';\nexit 0\n','cold-domain')
 else: reader=None;disk={};domains={}
 return dict(id=cid,call=spec['source'],writer=receipt,before=before,after=after,
             changed=sorted(p for p in set(before)|set(after) if before.get(p)!=after.get(p)),
             cold_database=reader,column_lists=disk,domains=domains)

if __name__=='__main__':
 root=Path(sys.argv[1]).resolve()
 root.mkdir()
 all_rows=[]
 for spec in PROTOCOL['cases']:
  row=run_case(root,spec)
  all_rows.append(row)
  (root/'results.json').write_text(json.dumps(all_rows,sort_keys=True,indent=2)+'\n')
  print(spec['id'],row['writer']['ok'],row['writer']['result'],row['changed'],(row['cold_database'] or {}).get('error'),flush=True)
