/ Compose with a shared unary transport and dispatcher. IDs come from the harness.
.atlasboundary.send:{[transport;frame;payload]
 result:transport payload;
 .atlasbuf.message[`send;frame`topic;`transportSent;frame`peer;frame`id;0Nj];
 result};
.atlasboundary.receive:{[dispatch;frame;payload]
 .atlasbuf.message[`receive;frame`topic;`transportReceived;frame`peer;frame`id;0Nj];
 dispatch payload};
