.pv.twice:{[price]
 amount:0;
 if[price>10;
   if[price>20;
     amount:amount+2]];
 if[price>11;
   amount:amount+3];
 amount};
