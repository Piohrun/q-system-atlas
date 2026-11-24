.pv.inner:{[price] (price*price)+count "a  b"};
.pv.quote:{[price;factor]
 preliminary:.pv.inner price;
 if[price<0;
   :preliminary];
 repeated:preliminary+factor; / first branch-free group
 repeated:preliminary-factor;
 if[price>1;
   repeated:repeated+
     10];
	scaled:factor+repeated;doubled:2*scaled;
 doubled};
.pv.routed:{[price] price+4};
.pv.never:{[size;price] size*price};
