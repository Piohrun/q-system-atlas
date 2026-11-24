\l probe.q
\l pricing.q
.atrace.init[1000];
trade:([]px:`long$());
.sink.timed:"timed"~last .z.x;
.z.ps:{[msg]
 if[not (0h=type msg)&4=count msg;'`shape];
 if[not `upd`trade~2#msg;'`method];
 .atrace.emit[`receive;msg 1;"tickerplant-1";msg 2;`received;0Nj];
 `trade insert enlist msg 3;
 .atrace.emit[`insert;msg 1;"tickerplant-1";msg 2;`inserted;1j];
 .atrace.emit[`call;".desk.reprice";(::);msg 2;`invoked;0Nj];
 if[.sink.timed;start:.z.p];
 n:.desk.reprice[];
 if[.sink.timed;elapsed:"j"$.z.p-start];
 if[not (1~n)&(enlist 22)~trade`px;exit 3];
 if[.sink.timed;-1 .j.j `record`duration_ns!(`profile;elapsed)];
 .atrace.finish[];
 exit 0};
.sink.h:hopen `$":127.0.0.1:",first .z.x;
ok:.sink.h(`subscribe;`trade;"request-1");
if[not ok;exit 2];
(neg .sink.h)(`publish;`quote;"message-1";9);
(neg .sink.h)(`publish;`trade;"message-2";11);
