\d .qtiming
n:3;
a:0;
b:0;
once:{[]a+:1};
more:{[]b+:1};
ck:{if[not x;'"timing oracle"]};
\t:n once[];more[]
ck[3 3~(a;b)];
\ts:n once[];more[];
ck[6 6~(a;b)];
n:0;
\t:n a:90;b:91;
ck[6 6~(a;b)];
-1 "3 native timing-command checks passed";
exit 0
