/ Each row is an explicit subscription to a topic on a local test connection.
.hub.members:([]peer:`symbol$();topic:`symbol$();socket:`int$());
.hub.connect:{[port;peer;topic]
 h:hopen `$":127.0.0.1:",port;
 `.hub.members insert (peer;topic;h);
 h};
.hub.disconnect:{[recipient]
 matches:select from .hub.members where peer=recipient;
 hclose first matches`socket;
 delete from `.hub.members where peer=recipient;
 };
.hub.route:{[recipient;requested]
 exec socket from .hub.members where peer=recipient,topic=requested};
.hub.deliver:{[peer;topic;token;px;action]
 handles:.hub.route[peer;topic];
 if[0=count handles;:`filtered];
 h:first handles;
 h(action;topic;token;px)};
if["recorded"~last .z.x;system "l publisher-probe.q"];
.hub.connect[.z.x 0;`$"book-a";`trade];
.hub.connect[.z.x 1;`$"book-b@1";`trade];
.hub.results:();
.hub.results:.hub.results,enlist .hub.deliver[`$"book-a";`quote;"quote-1";100;`trade];
.hub.results:.hub.results,enlist .hub.deliver[`$"book-a";`trade;"fanout";11;`trade];
.hub.results:.hub.results,enlist .hub.deliver[`$"book-b@1";`trade;"fanout";11;`trade];
.hub.results:.hub.results,enlist .hub.deliver[`$"book-b@1";`trade;"bad";-1;`trade];
.hub.disconnect[`$"book-b@1"];
.hub.connect[.z.x 2;`$"book-b@2";`trade];
.hub.results:.hub.results,enlist .hub.deliver[`$"book-b@2";`trade;"fanout";17;`trade];
.hub.results:.hub.results,enlist .hub.deliver[`$"book-b@2";`trade;"ack-only";23;`quietTrade];
.hub.disconnect[`$"book-a"];
.hub.disconnect[`$"book-b@2"];
-1 .j.j `replies`remaining!(.hub.results;count .hub.members);
if["recorded"~last .z.x;.atrace.finish[]];
exit 0
