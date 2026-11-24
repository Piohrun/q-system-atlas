/ Synthetic business code. This file has no reference to any recorder.
.bk.ledger:([] id:`long$();desk:`int$();qty:`long$();cents:`long$());
.bk.post:{[offset]
 ids:offset+til 16;
 amounts:(1+(3*ids) mod 29)*(1-2*0=ids mod 3);
 batch:([] id:`long$ids;desk:`int$ids mod 8;qty:`long$amounts;cents:`long$9900+(17*ids) mod 211);
 .bk.ledger,:batch;
 summary:0!select bookings:count i,net:sum qty,notional:sum qty*cents by desk from .bk.ledger;
 `:business.qbin set `ledger`summary!(.bk.ledger;summary);
 count .bk.ledger};
