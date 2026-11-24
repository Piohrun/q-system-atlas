/ Load explicitly in one test worker, once. Only static labels and opaque IDs cross this API.
/ init bounds event slots. Each retained string is limited to 192 printable ASCII bytes.
.atlasbuf.active:0b;
.atlasbuf.init:{[capacity]
 if[.atlasbuf.active;'`alreadyRecording];
 if[not (type capacity) in -6 -7h;'`capacity];
 if[not capacity within 0 100000;'`capacity];
 .atlasbuf.limit:capacity;.atlasbuf.buf:enlist (::);
 .atlasbuf.seq:0j;
 .atlasbuf.origin:.z.p;
 .atlasbuf.active:1b;};
.atlasbuf.label:{[v]
 if[-11h<>type v;'`label];
 t:string v;
 if[(not (count t) within 1 192)|0=count trim t;'`label];
 if[not all ("i"$t) within 32 126;'`label];};
.atlasbuf.id:{[v]
 if[(::)~v;:()];
 if[not (type v) in -10 10h;'`id];
 if[(not (count v) within 1 192)|0=count trim (),v;'`id];
 if[not all ("i"$v) within 32 126;'`id];};
.atlasbuf.parent:{[v]
 if[not -7h=type v;'`token];
 if[(not null v)&not v within 1,.atlasbuf.seq;'`token];};
.atlasbuf.next:{[]
 if[not .atlasbuf.active;'`notRecording];
 .atlasbuf.seq+:1;
 .atlasbuf.seq};
.atlasbuf.enter:{[name;site;parent]
 .atlasbuf.label name;.atlasbuf.label site;.atlasbuf.parent parent;
 n:.atlasbuf.next[];
 if[n>.atlasbuf.limit;:n];
 span:`id`phase`parent`clock`offset_ns!(n;`enter;parent;`.z.p;"j"$.z.p-.atlasbuf.origin);
 .atlasbuf.buf,:enlist `record`seq`kind`topic`site`span!(`event;n;`call;name;site;span);
 n};
.atlasbuf.leave:{[token;name;site;outcome]
 .atlasbuf.label name;.atlasbuf.label site;.atlasbuf.parent token;
 if[-11h<>type outcome;'`span];
 if[(null token)|not outcome in `return`error;'`span];
 n:.atlasbuf.next[];
 if[n>.atlasbuf.limit;:()];
 span:`id`phase`clock`offset_ns!(token;outcome;`.z.p;"j"$.z.p-.atlasbuf.origin);
 .atlasbuf.buf,:enlist `record`seq`kind`topic`site`span!(`event;n;`call;name;site;span);};
.atlasbuf.message:{[kind;topic;site;peer;correlation;withinSpan]
 if[-11h<>type kind;'`kind];
 if[not kind in `send`receive;'`kind];
 .atlasbuf.label topic;.atlasbuf.label site;.atlasbuf.id peer;.atlasbuf.id correlation;
 .atlasbuf.parent withinSpan;
 n:.atlasbuf.next[];
 if[n>.atlasbuf.limit;:()];
 .atlasbuf.buf,:enlist `record`seq`kind`topic`site`peer`correlation`within!(`event;n;kind;topic;site;peer;correlation;withinSpan);};
/ checkpoint returns the prefix in emission order. The caller owns file output.
.atlasbuf.checkpoint:{[] .j.j each 1_.atlasbuf.buf};
/ finish freezes the buffer, returns JSONL lines, and can be retried if saving fails.
.atlasbuf.finish:{[]
 lines:.atlasbuf.checkpoint[];
 drops:0|.atlasbuf.seq-.atlasbuf.limit;
 trailer:.j.j `record`last_seq`dropped!(`finish;.atlasbuf.seq;drops);
 .atlasbuf.active:0b;
 lines,enlist trailer};
