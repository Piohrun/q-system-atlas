.hist.latest:{[] select last px by sym from .feed.trade}
.hist.ask:{[request] .wire.dest[request]}
