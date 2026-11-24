"""Check three published source histories from local Git objects using the ordinary Atlas CLI."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ATLAS = Path(__file__).resolve().parents[2] / "qatlas"
TICK_BASE = "a7c0083cf5b82d812af03c060e4cff67d941cbdf"
TICK_HEAD = "afc67eda6dfbb2ca89322f702db23ee68c2c7be3"
TORQ_BASE = "a4aff2e1a0ebb1b4e2aa0cc6f45e30087eeb06e7"
PARTITION = "b882e1040af67df5ca131e71775d175ba91e6bb5"
REPLAY = "7e9f4bcda2986709e6fc68c768d01931d462e602"
STARTUP = "code/wdb/origstartup.q"


def history(repo, target, kind, path, base, head, cache):
    args = [ATLAS, "history", target, "--kind", kind, "--repo", repo, "--base", base, "--head", head,
            "--path", path, "--format", "json", "--cache", cache]
    return json.loads(subprocess.check_output(args))


def verify(condition, claim):
    if not condition:
        raise ValueError(claim)
    print("PASS · " + claim)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tick", type=Path, required=True)
    parser.add_argument("--torq", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="atlas-history-check-") as tmp:
        cache = Path(tmp) / "parse.sqlite"
        tick = history(args.tick, ".u.add", "function", "tick/u.q", TICK_BASE, TICK_HEAD, cache)
        events = tick["events"]
        verify(tick["transitions_examined"] == 3 and [e["revision"] for e in events] == [TICK_HEAD],
               "Three kdb+tick transitions yield one .u.add source edit.")
        after = events[0]["changes"][0]["after"][0]
        verify(after["line"] == 14 and '`g#' in after["excerpt"], "The revised tick/u.q:14 contains the attribute application.")

        torq = history(args.torq, ".wdb.startup", "function", STARTUP, TORQ_BASE, REPLAY, cache)
        events = torq["events"]
        verify(torq["transitions_examined"] == 9 and [e["revision"] for e in events] == [PARTITION, REPLAY],
               "Nine TorQ transitions yield two edits to the startup definition in the selected file.")
        focus = events[0]["changes"][0]["first_edit"]
        verify(focus["after"]["line"] == 18 and "initmissingtables[currentpartition]" in focus["after"]["excerpt"] and
               "initmissingtables[]" in focus["before"]["excerpt"], "The earlier edit passes currentpartition on line 18.")
        verify(events[1]["changes"][0]["first_edit"]["after"]["line"] == 19,
               "The later startup edit begins on line 19 at the replay threshold block.")

        field = history(args.torq, ".sub.SUBSCRIPTIONS.table", "field", STARTUP, TORQ_BASE, REPLAY, cache)
        events = field["events"]
        verify([e["revision"] for e in events] == [REPLAY], "Only the replay threshold edit introduces the field use.")
        site = events[0]["changes"][0]["after"][0]
        verify((site["owner"], site["line"], site["excerpt"]) ==
               (".wdb.startup", 21, "exec table from .sub.SUBSCRIPTIONS"),
               "The field evidence points to the query in .wdb.startup at line 21.")


if __name__ == "__main__":
    main()
