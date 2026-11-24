/ Opt-in trace wrappers. The business implementation can also run without them.
.demo.begin:{[id]
 .sg.put `kind`topic`site`span!(`call;`.desk.book;`enter;`id`phase!(id;`enter))};
.demo.end:{[id]
 .sg.put `kind`topic`site`span!(`call;`.desk.book;`leave;`id`phase!(id;`return))};
.demo.book:{[id;qty]
 n:.desk.book[id;qty];
 .sg.put `kind`topic`site`rows!(`insert;`orders;`added;1j);
 n};
