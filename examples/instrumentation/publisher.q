\l probe.q
.atlasbuf.init[64];
.fixture.publish:{[msgid]
 t:.atlasbuf.enter[`.fixture.publish;`publishBegin;0Nj];
 -1 .j.j `id`price!(msgid;11);
 .atlasbuf.message[`send;`trade;`sent;"book-1";msgid;t];
 .atlasbuf.leave[t;`.fixture.publish;`publishEnd;`return];};
.fixture.publish["fixture-1"];
`:publisher.jsonl 0: .atlasbuf.finish[];
exit 0
