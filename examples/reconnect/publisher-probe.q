\l probe.q
.rcprobe.peer:"subscriber@1";
.tx.originalSend:.tx.send;
.tx.send:{[id;price;mode]
 if[mode<>`late;.rcprobe.mark[`send;id;.tx.epoch;`sent]];
 .tx.originalSend[id;price;mode]};
