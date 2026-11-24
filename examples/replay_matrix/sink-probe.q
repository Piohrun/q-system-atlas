\l probe.q
.atrace.init[128];
.epoch.original:.epoch.handle;
.epoch.handle:{[m]
 / quietTrade deliberately lacks a receive marker. Its IPC handling is identical.
 if[`trade~first m;.atrace.emit[`receive;m 1;"tp";m 2;`received;0Nj]];
 reply:.epoch.original m;
 if[-7h=type reply;.atrace.emit[`insert;m 1;"tp";m 2;`inserted;1j]];
 reply};
