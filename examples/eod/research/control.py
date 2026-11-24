from pathlib import Path
import json, sys
from probe import run,files,READER,BASE

HERE=Path(__file__).resolve().parent

def main(root):
 root.mkdir()
 cases=[]
 def test(name,setup,call,init=None):
  place=root/name
  place.mkdir()
  db=place/'db'
  if init:init(place)
  before=files(db)
  code=setup+'\n'+'''
 qmissing:@[{[x]`type`count`columns!(type x;count x;$[98h=type x;cols x;()])};`. `notDeclared;{[e] enlist[`error]!enlist e}];
 r:@[{[x](1b;CALL)};0;{[e](0b;e)}];
 v:last r;
 answer:`ok`result`root_missing_lookup`tables!(first r;$[first[r];$[-11h=type v;string v;""];v];qmissing;{[name]`name`rows!(string name;count value name)} each tables `.);
 -1 "ATLAS ",.j.j answer;
 exit 0
'''.replace('CALL',call).replace('\n ','\n')
  out=run(place,code,'writer')
  after=files(db)
  cold=run(place,READER,'reader') if db.is_dir() else None
  changed=sorted(p for p in set(before)|set(after) if before.get(p)!=after.get(p))
  cases.append(dict(id=name,before=before,after=after,changed=changed,writer=out,cold=cold))
  print(name,out['ok'],out['result'],out['root_missing_lookup'],out['tables'],changed,flush=True)
 def collide(place):
  (place/'db/2025.02.03/trade/qty').mkdir(parents=True)
  (place/'db/2025.02.03/trade/qty/sentinel').write_bytes(b'held')
 def prior(place):
  run(place,BASE+'\n.Q.dpt[`:db;2025.02.03;`trade];\n-1 "ATLAS true";\nexit 0\n','seed')
 for name,setup in [('missing-no-application',''),('missing-first-scalar','firstScalar:17;'),
                    ('missing-first-table','unrelated:([]zz:7 9;qq:`A`B);'),('missing-first-numeric','unrelated:([]zz:7 9);')]:
  test(name,setup,'.Q.dpt[`:db;2025.02.03;`notDeclared]')
 for name,kind in [('function','({x};{x+1})'),('dict','((enlist `a)!enlist 1;(enlist `c)!enlist 2)'),
                   ('deep','((1 2;`a`b);(2.2;enlist "word"))')]:
  test('complex-'+name,'broken:([]sym:`B`A;bad:'+kind+');','.Q.dpt[`:db;2025.02.03;`broken]')
 test('colliding-directory',BASE,'.Q.dpft[`:db;2025.02.03;`sym;`trade]',collide)
 test('drop-column-overwrite','trade:([]sym:`C`D;px:80 90);','.Q.dpt[`:db;2025.02.03;`trade]',prior)
 test('save-all-local',BASE+'\nquote:([]sym:`X`Y;bid:11 12);\n.desk.hidden:([]sym:`X`Y;price:22 33);',
      '.Q.hdpf[`::;`:db;2025.02.03;`sym]')
 (root/'controls.json').write_text(json.dumps(cases,sort_keys=True,indent=2)+'\n')

if __name__=='__main__': main(Path(sys.argv[1]).resolve())
