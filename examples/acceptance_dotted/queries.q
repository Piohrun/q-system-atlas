/ A table column, dictionary field and q namespace can share a spelling.
dzHub:([id:1 2]region:`east`west)
dzPeople:([id:101 102]desk:`bonds`fx;hub:`dzHub$1 2)
.dz.rows:([]ts:2024.05.01D10:15:40.000000000 2024.05.02D13:20:02.000000000;trader:`dzPeople$101 102;qty:2 4;label:`ts.minute`other)
.dz.rate:3
.dz.scale:{[v]v*10}
dzConfig:`rate`amount!6 12
.dz.temporal:{[] select minute:ts.minute from .dz.rows}
.dz.foreign:{[]select desk:trader.desk from .dz.rows}
.dz.chain:{[]select region:trader.hub.region from .dz.rows}
.dz.group:{[]select total:sum qty by day:ts.date from .dz.rows where ts.hh>11}
.dz.scalar:{[]select v:qty*.dz.rate from .dz.rows}
.dz.call:{[]select v:.dz.scale qty from .dz.rows}
.dz.globalDict:{[]select v:qty*dzConfig.rate from .dz.rows}
.dz.local:{[clock]select v:clock.minute from .dz.rows}
.dz.collision:{[]select v:ts.minute from .dz.raw}
.dz.functional:{[]?[`.dz.rows;();0b;(enlist `part)!enlist `ts.minute]}
.dz.constantSymbol:{[]?[`.dz.rows;();0b;(enlist `part)!enlist enlist `ts.minute]}
.dz.literalFilter:{[]select qty from .dz.rows where label=`ts.minute}
