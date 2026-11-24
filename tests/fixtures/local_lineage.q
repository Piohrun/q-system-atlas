.demo.trades:([]px:2 5 7;qty:3 4 2;live:101b);
.demo.fees:{[]
  batch:select gross:px*qty from .demo.trades where live;
  scaled:select fee:gross*2 from batch;
  select total:sum fee from scaled};
.demo.other:{[]batch:select gross:px+qty from .demo.trades;select total:sum gross from batch};
.demo.replaced:{[]
  batch:select gross:px*qty from .demo.trades;
  batch:select gross:px from .demo.trades;
  select total:sum gross from batch};
.demo.guarded:{[swap]
  batch:select gross:px*qty from .demo.trades;
  if[swap;batch:select gross:qty from .demo.trades];
  select total:sum gross from batch};
.demo.phantom:3#12;
.demo.clock:{[]batch:select gross:px from .demo.trades;select stamp:.demo.phantom from batch};
.demo.check:{if[not x;'"local lineage fixture"]};
.demo.check[(enlist 40)~(.demo.fees[])`total];
.demo.check[(enlist 23)~(.demo.other[])`total];
.demo.check[(enlist 14)~(.demo.replaced[])`total];
.demo.check[(enlist 40)~(.demo.guarded[0b])`total];
.demo.check[(enlist 9)~(.demo.guarded[1b])`total];
.demo.check[(3#12)~(.demo.clock[])`stamp];
-1 "6 native local SELECT checks passed";
exit 0
