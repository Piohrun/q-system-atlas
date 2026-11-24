/ Both input phases use the same bounded worker; the parent controls sampling.
.sample.spin:{[phase]
 `:phase 0:enlist string phase;
 deadline:.z.p+0D00:00:02;
 total:0j;
 while[(.z.p<deadline)&not (`$"done",string phase) in key `:.; do[2000;total+:1]];
 total};
.route.a:{1+.sample.spin x};
.route.b:{2+.sample.spin x};
.route.left:{3+.route.a x};
.route.right:{4+.route.b x};
`:pid 0:enlist string .z.i;
.route.left 1;
.route.right 2;
exit 0
