# Follow two edits in a 4,805-line q module

One change allows a trade priced exactly at the cutoff to enter bucket 767. A second changes the 166th adjustment inside a 195-line calculation. Bucket 384 provides a control. With three synthetic trades, native q 4.1 returned `[12,12,192]` at base and `[12,22,193]` at head. The two source edits were at lines 4,606 and 4,778. The head module contains 769 functions and occupies 179,503 bytes. [Generator](generator.py) · [Native inputs](verify.q) · [Checked native results](native.json)

The 0.5.0-rc.1 CLI found exactly the two changed functions, with zero parse diagnostics. Three builds of a full offline bundle took a median of 2.05 s cold and 0.31 s warm. The highest per-process RSS was 116,312 KiB. All output hashes matched across the six builds. The reference commit still required opening the definition and scrolling to the late adjustment. The later source-review improvement provides direct links to the edited line on both sides. [Frozen protocol and limits](protocol.json) · [Raw sizes, times, Git citations and hashes](rc1.json)

```sh
python examples/large_module/generator.py --repo /tmp/atlas-policy
unshare --user --map-root-user --net -- env QATLAS_PARSER_DIR=/staged/parser \
  python examples/large_module/measure.py --repo /tmp/atlas-policy --atlas /staged/clean-atlas
python examples/large_module/measure.py --repo /tmp/atlas-policy --native-q /opt/approved-q/q
```

## Check an executable edit surrounded by comments

At Atlas commit `1bb1e6f`, the public order-book fixture checked the first inserted q token in a change that also added four lines of comments. It builds the normal bundle, opens the head edit and base context links in a fresh Firefox profile, and compares the rendered highlights with the committed bytes. A second generated repository exercises two fast paths. The 267,296-byte changed function exceeded the source budget. The other function changed only its explanation. Both retained the textual review and triggered zero additional parser calls. The receipt includes a single decision time per synthetic case. These times exclude initial indexing, browser startup and bundle rendering. [Retained observations](token-navigation.json) · [How to read edit links](../../docs/source.md#jump-to-the-first-changed-q-token)

Stage the [public Git repository](https://github.com/submartingle/orderbook-sim-q), the normal offline Atlas indexing tools, Firefox and an available prepared parser. Both revisions are hard-coded in the driver. The browser runs locally using only a private loopback interface.

```sh
unshare -Urn sh -c 'ip link set lo up && exec python3 examples/large_module/check_token_navigation.py --repo "$1"' \
  sh /staged/orderbook-sim-q.git
```
