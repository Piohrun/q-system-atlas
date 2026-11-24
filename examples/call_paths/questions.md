# Point-to-point call-site questions

Register these questions before running the new finder. An engineer working offline wants to inspect the actual q expressions between two selected functions at one Git revision. Existing impact starts from a changed definition and walks toward possible callers. Existing explorer function cards show direct neighbours. This experiment starts from a caller, chooses a destination and follows source applications toward it without making the engineer assemble successive neighbour lists.

| Input | Expected evidence |
| --- | --- |
| KX kdb+tick `85c08ff192b0a103b323246c7300a37919be6159`, both definitions in `tick/u.q` | From `.u.sub` to `.u.sel`, show the two directed hops through `.u.add` with the application token on line 16 and then on line 14. Identify the recursive subscription branch without looping. Searching from `.u.sel` back to `.u.sub` must not reverse the edges. |
| Synthetic q process with a common entry, two equally short branches and a cycle | Show the deterministic shortest source route, flag equally short alternatives, and locate each caller's actual expression in Git bytes. A conditional call is possible and its recorded guard, if available, accompanies the hop. Reversing the endpoints or limiting depth must explain the result. |
| Two named processes, one shared module and same-named definitions | Keep one scope throughout. An intermediate file shared by both cannot bridge two disjoint processes. Two definitions in one scope, a guarded reassignment, a known data binding, an unknown bracket application and qSQL column ambiguity each need their own honest boundary. |
| Static HTML opened from disk | A reviewer selects a caller and callee, follows a cited source token, then returns to the same ordered route. A personal agent can request the same answer and limitations in CLI JSON. |

Bound work and output. Distinguish a same-endpoint zero-hop answer, an exhausted search, a truncated frontier and a known named application with competing candidate locations. Source presence cannot establish runtime call delivery, function-versus-index behavior or business impact. [Existing source impact](../../docs/impact.md) · [Public input](https://github.com/KxSystems/kdb-tick/blob/85c08ff192b0a103b323246c7300a37919be6159/tick/u.q)
