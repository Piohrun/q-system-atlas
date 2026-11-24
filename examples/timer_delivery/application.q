.timer.count:0j;
.timer.checksum:0j;
.timer.busy:0b;
.timer.tick:{[stamp]
  if[.timer.busy;deadline:.z.p+0D00:00:00.030; spins:0j;while[.z.p<deadline;spins+:1]];
  .timer.count+:1j;
  .timer.checksum+:.timer.count;
  if[.timer.count in 6 10;system "l disable.q";-1 "CHECKPOINT ",.j.j (.timer.count;.timer.checksum;system "t")];
  :()};
.z.ts:.timer.tick;
