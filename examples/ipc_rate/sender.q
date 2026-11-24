/ One synchronous request outstanding. A retry reuses the business key but has a new attempt ID.
.ipcrate.plain:{[h;m]h m};
.ipcrate.request:.ipcrate.plain;
if[not "plain"~.z.x 3;system "l sender-probe.q";.atlasbuf.init["J"$.z.x 4]];
.ipcrate.timed:{[h;messages;rate]
 countm:count messages;
 spacing:"n"$1000000000 div rate;
 acks:countm#0j;
 durations:countm#0j;
 i:0;t0:.z.p;
 do[countm;
   due:t0+(1+i)*spacing;
   while[.z.p<due;];
   begin:.z.p;
   acks[i]:.ipcrate.request[h;messages i];
   durations[i]:"j"$.z.p-begin;
   i+:1];
 work:"j"$.z.p-t0;
 `acks`durations_ns`application_ns!(acks;durations;work)};
.ipcrate.h:hopen `$":127.0.0.1:",first .z.x;
if[not `ready~.ipcrate.h enlist `ready;'`handshake];
.ipcrate.keys:1+til "J"$.z.x 1;
.ipcrate.keys:.ipcrate.keys where 1+0=.ipcrate.keys mod 17;
.ipcrate.messages:flip ((count .ipcrate.keys)#`trade;.ipcrate.keys;1+.ipcrate.keys mod 37;string each 1+til count .ipcrate.keys);
-1 .j.j .ipcrate.timed[.ipcrate.h;.ipcrate.messages;"J"$.z.x 2];
hclose .ipcrate.h;
if[not "plain"~.z.x 3;-1 .j.j .ipcrate.export[`:sender.jsonl]];
-1 .j.j (enlist `runtime)!enlist ("q ",string[.z.K]," ",string .z.k);
exit 0
