/ Explicit synthetic replay. Store schemas and equality counts without row payloads.
.fkp.instance:"q-",string[.z.i],"-",string .z.p;
.fkp.serial:0;
.fkp.run:getenv `ATLAS_FK_RUN;
.fkp.role:getenv `ATLAS_FK_ROLE;
.fkp.allow:`.fk.rows`fkPeopleA`fkPeopleB`fkAreaEast`fkAreaWest;
.fkp.schema:{[name]
 tab:get name;
 :`name`keys`columns`fkeys!(name;keys tab;0!meta tab;fkeys tab)};
.fkp.stamp:{[number;phase;fn]
 :`run`role`instance`window`phase`utc`fn`body`tables!(.fkp.run;.fkp.role;.fkp.instance;number;phase;string .z.p;fn;string get fn;.fkp.schema each .fkp.allow)};
.fkp.fail:{[reason]:(`ok`reason)!(0b;reason)};
.fkp.expected:{[table;selector;limit]
 fields:`$"." vs string selector;
 if[2>count fields;:.fkp.fail "ordinary field"];
 current:table;
 ids:til limit&count get table;
 while[1<count fields;
  src:get current; k:first fields;
  if[not k in key fkeys src;:.fkp.fail "no foreign key"];
  target:(fkeys src)k;
  if[not target in .fkp.allow;:.fkp.fail "remote table outside capture"];
  parent:get target; parentKeys:keys parent;
  if[1<>count parentKeys;:.fkp.fail "expected one remote key"];
  if[20h>type (0!src)[k];:.fkp.fail "source column is not enumerated"];
  vals:value (0!src)[k];
  targetKeys:(key parent)first parentKeys;
  if[(count targetKeys)<>count distinct targetKeys;:.fkp.fail "duplicate remote keys"];
  need:vals ids;
  if[any null need;:.fkp.fail "null input key"];
  ids:targetKeys?need;
  if[any ids=count targetKeys;:.fkp.fail "missing remote key"];
  current:target;fields:1_fields];
 if[not first[fields] in cols get current;:.fkp.fail "missing remote column"];
 :`ok`values!(1b;((0!get current)[first fields])ids)};
.fkp.return:{[fn;column]
 obj:fn[];
 :`ok`values!(1b;obj column)};
.fkp.onError:{[e]:.fkp.fail "native q error"};
.fkp.observe:{[fn;table;selector;output;beforeQuery;afterQuery]
 .fkp.serial+:1;
 w:.fkp.serial;
 before:.fkp.stamp[w;`before;fn];
 want:.fkp.expected[table;selector;16];
 beforeQuery[];
 obj:get fn;
 seen:.[.fkp.return;(obj;output);.fkp.onError];
 n:$[seen`ok;count seen`values;0];
 size:count get table;
 cmp:`source_rows`returned_rows`sampled`matching`actual_type`comparison_type`lookup`returned!(size;n;0;0;0h;0h;$[want`ok;"matched keys";want`reason];$[seen`ok;"ok";seen`reason]);
 if[(seen`ok)&want`ok;
  actual:(16&n)#seen`values; target:want`values;
  cmp[`sampled]:count target;cmp[`actual_type]:type actual;cmp[`comparison_type]:type target;
  if[(0<count target)&(count actual)=count target;cmp[`matching]:sum actual~'target]];
 event:`run`role`instance`window`phase`utc`fn`body`comparison!(.fkp.run;.fkp.role;.fkp.instance;w;`query;string .z.p;fn;string obj;cmp);
 afterQuery[];
 after:.fkp.stamp[w;`after;fn];
 :-1 .j.j `selector`table`output`before`query`after!(selector;table;output;before;event;after)};
