\l probe.q
\l pricing.q
.atlasbuf.init[64];
trade:([]px:`long$());
.fixture.apply:{[parent]
 frame:.atlasbuf.enter[`.desk.reprice;`priceBegin;parent];
 n:.desk.reprice[];
 .atlasbuf.leave[frame;`.desk.reprice;`priceEnd;`return];
 n};
.fixture.consume:{[envelope]
 outer:.atlasbuf.enter[`.fixture.consume;`consumeBegin;0Nj];
 .atlasbuf.message[`receive;`trade;`received;"feed-1";envelope`id;outer];
 `trade insert enlist "j"$envelope`price;
 n:.fixture.apply[outer];
 .atlasbuf.leave[outer;`.fixture.consume;`consumeEnd;`return];
 n};
rows:.fixture.consume .j.k read0 0;
if[not (1~rows)&(enlist 22)~trade`px;exit 3];
`:consumer.jsonl 0: .atlasbuf.finish[];
-1 "q ",string[.z.K]," ",string .z.k;
exit 0
