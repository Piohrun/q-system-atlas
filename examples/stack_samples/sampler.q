/ This bounded sampler starts its own synthetic child with the same q binary.
system "q worker.q -q";
.sample.await:{[phase]
 deadline:.z.p+0D00:00:03;
 while[.z.p<deadline;
  if[`phase in key `:.;if[enlist[string phase]~read0 `:phase;:1b]]];
 -2 "Synthetic child did not reach the expected phase";exit 1};
.sample.take:{[phase]
 .sample.await phase;
 p:"I"$first read0 `:pid;
 atTime:.z.p;
 do[5;
  while[.z.p<atTime;];
  -1 .j.j select name,file,line,col,text,pos from .Q.prf0 p;
  atTime+:0D00:00:00.010];
 (hsym `$"done",string phase) 0:enlist "continue"};
.sample.take 1;
.sample.take 2;
exit 0
