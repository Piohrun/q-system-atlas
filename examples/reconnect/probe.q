/ Each record stores the connection generation that the application negotiated.
.rcprobe.seq:0j;
.rcprobe.limit:64j;
.rcprobe.dropped:0j;
.rcprobe.buf:enlist ();
.rcprobe.mark:{[kind;id;epoch;site]
 .rcprobe.seq+:1;
 if[.rcprobe.seq>.rcprobe.limit;.rcprobe.dropped+:1;:()];
 r:`record`seq`kind`topic`peer`correlation`site!(`$"event-v2";.rcprobe.seq;kind;`trade;.rcprobe.peer;id;site);
 if[not null epoch;r[`connection]:epoch];
 if[kind=`insert;r[`rows]:1j];
 .rcprobe.buf,:enlist r;};
.rcprobe.finish:{[]
 {-1 .j.j x} each 1_.rcprobe.buf;
 -1 .j.j `record`last_seq`dropped!(`finish;.rcprobe.seq;.rcprobe.dropped);};
