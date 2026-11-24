\l queries.q
.j.require:{[ok;label]if[not ok;'label];-1 "ATLAS-JOIN ",label;:1b};
.j.require["type"~@[ {[]ej[`id;.j.left;`.j.equi]};();{[e]e}];"right symbol rejected by ej"];
.j.require["type"~@[ {[]ej[`id;`.j.left;`.j.equi]};();{[e]e}];"two symbol operands rejected by ej"];
.j.require[104h=type aj[`id`ts;.j.left];"two-argument aj is a projection"];
.j.require[104h=type ej[`id;.j.left];"two-argument ej is a projection"];
.joinScope.aj:{[a;b;c]99};
.joinScope.ej:{[a;b;c]88};
\d .joinScope
callAsOf:{[]aj[`id`ts;.j.left;.j.asof]}
callEqui:{[]ej[`id;.j.left;.j.equi]}
\d .
.j.require[80 90~(.joinScope.callAsOf[])`px;"bare aj uses q's built-in despite same namespace spelling"];
.j.require[80 81 90~(.joinScope.callEqui[])`px;"bare ej uses q's built-in despite same namespace spelling"];
.j.require[99~.joinScope.aj[1;2;3];"fully qualified custom function remains distinct"];
.j.asof:update px:0N from select from .j.asof where id=1;
.j.require[0N 22~(aj[`id`ts;.j.left;.j.asof])`px;"aj takes matched null and retains unmatched left value"];
.j.require[11 22~(ajf[`id`ts;.j.left;.j.asof])`px;"ajf retains left value on null or no match"];
.j.require[9 20~(ajf0[`id`ts;.j.left;.j.asof])`ts;"ajf0 uses matched right time and unmatched left time"];
-1 "ATLAS-JOIN-VERSION ",string[.z.K]," ",string .z.k;
exit 0
