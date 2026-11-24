.stock.receive:{[qty;reserved]
 `.stock.moves insert enlist qty-reserved;
 count .stock.moves};
