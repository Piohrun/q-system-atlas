.accgate.dispatch:{[handler;arg] handler[arg]};
.accgate.byName:{[selector] get selector};
.accgate.relay:{[link;batch] (neg link)(`quote;batch)};
.accgate.lookup:{[vec;idx] vec[idx]};
.accgate.quote:{[] ".accfeed.revise[]"};
.accgate.trap:{[callback;arg] @[callback;arg;{[err] err}]};
.accgate.fwd:{[] .accfeed.grouped[]};
.accgate.rel:{[] update flag:1b from `localbook};
