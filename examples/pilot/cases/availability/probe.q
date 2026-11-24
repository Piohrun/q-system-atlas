\l book.q
\l rule.q
\l service.q
\l check.q
rows:.limits.report[];
-1 .j.j `free`check_passed!(rows`free;.limits.check[rows]);
exit 0;
