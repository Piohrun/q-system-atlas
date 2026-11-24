\d .bound
targetHits:0;
makerHits:0;
anonymousHits:0;
combine:{[a;b].bound.targetHits+:1;a+b};
maker:{[a].bound.makerHits+:1;{.bound.anonymousHits+:1;2*x}};
returnedFunction:{[a;b]maker[a] b};
storedOnly:{[a;b]later:combine[a];b};
unfilled:{[a;b]combine[a;] b};
stillShort:{[a]combine[;] a};
afterTwo:{[a;b]combine[;][a;b]};
\d .
