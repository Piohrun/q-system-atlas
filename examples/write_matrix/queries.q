/ Each named function contains one independent mutation expression.
.wm.literalUpdate:{[] update v:v+1 from `.wm.target};
.wm.literalDelete:{[] delete from `.wm.target where v=2};
.wm.argUpdate:{[t] update v:v+1 from t};
.wm.argDelete:{[t] delete from t where v=2};
.wm.functionalUpdate:{[t] ![t;();0b;(enlist `v)!enlist (+;`v;1)]};
.wm.functionalDelete:{[t] ![t;enlist (=;`v;2);0b;`symbol$()]};
.wm.functionalNamedUpdate:{[] ![`.wm.target;();0b;(enlist `v)!enlist (+;`v;1)]};
.wm.functionalNamedDelete:{[] ![`.wm.target;enlist (=;`v;2);0b;`symbol$()]};
.wm.aliasUpdate:{[] update v:v+1 from .wm.alias};
.wm.aliasDelete:{[] delete from .wm.alias where v=2};
.wm.bareTable:{[] update v:v+1 from .wm.target};
.wm.valueUpdate:{[] update v:v+1 from ([]v:1 2 3)};
.wm.valueDelete:{[] delete from ([]v:1 2 3) where v=2};
.wm.relativeName:{[] update v:v+1 from `rootbook};
.wm.neverCalled:{[] update v:v+1 from `.wm.target};
.wm.guard:{[execute] if[execute;update v:v+1 from `.wm.target];23};
.wm.namedInsert:{[] `.wm.target insert enlist 4};
.wm.namedUpsert:{[] `.wm.target upsert enlist 4};
.wm.argInsert:{[t] t insert enlist 4};
.wm.argUpsert:{[t] t upsert enlist 4};
.wm.asofNamed:{[] aj[`sym`time;`.wm.events;.wm.quotes]};
/ Native parse emits an empty symbol vector for row deletion. A general empty list errors.
.wm.invalidFunctionalDelete:{[] ![`.wm.target;enlist (=;`v;2);0b;()]};
