# Check that a displayed route belongs to the current selection

The frozen third candidate showed two different answers on the same screen. After a reviewer replaced the callee with an unknown name and clicked Find path, the form explained that the name was invalid. The earlier valid path remained visible. Pressing Enter in either function field also left the search unsubmitted. This was reproduced in real Firefox with external networking disabled at measured viewport widths of 500 and 1,280 CSS pixels. [Registered controls](protocol.json) · [Original browser output](baseline.json)

In the corrected development explorer, editing an endpoint or scope dismisses the earlier result. Enter submits the form and puts keyboard focus on the result heading. Firefox followed the first hop using Tab and Enter to the exact application at risk.q line 1, byte column 23. Back recovered the revision-bound route. The reversed query and a wrong-revision bookmark each produced the expected separate outcome. Both tested widths fit horizontally. [Corrected observations](fixed.json)

Repeat the original and corrected cases with local builds and a prepared parser. The fixture creates its own synthetic Git project.

```sh
unshare -Urn sh -c 'ip link set lo up && exec python3 examples/call_path_keyboard/check.py --atlas "$1"' sh /staged/rc3/qatlas
unshare -Urn sh -c 'ip link set lo up && exec python3 examples/call_path_keyboard/check.py --atlas "$1" --fixed' sh /staged/development/qatlas
```
