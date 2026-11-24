/ Native controls for an earlier lambda captured before the same name is rebound.
\d .nproj
pair:{[a;b]a+b};
older:pair[10;];
pair:{[a;b]a-b};
newer:pair[10;];
send:{[strings]value each strings};
.nproj.value:{[s]777};
localword:{[strings] .nproj.value each strings};
\d .
.npjassert:{[v]if[not v;-2 "named projection or iterator oracle failed";exit 1]};
.npjassert[11~.nproj.older 1];
.npjassert[9~.nproj.newer 1];
.npjassert[4 6~.nproj.send ("2+2";"1+5")];
.npjassert[777 777~.nproj.localword ("2+2";"1+5")];
-1 "4 native named-projection checks passed";
exit 0
