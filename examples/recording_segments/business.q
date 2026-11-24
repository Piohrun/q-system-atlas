/ A separately persisted synthetic business ledger for the fresh reader oracle.
.desk.orders:([] id:`long$();qty:`long$());
.desk.book:{[id;qty]
 .desk.orders,:enlist (id;qty);
 `:business.qbin set .desk.orders;
 sum .desk.orders`qty};
