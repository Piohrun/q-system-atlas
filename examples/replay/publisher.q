\l probe.q
.atrace.init[1000];
.hub.topic:`;
.hub.peer:0i;
.z.pg:{[msg]
 if[not (0h=type msg)&3=count msg;'`shape];
 if[not `subscribe~first msg;'`method];
 .hub.peer:.z.w;
 .hub.topic:msg 1;
 .atrace.emit[`subscribe;.hub.topic;"rdb-1";msg 2;`subscription;0Nj];
 1b};
.z.ps:{[msg]
 if[not (0h=type msg)&4=count msg;'`shape];
 if[not `publish~first msg;'`method];
 if[not .hub.topic~msg 1;.atrace.emit[`filter;msg 1;"rdb-1";msg 2;`filtered;0Nj];:()];
 (neg .hub.peer)(`upd;msg 1;msg 2;msg 3);
 .atrace.emit[`send;msg 1;"rdb-1";msg 2;`sent;0Nj];
 };
system "p 127.0.0.1:0W";
-1 string system "p";
