\d .startx
ck:{if[not x;'"startup oracle"]}
table:([]n:`long$());
failfn:{[a]'a};
result:42;
ptr:`.startx.table;
via_name:`.startx.table upsert enlist 1;
by_value:table upsert enlist 2;
ck[(enlist 1)~table`n];
ck[1 2~by_value`n];
stored:`.startx.savedValue set 9;
ck[9~.startx.savedValue];
enabled:0b;
if[enabled;`.startx.table upsert enlist 3;never_open:hopen getenv "ATLAS_DISABLED_HANDLE"];
ck[(enlist 1)~table`n];
if[0b;`.startx.table upsert enlist 12];
ck[(enlist 1)~table`n];
ok:@[{[v]v};9;{[err]`.startx.table upsert enlist 4}];
ck[(enlist 1)~table`n];
onerror:@[{[v]'v};"fault";{[err]`.startx.table upsert enlist 5}];
ck[1 5~table`n];
takepartial:upsert[`.startx.table;];
ck[1 5~table`n];
\d .
dependency:10;
counter:0;
.startx.clock:0;
.startx.bump:{[].startx.clock+:1;.startx.clock};
startupview::dependency;.startx.bump[]
.startx.ck[0~.startx.clock];
.startx.ck[1~startupview];
.startx.ck[1~startupview];
dependency:20;
.startx.ck[1~.startx.clock];
.startx.ck[2~startupview];
root_table:([]n:3 4);
qview::select doubled:2*n from root_table
quietview::select doubled:2*n from root_table;
.startx.ck[6 8~qview`doubled];
.startx.ck[101h=type quietview];
-1 "15 native startup, trap, table-value, projection and view checks passed";
exit 0
