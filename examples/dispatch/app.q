.dyn.route:{[operand;x] label:"µ";operand[x]};
.dyn.add:{[x] x+10};
.dyn.scale:{[x] x*10};
.dyn.calls:0j;
.dyn.combine:{[a;b] .dyn.calls+:1;a+b};
