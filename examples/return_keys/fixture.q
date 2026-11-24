.rk.make:{[x] `book`total!(x;x+1)}
.rk.renamed:{[x] `price`total!(x;x+1)}
.rk.revalued:{[x] `book`total!(2*x;x+1)}
.rk.guarded:{[x] if[x<0;:0N]; :`book`total!(x;x+1)}
.rk.computed:{[ks;x] ks!(x;x+1)}
.rk.duplicate:{[x] `book`book!(x;x+1)}
.rk.unequal:{[x] `book`total`extra!(x;x+1)}
.rk.caller:{[x] res:.rk.make[x]; res[`book]}
.rk.missing:{[x] res:.rk.renamed[x]; res[`book]}
.rk.computedLookup:{[x;k] res:.rk.make[x]; res[k]}
.rk.numericLookup:{[x] res:.rk.make[x]; res[0]}
.rk.rebound:{[x] res:.rk.make[x]; res:`book`total!8 9; res[`book]}
.rk.conditional:{[x] res:.rk.make[x]; if[x<0;res:`book`total!8 9]; res[`book]}
.rk.discard:{[x] `book`total!(x;x+1); x}
.rk.nested:{[x] other:{[a] `book`total!(a;a+1)}; x}
.rk.two:{[x;y] `book`total!(x;y)}
.rk.projected:.rk.two[;4]
.rk.byProjection:{[x] res:.rk.projected[x]; res[`book]}
.rk.data:`a`b!1 2
.rk.byData:{[x] res:.rk.data[x]; res[`book]}
.rk.option:{[x] $[x<0;`error`code!(x;2);3]}
.rk.hole:{[x] res:.rk.two[;x]; res[`book]}
.rk.localOperator:{[op;k] res:op[k]; res[`book]}
