"""Follow the changed fee calculation to the surviving sibling in the packaged offline review."""

import argparse
import json
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser_scale"))
from firefox import launch


def check(bundle):
    if [n for _, n in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Run in a private loopback network namespace")
    data = json.loads((bundle / "data/review.json").read_bytes())
    idx, change = next((i, c) for i, c in enumerate(data["changes"]) if c["name"] == ".front.calc")
    group = next(item["group"] for item in change["matching_source"] if item["label"] == "formerly shared")
    target = f"clone-change-{group}"
    with launch() as b:
        b.command("Navigate", {"url": (bundle.resolve() / "review.html").as_uri() + f"#change-{idx}"})
        b.click(f'#change-{idx} a[href="#{target}"]')
        b.wait(
            "location.hash==='#'+arguments[0] && document.getElementById(arguments[0]).closest('details').open",
            [target],
        )
        b.click(f'#{target} a[href*="side=head"][href*="path=back.q"]')
        b.wait(
            "location.pathname.endsWith('/source.html') && document.querySelector('#file').value==='back.q' && "
            "document.querySelector('#line').value==='3' && location.hash.includes('column=28')"
        )
        b.command("Back")
        b.wait("location.hash==='#'+arguments[0]", [target])
        b.click(f'#{target} a[href*="side=base"][href*="path=front.q"]')
        b.wait(
            "location.pathname.endsWith('/source.html') && document.querySelector('#file').value==='front.q' && "
            "document.querySelector('#line').value==='2' && location.hash.includes('column=31')"
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path)
    check(p.parse_args().bundle)
    print(
        "Verified changed calculation → source group → unchanged head sibling → Back → original base block."
    )
