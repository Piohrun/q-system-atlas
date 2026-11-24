/ Driver for the pinned external qprof, run in a disposable process.
system "l worker.q";
.qpa.names:`.risk.child`.risk.quote`.risk.unused`.risk.always;
.qpa.run:{(.risk.quote each -2 2 3;.risk.always each 1 2)};
.qpa.identity:{[n]
 v:value get n;
 `name`file`line`text!(string n;last "/" vs v[count[v]-3];v[count[v]-2];last v)};
.qpa.before:.qpa.run[];
.qpa.identityBefore:.qpa.identity each .qpa.names;
.prof.LL:12;
.prof.prof .qpa.names;
.qpa.during:.qpa.run[];
`:rows.json 0:enlist .j.j .prof.data .qpa.names;
.prof.unprof .qpa.names;
.qpa.after:.qpa.run[];
.qpa.restored:.qpa.identityBefore~.qpa.identity each .qpa.names;
-1 .j.j `identities`before`during`after`restored`runtime`release`displayLimit!(.qpa.identityBefore;.qpa.before;.qpa.during;.qpa.after;.qpa.restored;.z.K;string .z.k;.prof.LL);
exit 0
