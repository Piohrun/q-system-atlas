/ Run from a disposable directory containing these three independently authored files.
\l feed.q
\l gateway.q
\l book.q
/ Every assertion raises an error and terminates q with status 1 on failure.
ck:{[label;truth] if[not truth;-2 label;exit 1]};
/ Native lookup checks distinguish table indexing from calling a global function.
ck["inline result";6 30~.accfeed.preview[]`gross];
ck["inline did not create gross on .accfeed.rows";not `gross in cols .accfeed.rows];
before:.accfeed.rows;
vary:.accfeed.choose before;
ck["value result";3 5~vary`gross];
ck["value state";before~.accfeed.rows];
.accfeed.choose `.accfeed.rows;
ck["symbol state";3 5~.accfeed.rows`gross];
.accfeed.revise[];
ck["where updates second row only";3 80~.accfeed.rows`gross];
ck["functional projection";20 40~.accfeed.functional[]`twice];
ck["group fields";2 4~(0!.accfeed.grouped[])`total];
.accfeed.persist .accfeed.rows;
ck["file roundtrip";.accfeed.rows~.accfeed.fetch[]];
.accfeed.rename[`.accfeed.tmp;.accfeed.rows];
ck["dynamic destination";.accfeed.rows~.accfeed.tmp];
.accfeed.audit[];
ck["delete column";not `gross in cols .accfeed.rows];
ck["local dispatch";8~.accgate.dispatch[{2*x};4]];
ck["local index";8~.accgate.lookup[4 8;1]];
ck["global index";17~.accbook.tablelookup[1]`limit];
ck["projection";8~.accbook.twice 4];
ck["join";11 17~(.accbook.j .accfeed.rows)`limit];
ck["eval tree";12~.accbook.compute (+;7;5)];
ck["qualified call";.accfeed.grouped[]~.accgate.fwd[]];
-1 "Atlas native acceptance oracle passed";
exit 0
