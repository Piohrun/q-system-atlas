\l probe.q
\l export.q
.ipcrate.receive:{[m]
 .atlasbuf.message[`receive;`trade;`got;"sender";m 3;0Nj];
 .ipcrate.apply m};
