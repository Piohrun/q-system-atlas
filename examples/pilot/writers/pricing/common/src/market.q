.market.prices:{[]exec px from trade};
.market.publish:{[h] (neg h)(`upd;`trade;.market.prices[])};
