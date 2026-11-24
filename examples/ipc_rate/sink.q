/ Fresh disposable worker. A business key can be retried once with the same value.
.ipcrate.ids:`long$();
.ipcrate.values:`long$();
.ipcrate.retries:0j;
.ipcrate.apply:{[m]
 id:m 1;v:m 2;
 if[id=(1+count .ipcrate.ids);.ipcrate.ids,:id;.ipcrate.values,:v;:id];
 if[(count .ipcrate.ids)<>id;'`unexpectedKey];
 if[v<>last .ipcrate.values;'`retryValue];
 .ipcrate.retries+:1;
 neg id};
.ipcrate.receive:.ipcrate.apply;
.ipcrate.report:{[] -1 .j.j `ids`values`retries!(.ipcrate.ids;.ipcrate.values;.ipcrate.retries)};
.z.pg:{[m]
 if[m~enlist `ready;:`ready];
 if[not (0h=type m)&4=count m;'`shape];
 if[not `trade~first m;'`method];
 .ipcrate.receive m};
if[not "plain"~first .z.x;system "l receiver-probe.q";.atlasbuf.init["J"$last .z.x]];
system "p 127.0.0.1:0W";
-1 string system "p";
