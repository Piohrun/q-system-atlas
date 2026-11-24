\l probe.q
.atrace.init[128];
.hub.originalConnect:.hub.connect;
.hub.connect:{[port;peer;topic]
 h:.hub.originalConnect[port;peer;topic];
 .atrace.emit[`subscribe;topic;peer;"subscription";`subscribed;0Nj];
 h};
.hub.originalDisconnect:.hub.disconnect;
.hub.disconnect:{[recipient]
 topics:exec topic from .hub.members where peer=recipient;
 .hub.originalDisconnect recipient;
 .atrace.emit[`unsubscribe;first topics;recipient;"subscription";`unsubscribed;0Nj];
 };
.hub.originalDeliver:.hub.deliver;
.hub.deliver:{[peer;topic;token;px;action]
 allowed:count .hub.route[peer;topic];
 if[allowed;.atrace.emit[`send;topic;peer;token;`sent;0Nj]];
 if[not allowed;.atrace.emit[`filter;topic;peer;token;`filtered;0Nj]];
 .hub.originalDeliver[peer;topic;token;px;action]};
