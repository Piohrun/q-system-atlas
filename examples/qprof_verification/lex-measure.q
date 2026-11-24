/ A separate observation of profiler-induced effects on string contents.
.pvq.names:`.pv.literalraw`.pv.escaped`.pv.spaces`.pv.wrapped;
.pvq.one:{(get x)[]};
.pvq.identity:{[n]
 v:value get n;
 `name`file`line`text!(string n;last "/" vs v[count[v]-3];v[count[v]-2];last v)};
.pvq.previous:.pvq.identity each .pvq.names;
.pvq.before:.pvq.one each .pvq.names;
.prof.LL:10;
.prof.prof .pvq.names;
.pvq.during:.pvq.one each .pvq.names;
.pvq.rows:.prof.data .pvq.names;
`:rows.json 0:enlist .j.j .pvq.rows;
.pvq.units:0!meta .pvq.rows;
.pvq.report:.prof.report .pvq.names;
.prof.unprof .pvq.names;
.pvq.after:.pvq.one each .pvq.names;
.pvq.restored:.pvq.previous~.pvq.identity each .pvq.names;
-1 .j.j `before`during`after`restored`functions`units`report`version`build!(.pvq.before;.pvq.during;.pvq.after;.pvq.restored;.pvq.previous;.pvq.units;.pvq.report;.z.K;string .z.k);
exit 0
