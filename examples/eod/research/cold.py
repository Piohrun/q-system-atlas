from pathlib import Path
import json
from probe import run

def independent(place):
 db=place/'db'
 if not db.is_dir():return []
 outcome=[]
 for meta in sorted(db.rglob('.d')):
  rel=meta.parent.relative_to(db).as_posix()
  if not all(c.isalnum() or c in '.-/_' for c in rel):
   raise ValueError('unexpected synthetic path')
  script='''p:system "cd";
 loadok:@[{[x]system "l db";1b};0;{[e]0b}];
 prefix:p,"/db/RELPATH/";
 info:{[f] @[ {[f] v:get hsym `$prefix,string f;t:type v; `name`q_type`attr`enum_domain`count!(string f;t;string attr v;$[t within 20 76h;string key v;""];count v) };f;{[e] enlist[`error]!enlist e}]};
 cn:get hsym `$prefix,".d";
 out:`loaded`columns!(loadok;info each cn);
 -1 "ATLAS ",.j.j out;
 exit 0
'''.replace('RELPATH',rel).replace('\n ','\n')
  result=run(place,script,'cold-column-metadata')
  outcome.append(dict(table_dir=rel,**result))
 return outcome

if __name__=='__main__':
 import sys
 directory=Path(sys.argv[1]).resolve()
 samples={d.name:independent(d) for d in sorted(directory.iterdir()) if d.is_dir()}
 (directory/'physical-column-metadata.json').write_text(json.dumps(samples,sort_keys=True,indent=2)+'\n')
 print('cold-readable tables',sum(len(v) for v in samples.values()),'cold samples',len(samples))
