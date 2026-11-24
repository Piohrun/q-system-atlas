\l queries.q
-1 "version ",string[.z.K]," ",string .z.k;
.j.orig:.j.left
.j.check:{[n;r] -1 n," ",.Q.s1 r;:1b};
.j.check["left by value";(.j.leftValue[])`px];
.j.check["left unchanged";.j.orig~.j.left];
.j.check["left name return";.j.leftNamed[]];
.j.check["left name effect";.j.left`px];
.j.left:.j.orig
.j.check["left dynamic value";(.j.leftDynamic .j.left)`px];
.j.check["left dynamic symbol returns";.j.leftDynamic `.j.left];
.j.left:.j.orig
.j.check["filter";(.j.joinFilter[])`cost];
.j.check["equi px";(.j.equiValue[])`px];
.j.check["equi by name";@[.j.equiNamed;();{[e]e}]];
.j.check["equi left";.j.left~.j.orig];
.j.check["asof time";(.j.asofValue[])`ts];
.j.check["asof0 time";(.j.asofActual[])`ts];
.j.check["asof name return";.j.asofNamed[]];
.j.check["asof name effect";.j.left`px];
.j.left:.j.orig
.j.check["asof parameters value";(.j.asofDynamic[`id`ts;.j.left])`px];
.j.check["asof parameters name";.j.asofDynamic[`id`ts;`.j.left]];
.j.left:.j.orig
.j.check["asof projection type";type .j.asofPartial[]];
.j.check["filter threshold";(.j.filterParameter 15)`id];
.j.check["filter collision";(.j.filterCollision 999)`id];
.j.check["ljf px";(.j.fillRight[])`px];
.j.keyed:update px:0N from .j.keyed
.j.check["lj matched null";(.j.leftValue[])`px];
.j.check["ljf matched null";(.j.fillRight[])`px];
.j.asof:select from .j.asof where id=1
.j.check["aj0 unmatched";(.j.asofActual[])`ts];
exit 0
