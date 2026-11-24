/ Independent synthetic source. Public applications are inspected only as Git blobs.
.ev.literal:{[] .Q.dpft[`:db;2040.01.02;`sym;`trades]}
.ev.dynamic:{[root;part;tab] "£";.Q.dpt[root;part;tab]}
.ev.plan:{[] .Q.dpt[`:db;;`trades]}
.ev.defer:{[] {[] .Q.dpt[`:db;2040.01.02;`trades]}}
.ev.skipped:{[] if[0b;.Q.dpt[`:db;2040.01.02;`trades]];`skipped}
.ev.text:{[] ".Q.dpt[`:db;2040.01.02;`trades]"}
.evshadow.dpt:{[root;part;tab] `localOnly}
.ev.other:{[] .evshadow.dpt[`:db;2040.01.02;`trades]}
.ev.multi:{[peer;root;part] .Q.hdpf[peer;root;part;`sym]}
.ev.long:{[root;part] .Q.dpfts[root;part;`sym;`trades;`evdomain]}
.ev.unsorted:{[root;part] .Q.dpts[root;part;`trades;`evdomain]}
