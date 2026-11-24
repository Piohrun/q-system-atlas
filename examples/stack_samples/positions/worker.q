/ Two independent callers share the same busy synthetic workload.
.sample.spin:{[phase]
 `:phase 0:enlist string phase;
 deadline:.z.p+0D00:00:02;
 total:0j;
 while[(.z.p<deadline)&not (`$"done",string phase) in key `:.; do[2000;total+:1]];
 total};
.sample.branch:{[phase]
 if[phase=1;"£";:1+.sample.spin phase];
 "été";2+.sample.spin phase};
.sample.left:{.sample.branch x};
.sample.right:{.sample.branch x};
`:pid 0:enlist string .z.i;
.sample.left 1;
.sample.right 2;
exit 0
