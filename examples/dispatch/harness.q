/ The caller and business functions remain as loaded from the checked Git source.
.dr.seq:0j;
.dr.events:();
.dr.pack:{[result] k:"i"$type result;`phase`value`result_type!(`return;$[104=k;`projection;result];k)};
.dr.run:{[f;x] .[{[op;arg] .dr.pack .dyn.route[op;arg]};(f;x);{[err] `phase`value`result_type!(`error;err;0Ni)}]};
.dr.apply:{[f;x]
 kind:type f;
 site:$[100h=kind;$[f~.dyn.add;`plus;f~.dyn.scale;`times;f~.dyn.combine;`binary;`unknown];`lookup];
 .dr.seq+:1;token:.dr.seq;
 .dr.events,:enlist `record`seq`kind`topic`site`span`q_type`dispatch_result_type!(`event;token;`call;`apply;site;`id`phase!(token;`enter);"i"$kind;0Ni);
 r:.dr.run[f;x];
 .dr.seq+:1;
 .dr.events,:enlist `record`seq`kind`topic`site`span`q_type`dispatch_result_type!(`event;.dr.seq;`call;`apply;`finish;`id`phase!(token;r`phase);0Ni;r`result_type);
 r};
.dr.work:{[]
 a:.dr.apply[.dyn.add;2];
 b:.dr.apply[.dyn.scale;2];
 c:.dr.apply[1 2!30 40;2];
 d:.dr.apply[.dyn.add;`bad];
 e:.dr.apply[.dyn.combine;2];
 (a;b;c;d;e)};

.dr.only:{[] enlist .dr.apply[1 2!30 40;2]};
