/ Run only in a fresh q worker. The checks use synthetic in-memory data.
.atest.mul:{[a;b] a*b};
.atest.pair:{[f;a;b] f[a;b]}[.atest.mul];
.atest.holes:{[a;b;c] a+b*c}[;2;];
.atest.cb:{[x] x+1};
.atest.cb:@[value;`.atest.cb;{{[x] 0}}];
.atest.side:{[xs] .atest.mul\:[xs;2]};
.atest.loop:{[xs] {.atest.pair[x;3]}each xs};
.atest.check:{[ok] if[not ok;-2 "projection / iterator oracle failed";exit 1]};
.atest.check[104h=type .atest.pair];
.atest.check[42~.atest.pair[6;7]];
.atest.check[11~.atest.holes[3;4]];
.atest.check[8~.atest.cb[7]];
.atest.check[2 4 6~.atest.side[1 2 3]];
.atest.check[3 6 9~.atest.loop[1 2 3]];
-1 "6 projection and iterator checks passed";
exit 0
