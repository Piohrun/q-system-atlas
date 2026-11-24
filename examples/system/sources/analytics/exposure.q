/ The risk report values each active position at its current trade price.
.risk.exposure:{[] select gross:px*size by desk from trade where active};
.risk.notional:{[price;qty] price*qty};
.risk.byColumn:{[t;colsSpec] ?[t;();0b;colsSpec]};
