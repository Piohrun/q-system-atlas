.supply.balance:{[]exec sum qty from .stock.moves};
.supply.publish:{[h] (neg h)(`upd;`moves;.supply.balance[])};
