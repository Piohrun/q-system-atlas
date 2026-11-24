/ Local synthetic observation driver for the unchanged public profiler.
.pvq.names:`.pv.inner`.pv.quote`.pv.routed`.pv.never;
.pvq.work:{(.pv.quote[;3] each -2 0 2;.pv.routed each 1 2;.pv.inner 2)};
.pvq.identity:{[n]
 v:value get n;
 `name`file`line`text!(string n;last "/" vs v[count[v]-3];v[count[v]-2];last v)};
.pvq.previous:.pvq.identity each .pvq.names;
.pvq.before:.pvq.work[];
.prof.LL:10;
.prof.prof .pvq.names;
.pvq.during:.pvq.work[];
.pvq.rows:.prof.data .pvq.names;
`:rows.json 0:enlist .j.j .pvq.rows;
.pvq.units:0!meta .pvq.rows;
.pvq.report:.prof.report .pvq.names;
.prof.unprof .pvq.names;
.pvq.after:.pvq.work[];
.pvq.restored:.pvq.previous~.pvq.identity each .pvq.names;
-1 .j.j `before`during`after`restored`functions`units`report`version`build!(.pvq.before;.pvq.during;.pvq.after;.pvq.restored;.pvq.previous;.pvq.units;.pvq.report;.z.K;string .z.k);
exit 0
