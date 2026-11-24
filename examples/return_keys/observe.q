/ Run after fixture.q. These values describe this synthetic process only.
rkFail:{-2 "Synthetic return-key assertion failed";exit 1}
rkD:.rk.make[3]
if[not (`book`total~key rkD)&(3 4~value rkD);rkFail[]]
if[not (3~.rk.caller[3])&(0N~.rk.missing[3]);rkFail[]]
if[not (6~(.rk.revalued[3])`book)&(0N~.rk.guarded[-1]);rkFail[]]
if[not rkD~.rk.guarded[3];rkFail[]]
if[not (3 4~value .rk.computed[`alpha`beta;3])&3~(.rk.duplicate[3])`book;rkFail[]]
if[not ("length"~@[.rk.unequal;3;{x}])&("type"~@[.rk.numericLookup;3;{x}]);rkFail[]]
if[not (4~.rk.computedLookup[3;`total])&(8~.rk.rebound[3])&(8~.rk.conditional[-1]);rkFail[]]
if[not (3~.rk.conditional[3])&(3~.rk.discard[3])&(3~.rk.nested[3])&(3~.rk.byProjection[3]);rkFail[]]
if[not (3~.rk.option[3])&(-1~(.rk.option[-1])`error);rkFail[]]
rkRows:(`runtime`date`keys`values`namedLookup`missingIsNull`missingType`changedBook`earlyIsNull`finalBook`computedKeys`duplicateKeys`duplicateFirst`unequalError`numericError`computedLookup`rebound`conditionalTaken`conditionalSkipped`projectedLookup`discardResult`nestedResult`conditionalScalar`conditionalError)!(.z.K;string .z.k;key rkD;value rkD;.rk.caller[3];null .rk.missing[3];type .rk.missing[3];(.rk.revalued[3])`book;null .rk.guarded[-1];(.rk.guarded[3])`book;key .rk.computed[`alpha`beta;3];key .rk.duplicate[3];(.rk.duplicate[3])`book;@[.rk.unequal;3;{x}];@[.rk.numericLookup;3;{x}];.rk.computedLookup[3;`total];.rk.rebound[3];.rk.conditional[-1];.rk.conditional[3];.rk.byProjection[3];.rk.discard[3];.rk.nested[3];.rk.option[3];(.rk.option[-1])`error)
-1 .j.j rkRows;
exit 0
