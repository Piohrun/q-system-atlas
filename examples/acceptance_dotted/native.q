\l queries.q
.dz.raw:`ts`ts.minute xcol ([]a:.dz.rows`ts;b:4 5);
.dz.answer:{[f] .Q.s1 @[f;();{[e]e}]};
-1 "version ",string[.z.K]," ",string .z.k;
-1 "temporal ",.dz.answer .dz.temporal;
-1 "foreign ",.dz.answer .dz.foreign;
-1 "chain ",.dz.answer .dz.chain;
-1 "group ",.dz.answer .dz.group;
-1 "scalar ",.dz.answer .dz.scalar;
-1 "call ",.dz.answer .dz.call;
-1 "globalDict ",.dz.answer .dz.globalDict;
-1 "local ",.Q.s1 @[.dz.local;2024.05.01D14:40:00.000000000;{[e]e}];
-1 "literal and base ",.dz.answer .dz.collision;
.dz.raw:`ts.minute`n xcol ([]a:4 5;b:8 9);
-1 "literal only ",.dz.answer .dz.collision;
-1 "functional ",.dz.answer .dz.functional;
-1 "functional literal ",.dz.answer .dz.constantSymbol;
.dz.saved:.dz.rows;
.dz.rows:`qty`.dz.rate xcol ([]a:2 4;b:8 9);
-1 "namespace collision ",.dz.answer .dz.scalar;
.dz.rows:.dz.saved;
.dz.rows:update clock:ts from .dz.rows;
-1 "local with matching table base ",.Q.s1 @[.dz.local;2024.05.01D14:40:00.000000000;{[e]e}];
.dz.rows:.dz.saved;
-1 "dotted symbol filter ",.dz.answer .dz.literalFilter;
clock:2024.11.01D08:03:00.000000000 2024.11.02D21:09:00.000000000;
-1 "local and global without matching column ",.Q.s1 @[.dz.local;2024.05.01D14:40:00.000000000;{[e]e}];
exit 0
