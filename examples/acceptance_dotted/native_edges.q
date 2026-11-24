\l queries.q
.dz.require:{[ok;label]if[not ok;'label];-1 "ATLAS-DOTTED ",label;:1b};
.dz.dot:`ts`ts.minute xcol ([]a:.dz.rows`ts;b:4 5);
.dz.require[(enlist `ts)~cols delete ts.minute from .dz.dot;"template delete removes the physical dotted field"];
.dz.require[(cols .dz.rows)~cols delete ts.minute from .dz.rows;"missing physical field leaves the base intact"];
.dz.require[(enlist `ts)~cols ![.dz.dot;();0b;enlist `ts.minute];"functional delete removes the physical dotted field"];
.dz.g:?[.dz.rows;enlist (>;`ts.hh;11);(enlist `d)!enlist `ts.date;(enlist `q)!enlist (sum;`qty)];
.dz.require[((enlist 2024.05.02)~(key .dz.g)`d)&(enlist 4)~(value .dz.g)`q;"functional predicate and group use timestamp components"];
.dz.require[6 12~(?[.dz.rows;();0b;(enlist `v)!enlist (*;`qty;`.dz.rate)])`v;"functional lookup uses the absolute namespace value"];
.dz.require[20 40~(?[.dz.rows;();0b;(enlist `v)!enlist (.dz.scale;`qty)])`v;"functional operator can be a namespace function value"];
.dz.require[20 40~(?[.dz.rows;();0b;(enlist `v)!enlist (`.dz.scale;`qty)])`v;"functional operator can be a namespace function name"];
touched:0;
getRows:{[]touched+:1;.dz.rows}
\t:0 out:select v:ts.minute from getRows[]
.dz.require[(0=touched)&not `out in key `.;"zero timed executions skip the query and assignment"];
\t:1 out:select v:ts.minute from getRows[]
.dz.require[(1=touched)&10:15 13:20~out`v;"one timed execution reads both timestamp components"];
-1 "ATLAS-DOTTED-VERSION ",string[.z.K]," ",string .z.k;
exit 0
