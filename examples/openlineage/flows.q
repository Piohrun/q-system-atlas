/ Synthetic source for the design-time OpenLineage export.
.feed.trade:([]desk:`ops`ops`risk;sym:`AAA`BBB`AAA;px:2 3 4;size:10 20 30;active:101b)
.ref.limits:([]sym:`AAA`BBB;limit:100 200)
.risk.exposures:select gross:sum px*size by desk from .feed.trade where active
.risk.joined:ej[`sym;.feed.trade;.ref.limits]
.risk.mark:{[] ![`.feed.trade;();0b;(enlist `gross)!enlist (*;`px;`size)]}
.risk.requery:{[t;p] ?[t;();0b;p]}
