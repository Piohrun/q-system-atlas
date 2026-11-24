.obs.origin:.z.p;
.obs.rows:();
.obs.saved:.z.ts;
.obs.mark:{[code] .obs.rows,:enlist (code;"j"$(.z.p-.obs.origin);"j"$system "t");};
.obs.callback:{[stamp]
  requested:"j"$system "t";
  before:"j"$(.z.p-.obs.origin);
  .obs.saved stamp;
  after:"j"$(.z.p-.obs.origin);
  .obs.rows,:enlist (1j;before;requested);
  .obs.rows,:enlist (2j;after;requested);
  if[0=system "t";.obs.mark[3j]];
  :()};
.z.ts:.obs.callback;
