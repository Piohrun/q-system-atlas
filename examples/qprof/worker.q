.risk.child:{[p] 2*p};
.risk.quote:{[p]
 / Ignore the synthetic adjustment for negative inputs
 raw:p+1;
 if[p<0;
   :0];
 / Two expressions complete as one qprof group here
 adjusted:.risk.child raw;fee:adjusted+3;
 spread:fee+
   4;
 repeated:spread+11;
 repeated:spread+12;
 repeated};
.risk.unused:{[v] 3*v};
.risk.always:{[v]
 if[0b;
   :100*v];
 v+1};
