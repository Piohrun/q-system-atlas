\l probe.q
.rcprobe.peer:"publisher@1";
.rx.deferred:();
.rx.originalTake:.rx.take;
.rx.take:{[id;price;mode]
 ep:.rx.epoch;
 if[mode=`late;.rx.deferred:(id;ep)];
 if[not mode in `late`quiet;.rcprobe.mark[`receive;id;$[mode=`partial;`;ep];`received]];
 n:.rx.originalTake[id;price;mode];
 .rcprobe.mark[`insert;id;ep;`written];
 n};
.rx.originalFlush:.rx.flush;
.rx.flush:{[]
 if[2<>count .rx.deferred;'`pending];
 .rcprobe.mark[`receive;.rx.deferred 0;.rx.deferred 1;`released];
 .rx.deferred:();
 .rx.originalFlush[]};
