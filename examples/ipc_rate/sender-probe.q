\l probe.q
\l export.q
.ipcrate.request:{[h;m]
 .atlasbuf.message[`send;`trade;`sent;"sink";m 3;0Nj];
 h m};
