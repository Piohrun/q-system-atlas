/ Identical boundary for every condition. .bk.method is selected once before measurement.
.bk.timed:{[offset]
 start:.z.p;
 n:.bk.method offset;
 `count`active_ns!(n;"j"$.z.p-start)};
