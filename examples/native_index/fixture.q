/ Constructs where a reader of q source and q's own parser can disagree.
/ q parses this file for the recorded oracle rows. Nothing here is loaded or run.
.ni.leaf:{[a] a};
.ni.pair:{[a;b] a+b};
.ni.applied:{[a] {.ni.leaf x}[a]};
.ni.juxtaposed:{[a] {.ni.leaf x} a};
.ni.guarded:{[a] @[{.ni.leaf x};a;{[e] .ni.pair[e;0]}]};
.ni.dotted:{[a] .[{.ni.pair[x;y]};(a;1);{0}]};
.ni.context:{[cfg;xs] {[cfg;n] .ni.pair[cfg;n]}[cfg] each xs};
.ni.stored:{[a] h:{.ni.leaf x}; h a};
.ni.passed:{[xs] .ni.pair[3;{.ni.leaf x}]};
.ni.inquery:{[t] select v:{.ni.leaf x} each px from t};
.ni.functional:{[t;aggs] ?[t;();0b;raze {.ni.leaf x}'[aggs]]};
.ni.shadow:{[a] helper:{x}; {.ni.leaf helper x}[a]};
.ni.append:{[rows] .ni.table,:rows; .ni.count+:1};
.ni.write:{[m;p] (hsym `$p) 0:.ni.leaf m; ::};
system "d .nia";
alpha:{[a] a+1};
beta:{alpha x};
system "d .";
system "d .nib"; gamma:{[a] a}; delta:{gamma x}; system "d ."
system "d .nid";

  / q reads the indented lines as more of the statement above.
  epsilon:{[a] a};
  zeta:{epsilon x};
system "d .";
\d .nic
reset:init:{.ni.leaf 0}
user:{reset[]; init[]}
\d .
outer:{.ni.leaf x};
 continued:{outer x};
