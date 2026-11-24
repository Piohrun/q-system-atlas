.tx.handle:0Ni;
.tx.epoch:`;
.tx.opens:([]epoch:`symbol$();socket:`int$();remoteSocket:`int$());
.tx.closes:`int$();
.tx.replies:`long$();
.tx.open:{[epoch]
 h:hopen `$":127.0.0.1:",first .z.x;
 .tx.handle:h;.tx.epoch:epoch;
 remote:h(`hello;epoch);
 `.tx.opens insert (epoch;h;remote);
 };
.tx.send:{[request;price;mode]
 .tx.replies,:.tx.handle(`take;request;price;mode);
 };
.tx.flush:{[] .tx.handle(enlist `flush);};
.tx.close:{[] h:.tx.handle;hclose h;.tx.closes,:h;.tx.handle:0Ni;};
if["recorded"~last .z.x;system "l publisher-probe.q"];
-1 .j.j (enlist `signal)!enlist `ready;
