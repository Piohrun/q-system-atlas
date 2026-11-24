/ Native return shapes and state for template qSQL. Run in a fresh q process.
.colnames.t:([]i:8 9;p:3 5;p1:7 11;qty:4 10;desk:`a`b;stamp:09:30:02 10:44:11);
.colnames.check:{if[not x;'"template output names"]};
.colnames.check[(enlist `x)~cols select i from .colnames.t];
.colnames.check[0 1~exec i from .colnames.t];
.colnames.check[(enlist `minute)~cols select stamp.minute from .colnames.t];
.colnames.check[09:30 10:44~exec stamp.minute from .colnames.t];
.colnames.check[`p`p1`p2~cols select p,avg p,p from .colnames.t];
.colnames.check[`p`p1`p1~cols select p,p1,p from .colnames.t];
.colnames.check[3 5~exec p from .colnames.t];
.colnames.check[((enlist `v)!enlist 3 5)~exec v:p from .colnames.t];
.colnames.check[`a`b~key exec p by desk from .colnames.t];
.colnames.check[(enlist `p)~cols key select n:sum qty by p from .colnames.t];
.colnames.check["dup names for cols/groups p"~@[parse;"select p by p from .colnames.t";{x}]];
update m:p,m:qty from `.colnames.t;
.colnames.check[3 5~.colnames.t`m];
.colnames.check[4 10~.colnames.t`m1];
-1 "13 native qSQL output label checks passed";
exit 0
