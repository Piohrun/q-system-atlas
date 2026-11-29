/ List every top-level name bound to a lambda literal, as q's own parser reads the script.
/ Nothing in the listed files is evaluated. Statements are grouped by .Q.ld and passed to parse,
/ and value reads the globals of each compiled lambda. A statement that q cannot parse is counted.
/ usage: q oracle.q FILELIST OUT -q
files:read0 hsym `$.z.x 0;
out:hsym `$.z.x 1;

/ Globals a compiled lambda references, including those of nested lambdas.
globals:{[f] v:value f; g:1_ v 3; n:v where 100h=type each v; distinct g,raze .z.s each n};

/ (name;rhs) pairs of plain name assignments in one parsed statement.
assigns:{[t]
  if[0h<>type t; :()];
  if[0=count t; :()];
  h:first t;
  if[(3=count t) and (h~(:)) or h~(::);
    if[-11h=type t 1; :enlist[(t 1;t 2)],.z.s t 2];
    :()];
  if[h~";"; :raze .z.s each 1_ t];
  ()};

/ The last lambda in a chain a:b:{...} is the value of every name in it.
final:{[r] $[100h=type r;r; (0h=type r) and (3=count r) and (first[r]~(:)) or first[r]~(::); .z.s r 2; r]};

qualify:{[ns;n] s:string n; $[(s like ".*") or ns~enlist "."; s; ns,".",s]};

emit:{[h;r] neg[h] .j.j r;};

/ ns binds the name. ns0 is the namespace the statement was parsed in, where its lambdas resolve names.
row:{[file;ns;ns0;n;x] f:final x 1;
  `file`line`name`params`globals!(file;n;qualify[ns;x 0];string (value f) 1;qualify[ns0] each globals f)};

/ system "d .ns" as one expression of a statement: the namespace it selects, or ().
switch:{[e] $[(0h=type e) and (2=count e) and (system~first e) and 10h=type last e; $[(last e) like "d .*"; trim 2_ last e; ()]; ()]};

one:{[h;file]
  lines:@[read0; hsym `$file; {()}];
  r:@[.Q.ld; lines; {`err}];
  if[r~`err; emit[h] `file`error!(file;"statement grouping failed"); :()];
  ns:enlist ".";
  bad:0;
  i:0;
  while[i<count r 0;
    s:(),r[1] i; n:r[0] i; i+:1;
    $[s like "\\d *"; ns:trim first " /" vs 3_ s;
      (s like "/*") or (s like "\\*") or s like "[a-zA-Z])*"; ::;
      [t:@[parse; s; {`parseError}];
       $[t~`parseError; bad+:1;
         [exprs:$[(0h=type t) and (1<count t) and ";"~first t; 1_ t; enlist t];
          ns0:ns; j:0;
          while[j<count exprs;
            e:exprs j; j+:1;
            sw:switch e;
            $[count sw; ns:sw;
              [a:assigns e;
               a:a where {100h=type final x 1} each a;
               emit[h] each row[file;ns;ns0;n] each a]]]]]]];
    ];
  emit[h] `file`statements`unparsed!(file;count r 0;bad);
  };

h:hopen out;
{[h;f] .[one; (h;f); {[h;f;e] emit[h] `file`error!(f;e)}[h;f]]}[h] each files;
hclose h;
exit 0
