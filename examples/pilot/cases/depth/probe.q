\l book.q
\l rule.q
\l service.q
\l check.q
rows:.depth.snapshot[];
-1 .j.j `symbols`check_passed!(rows`sym;.depth.check[rows]);
exit 0;
