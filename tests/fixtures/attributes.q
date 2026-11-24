/ Fresh rows in this process only. Inspect column attributes on returned values.
t:([]sym:`a`b`a;v:1 2 3);
a:@[0#t;`sym;`g#];
if[not 0=count a;exit 1];
if[not `g=attr a`sym;exit 2];
if[not `=attr t`sym;exit 3];
if[not t~([]sym:`a`b`a;v:1 2 3);exit 4];
-1 "4 synthetic grouped-attribute checks passed";
exit 0
