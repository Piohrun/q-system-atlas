/ The callback accepts one fixed tuple protocol. All prices are synthetic.
.epoch.book:([]price:`long$());
.epoch.errors:0j;
.epoch.apply:{[px]
 if[not -7h=type px;'`badPrice];
 if[px<0;'`badPrice];
 `.epoch.book insert enlist px;
 count .epoch.book};
.epoch.reject:{[err]
 .epoch.errors+:1;
 err};
.epoch.handle:{[m] @[.epoch.apply;m 3;.epoch.reject]};
.z.pg:{[m]
 if[not (0h=type m)&4=count m;'`shape];
 if[not (first m) in `trade`quietTrade;'`method];
 .epoch.handle m};
if["recorded"~last .z.x;system "l sink-probe.q"];
system "p 127.0.0.1:0W";
-1 string system "p";
