/ Explicit opt-in metadata capture. Load this file only in an instrumented worker.
/ init takes a bounded count and starts a fresh per-process sequence.
.atrace.init:{[n]
 if[not (type n) in -6 -7h;'`limit];
 if[not n within 0 1000000;'`limit];
 .atrace.limit:n;.atrace.seq:0j;.atrace.dropped:0j;};
.atrace.emit:{[kind;topic;peer;correlation;site;rows]
 .atrace.seq+:1;
 if[.atrace.seq>.atrace.limit;.atrace.dropped+:1;:()];
 -1 .j.j `record`seq`kind`topic`peer`correlation`site`rows!(`event;.atrace.seq;kind;topic;peer;correlation;site;rows);
 };
.atrace.finish:{[] -1 .j.j `record`last_seq`dropped!(`finish;.atrace.seq;.atrace.dropped);};
