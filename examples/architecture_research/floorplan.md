# What Floorplan contributes to Atlas

Use the guided overview and the directed path query as design references. Both can work from a supplied graph in an isolated environment. The important difference for a q reviewer appears when the meaning of a connection changes. A price writer and a risk reader can still have the same names after an edit changes which table they affect. Atlas needs the revision, source location, process scope and basis for each hop.

## What the two tools found

We ran Floorplan 0.11.0 and Atlas 0.5.0-rc.2 against two synthetic Git revisions. The only committed change added a backtick to the table operand of a qSQL update. A pair of Python files supplied a separate positive control for Floorplan’s scanner. All scans, builds, refreshes, queries and Firefox runs took place inside a loopback-only network namespace. The map used a small authored architecture file. No agent service, package install or q execution was involved. [Executable probe](floorplan.py) · [Recorded results](floorplan-observed.json)

| Question | Measured result |
| --- | --- |
| Can Floorplan identify a normal import? | It recognized both Python functions and linked the caller’s file to the imported file. A later body edit in Python produced one edited file on refresh. |
| Can its scanner follow q? | All seven q files were classified as `other`. The default map had zero q file cards. Explicit inclusion made all seven visible, with no q symbols or content fingerprints. Refresh reported zero edited files for the backtick change. |
| What did Atlas find in the same change? | It located the new possible named write to `trade.px` on line 2 and found possible readers, including `.risk.exposure`. The target depends on the invocation namespace. The experiment supplied no runtime observation of the write. |
| Could Floorplan display a map with zero inference? | Its build accepted manually supplied architecture, edges and tour stops. Its query found the authored forward route and no reverse route. The exported HTML opened from disk in Firefox. The reviewer controls advanced through Price update, Risk reports and Checks. |
| Could it display an Atlas-derived result? | We fed a real Atlas writer, field and reader into its build. The graph retained the supplied labels and both source coordinates. Its shortest-path command returned two `data` hops and omitted the individual edge labels. The path answer alone could not distinguish the possible write from the possible read. |

Two independent runs returned byte-identical **measurement summaries**. Upstream scan and graph files contain build times and local context. Atlas's frozen Git reports remain the reproducible record. Both projects' code was read at the pins in the results. The experiment demonstrates navigation and q coverage on this fixture. Its effect on an engineer’s time to answer is still unmeasured.

## What happened on TorQ

On a real public deployment framework, the distinction was between seeing a file and understanding a change. With the `other` category explicitly included, Floorplan listed **all 218 q files** at the Anycache revision and detected all four newly added q file paths. It extracted zero q symbols or q content fingerprints. At an earlier revision Git recorded a change inside `code/common/dbwriteutils.q` that altered how `.save.postreplay` is bound. Floorplan’s refresh reported zero edited q files. The intervening documentation-only change correctly produced no q edits. We ran the three transitions twice against clean checkouts with external networking disabled. All q source remained data. [Raw per-revision results](floorplan-torq.json) · [Reproduction](floorplan_public.py) · [Public rebinding change](https://github.com/AquaQAnalytics/TorQ/commit/7e77714a62fb49dc42b11500a96bcfa535ce9a19) · [Public Anycache change](https://github.com/AquaQAnalytics/TorQ/commit/6097ce59849b786252738fa032e439e17879009f)

## What to adopt

- **A route between two selected things.** Floorplan’s query uses a directed breadth-first search, so a reviewer can start at a familiar component and ask how it reaches another. For Atlas, keep an actual q source citation and process scope on every candidate hop. Preserve any unresolved boundary. A subscriber’s runtime receipt requires its own evidence. [Directed query implementation](https://github.com/haydenschmitty/floorplan/blob/94f81b463b7617e06d873ac71323ce71644c8399/skills/floorplan/assets/graph-query.js#L136)
- **A small guided map.** Floorplan’s authorable “Start here” stops relate a question to the part of the diagram that answers it. Atlas already supports versioned capabilities, tours and exact source anchors. Use that material when leading the reader from a business question into the source and recorded observations. Floorplan assigns each mapped file to one deepest matching node. Atlas allows the same script to participate in several declared q processes. [Tour implementation](https://github.com/haydenschmitty/floorplan/blob/94f81b463b7617e06d873ac71323ce71644c8399/skills/floorplan/assets/ui/40-tour.js) · [Assignment and flow schema](https://github.com/haydenschmitty/floorplan/blob/94f81b463b7617e06d873ac71323ce71644c8399/skills/floorplan/references/schema.md)
- **Keep a viewer adapter optional.** A Floorplan board can accompany a mixed Python, JavaScript and q system if a team already uses it. Atlas should continue to own q parsing, revision comparisons, runtime and lineage evidence. Floorplan’s normal architecture, descriptions and Ask workflow uses a coding agent. The manual build above established exactly which presentation steps can run without one. [Upstream workflow](https://github.com/haydenschmitty/floorplan/blob/94f81b463b7617e06d873ac71323ce71644c8399/docs/how-it-works.md) · [File classification](https://github.com/haydenschmitty/floorplan/blob/94f81b463b7617e06d873ac71323ce71644c8399/skills/floorplan/scripts/lib/common.mjs#L171)

Atlas now implements the directed call finder in its own offline CLI and browser. In public kdb+tick it finds the two source applications from subscription through registration to table selection. Each hop opens the original q token and shows any recognized condition. A reviewer can try the same interaction with the redistributable synthetic risk example. [User guide](../../docs/call-paths.md) · [Source, Firefox and scale checks](../call_paths/README.md)

The Floorplan source has an MIT license with a notice requirement. Its bundled ELK layout code carries EPL-2.0 and the bundled Inter and JetBrains Mono fonts carry SIL OFL-1.1. This study adds a probe and measurements to Atlas. Floorplan remains an external research checkout. [MIT notice](https://github.com/haydenschmitty/floorplan/blob/94f81b463b7617e06d873ac71323ce71644c8399/LICENSE) · [Layout license](https://github.com/haydenschmitty/floorplan/blob/94f81b463b7617e06d873ac71323ce71644c8399/skills/floorplan/assets/vendor/elkjs-LICENSE.md) · [Font notices](https://github.com/haydenschmitty/floorplan/tree/94f81b463b7617e06d873ac71323ce71644c8399/skills/floorplan/assets/vendor/fonts)

Run the probe with a staged Node.js, Git, Python, the Atlas parser and Firefox.

```sh
unshare -Urn sh -c 'ip link set lo up && exec python3 examples/architecture_research/floorplan.py --floorplan "$1" --atlas "$2" --browser' sh /staged/floorplan /staged/atlas
```
