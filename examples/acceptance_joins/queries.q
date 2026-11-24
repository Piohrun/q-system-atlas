/ Original synthetic input. The left and right both contain px.
.j.left:([]id:1 2;ts:10 20;px:11 22;lots:2 3)
.j.keyed:([id:enlist 1]px:enlist 80;rating:enlist 5)
.j.equi:([]id:1 1 2;px:80 81 90)
.j.asof:([]id:1 2;ts:9 14;px:80 90)
.j.leftValue:{[] .j.left lj .j.keyed}
.j.leftNamed:{[] `.j.left lj .j.keyed}
.j.leftDynamic:{[t]t lj .j.keyed}
.j.joinFilter:{[]select cost:px*lots from (.j.left lj .j.keyed) where px>25}
.j.equiValue:{[]ej[`id;.j.left;.j.equi]}
.j.equiNamed:{[]ej[`id;`.j.left;.j.equi]}
.j.asofValue:{[]aj[`id`ts;.j.left;.j.asof]}
.j.asofActual:{[]aj0[`id`ts;.j.left;.j.asof]}
.j.asofNamed:{[]aj[`id`ts;`.j.left;.j.asof]}
.j.asofDynamic:{[kc;t]aj[kc;t;.j.asof]}
.j.asofPartial:{[]aj[`id`ts;;.j.asof]}
.j.filterParameter:{[threshold]select id from .j.left where px>threshold}
.j.filterCollision:{[px]select id from .j.left where px>15}
.j.fillRight:{[] .j.left ljf .j.keyed}
