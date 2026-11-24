/ One process accepts exactly one active business client at a time in this fixture.
.rx.opens:`int$();
.rx.closes:`int$();
.rx.handle:0Ni;
.rx.epoch:`;
.rx.book:([]epoch:`symbol$();request:`symbol$();price:`long$();socket:`int$());
.z.po:{[h] .rx.opens,:h;};
.z.pc:{[h]
 .rx.closes,:h;
 -1 .j.j `signal`socket!(`closed;h);};
.rx.hello:{[epoch]
 .rx.handle:.z.w;
 .rx.epoch:epoch;
 .rx.handle};
.rx.take:{[request;price;mode]
 if[.z.w<>.rx.handle;'`socket];
 `.rx.book insert (.rx.epoch;request;price;.z.w);
 count .rx.book};
.rx.flush:{[] `ok};
.z.pg:{[m]
 $[m[0]=`hello;.rx.hello m 1;
   m[0]=`take;.rx.take . 1_m;
   m[0]=`flush;.rx.flush[];
   '`method]};
if["recorded"~last .z.x;system "l subscriber-probe.q"];
system "p 127.0.0.1:0W";
-1 .j.j (enlist `port)!enlist system "p";
