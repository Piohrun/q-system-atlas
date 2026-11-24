/ Native controls for template operator lookup.
\d .qscope
math:{[v]100+v};
plain:([]px:1 2);
collision:([]px:1 2;math:8 9);
apply:{[src]select out:math[px] from src};
local:{[math;src]select out:math[px] from src};
qualified:{[src]select out:.qscope.math[px] from src};
\d .qscope
.qscope.ck:{[v]if[not v;-2 "qSQL scope or guarded binding mismatch";exit 1]};
.qscope.ck[101 102~(.qscope.apply .qscope.plain)`out];
.qscope.ck[9 0N~(.qscope.apply .qscope.collision)`out];
.qscope.ck[3 6~(.qscope.local[{3*x};.qscope.plain])`out];
.qscope.ck[9 0N~(.qscope.local[{3*x};.qscope.collision])`out];
.qscope.ck[101 102~(.qscope.qualified .qscope.collision)`out];
if[0b;.qscope.deactivated:{[v]v}];
.qscope.ck[not `deactivated in key `.qscope];
if[1b;if[1b;.qscope.enabled:{[v]value each v}]];
.qscope.ck[3 7~.qscope.enabled ("1+2";"3+4")];
\d .
math:{[v]10*v};
.qscope.ck[10 20~(.qscope.apply .qscope.plain)`out];
-1 "8 native scope and guard checks passed";
exit 0
