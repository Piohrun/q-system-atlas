/ Optional native-q oracle. A fresh process reads only this synthetic fixture.
trade:([]sym:`a`a`b;px:2 3 5;qty:5 4 2;size:10 20 30);
.desk.report:{[] select gross:sum px*qty by desk:sym from trade where size>10};
.desk.tree:{[] ?[`trade;enlist (>;`size;10);(enlist `desk)!enlist `sym;(enlist `gross)!enlist (sum;(*;`px;`qty))]};
.desk.copy:{[t] update gross:px*qty from t};
.desk.mark:{[] ![`trade;();0b;(enlist `gross)!enlist (*;`px;`qty)]};
.desk.global:{[v] totals[`n]+::v};
.desk.append:{[v] .items,::v};
r:.desk.report[];
if[not (12 10~exec gross from r);exit 1];
if[not r~.desk.tree[];exit 2];
copy:.desk.copy[trade];
if[(`gross in cols trade)|not 10 12 10~exec gross from copy;exit 3];
.desk.mark[];
if[not 10 12 10~exec gross from trade;exit 4];
totals:(enlist `n)!enlist 1;
.items:enlist 1;
.desk.global[2];
.desk.append[2];
if[not (3~totals`n)&1 2~.items;exit 5];
if[not 42~@[.:;"40+2";0];exit 6];
/ A literal name resolves in the invocation namespace even for the same lambda.
trade:([]px:enlist 1);
.desk.trade:([]px:enlist 10);
.desk.byname:{[] update px:px+1 from `trade};
.desk.byname[];
\d .desk
byname[];
\d .
if[not (enlist 2)~trade`px;exit 7];
if[not (enlist 11)~.desk.trade`px;exit 8];
.desk.qualified:{[] update px:px+1 from `.desk.trade};
.desk.qualified[];
if[not (enlist 12)~.desk.trade`px;exit 9];
-1 "9 q lineage and grammar checks passed";
exit 0
