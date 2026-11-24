\l probe.q
/ Run in a fresh worker. The assertions cover lifecycle, saturation, metadata and retries.
.averify.ok:{[b] if[not b;-2 "buffered probe assertion failed";exit 1]};
.averify.ok[1b~@[.atlasbuf.init;-1;{1b}]];
.atlasbuf.init[0];
.averify.ok[1b~@[.atlasbuf.init;5;{1b}]];
t:.atlasbuf.enter[`.book.calc;`entry;0Nj];
.atlasbuf.leave[t;`.book.calc;`failed;`error];
tail:.j.k last .atlasbuf.finish[];
.averify.ok[(2=tail`last_seq)&2=tail`dropped];
.averify.ok[.atlasbuf.finish[]~.atlasbuf.finish[]];
.atlasbuf.init[3];
t:.atlasbuf.enter[`.book.calc;`entry;0Nj];
.averify.ok[1b~.[.atlasbuf.message;(`send;`trade;`out;"peer";193#"x";t);{1b}]];
.averify.ok[1b~.[.atlasbuf.message;(`send;`trade;`out;"peer";"  ";t);{1b}]];
.averify.ok[1b~.[.atlasbuf.leave;(0Nj;`.book.calc;`failed;`return);{1b}]];
.atlasbuf.message[`send;`trade;`out;(::);(::);t];
.averify.ok[2=count .atlasbuf.checkpoint[]];
.atlasbuf.leave[t;`.book.calc;`failed;`error];
.atlasbuf.message[`send;`trade;`out;"peer";"id";0Nj];
records:.j.k each .atlasbuf.finish[];
.averify.ok["error"~records[2;`span;`phase]];
.averify.ok[(4=records[3;`last_seq])&1=records[3;`dropped]];
.averify.ok[1b~.[.atlasbuf.enter;(`.book.calc;`entry;0Nj);{1b}]];
-1 "11 buffered probe checks passed";
exit 0
