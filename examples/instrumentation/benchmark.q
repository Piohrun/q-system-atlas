\l probe.q
/ A batch sums 128 longs per call. All modes return the same final sum.
.abench.calc:{[px] sum px};
.abench.measured:{[px]
 t:.atlasbuf.enter[`.abench.calc;`calcBegin;0Nj];
 r:.abench.calc px;
 .atlasbuf.leave[t;`.abench.calc;`calcEnd;`return];
 r};
.abench.run:{[mode;n]
 px:1+til 128;
 full:mode~"retain";
 on:not mode~"plain";
 if[on;.atlasbuf.init[$[full;2*n;64j]]];
 f:$[on;.abench.measured;.abench.calc];
 check:0j;
 t:.z.p;
 do[n;check:f px];
 elapsed:"j"$.z.p-t;
 if[8256<>check;'`result];
 t:.z.p;
 lines:$[on;.atlasbuf.finish[];()];
 encode:"j"$.z.p-t;
 kept:$[on;-1+count lines;0];
 drops:$[on;(2*n)-kept;0];
 if[on;lastrec:.j.k last lines;if[not (2*n)=lastrec`last_seq;'`sequence];if[drops<>lastrec`dropped;'`loss]];
 bytes:$[on;sum 1+count each lines;0j];
 `mode`calls`work_ns`encode_ns`retained`dropped`json_bytes!(mode;n;elapsed;$[on;encode;0j];kept;drops;bytes)};
.abench.n:"J"$first .z.x;
.abench.mode:last .z.x;
.abench.run[.abench.mode;100];
-1 .j.j .abench.run[.abench.mode;.abench.n];
-1 "q ",string[.z.K]," ",string .z.k;
exit 0
