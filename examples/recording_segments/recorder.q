/ Optional event-v2 recorder. Keys and sequence numbers belong to this one q process.
.sg.validText:{[s] (10h=type s)&(0<count s)&256>=count s};
if[not `initialized in key `.sg;.sg.initialized:0b];
.sg.start:{[runid;pid;session;capacity;rowbytes]
 if[.sg.initialized;'"already started"];
 if[not all .sg.validText each (runid;pid;session);'"invalid producer identity"];
 if[not (type capacity) in -6 -7h;'"invalid capacity"];
 if[not (type rowbytes) in -6 -7h;'"invalid row byte budget"];
 if[not capacity within 1 4096;'"invalid capacity"];
 if[not rowbytes within 64 65536;'"invalid row byte budget"];
 .sg.runid:runid;.sg.pid:pid;.sg.session:session;.sg.capacity:capacity;.sg.rowbytes:rowbytes;
 .sg.seq:0j;.sg.first:1j;.sg.number:1j;.sg.loss:0j;.sg.active:();
 .sg.pending:0b;.sg.closed:0b;.sg.closing:0b;.sg.packet:();.sg.initialized:1b;1b};
.sg.put:{[row]
 if[not .sg.initialized;'"not started"];
 if[.sg.closed|.sg.closing;'"event intake closed"];
 if[99h<>type row;'"event metadata requires a dictionary"];
 if[not all `kind`topic`site in key row;'"missing event identity"];
 if[not all (key row) in `kind`topic`site`peer`correlation`connection`rows`span`within`dispatch_result_type`timer`q_type;'"unknown event metadata"];
 if[(count .sg.active)>=.sg.capacity;.sg.seq+:1;.sg.loss+:1;:0b];
 line:.j.j (`record`seq!(`$"event-v2";.sg.seq+1)),row;
 .sg.seq+:1;
 if[.sg.rowbytes<count line;.sg.loss+:1;:0b];
 .sg.active,:enlist line;1b};
.sg.prepare:{[mode]
 if[not .sg.initialized;'"not started"];
 if[not mode in `checkpoint`finish;'"invalid segment mode"];
 if[.sg.closed;'"recorder finished"];
 if[.sg.pending;if[mode<>.sg.mode;'"other segment pending"];:.sg.packet];
 .sg.mode:mode;.sg.closing:mode=`finish;
 footer:`record`segment`run_id`process`first_seq`last_seq`dropped!(`$(string mode),"-v2";.sg.number;.sg.runid;.sg.pid;.sg.first;.sg.seq;.sg.loss);
 token:.j.j (`session`footer!(.sg.session;footer));
 .sg.packet:`token`segment`lines!(token;.sg.number;.sg.active,enlist .j.j footer);
 .sg.active:();.sg.loss:0j;.sg.first:.sg.seq+1;.sg.pending:1b;.sg.packet};
.sg.ack:{[token;submitted]
 if[not .sg.initialized;'"not started"];
 if[not .sg.pending;'"no pending segment"];
 if[not token~.sg.packet`token;'"stale or foreign acknowledgement"];
 if[not submitted~("\n" sv .sg.packet`lines),"\n";'"acknowledged bytes differ from prepared segment"];
 .sg.pending:0b;.sg.packet:();.sg.number+:1;.sg.closed:.sg.closing;.sg.closed};
.sg.status:{[] `seq`active`dropped`pending`number`closed!(.sg.seq;count .sg.active;.sg.loss;.sg.pending;.sg.number;.sg.closed)};
