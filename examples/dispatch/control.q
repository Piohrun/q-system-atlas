/ Fresh process without probes. Each computation enters the checked Git caller directly.
.control.ret:{[v] k:"i"$type v;`phase`value`result_type!(`return;$[k=104;`projection;v];k)};
.control.work:{[]
 a:.control.ret .dyn.route[.dyn.add;2];
 b:.control.ret .dyn.route[.dyn.scale;2];
 c:.control.ret .dyn.route[1 2!30 40;2];
 d:.[{[f;x] .control.ret .dyn.route[f;x]};(.dyn.add;`bad);{`phase`value`result_type!(`error;x;0Ni)}];
 e:.control.ret .dyn.route[.dyn.combine;2];
 (a;b;c;d;e)};
.control.only:{[] enlist .control.ret .dyn.route[1 2!30 40;2]};
