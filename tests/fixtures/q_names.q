\d .risk_box
ck:{if[not x;'"name oracle"]}
book_v2:([]sym_id:`a`b;ex_id:`x`y;mid_px:3 4);
quotes_v2:([]sym_id:`a`b;ex_id:`x`y;ask_px:5 6);
join_book:{[]ej[`sym_id`ex_id;.risk_box.book_v2;.risk_box.quotes_v2]};
mark_book:{[floor_px]update gross_px:mid_px+1 from `.risk_box.book_v2 where mid_px>floor_px};
ck[5 6~(join_book[])`ask_px];
mark_book 3;
ck[0N 5~.risk_box.book_v2`gross_px];
book_v2:update floor_px:2 5 from book_v2;
mark_book 9;
ck[4 5~.risk_box.book_v2`gross_px];
ck[(1 _ 2 3 4)~3 4];
implicit_col:{select y from ([]y:1 2)};
ck[(enlist `x)~(value implicit_col)1];
ck[1 2~(implicit_col[99])`y];
-1 "6 native identifier, join and scope checks passed";
exit 0
