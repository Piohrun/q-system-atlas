/ Opt-in trace wrappers. The business implementation can also run without them.
.demo.begin:{[id]
 .sg.put `kind`topic`site`span!(`call;`.demo.invoke;`enter;`id`phase!(id;`enter))};
.demo.end:{[id]
 .sg.put `kind`topic`site`span!(`call;`.demo.invoke;`leave;`id`phase!(id;`return))};
.demo.book:{[id;qty]
 n:.desk.book[id;qty];
 .sg.put `kind`topic`site`rows!(`insert;`orders;`added;1j);
 n};
/ Rotate inside the measured q call. The return is queued in the next segment.
.demo.invoke:{[id;qty;span]
 .demo.begin span;
 result:.demo.book[id;qty];
 .sg.prepare `checkpoint;
 .demo.end span;
 result};
