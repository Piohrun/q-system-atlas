"""Verify the changed timer → measured busy window → actual callback source path in a bundle."""

import argparse
import json
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser_scale"))
from firefox import launch


def check(bundle):
    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Run with loopback enabled in a private network namespace")
    bundle = bundle.resolve()
    review = json.loads((bundle / "data/review.json").read_bytes())
    fact = next(
        f
        for row in review["timer_changes"]
        if row["path"] == "start.q"
        for f in row["head"]
        if f.get("milliseconds") == 10
    )
    obs = next(
        o
        for o in fact["observed_windows"]
        if o["process"].startswith("busy@") and o["href"].startswith("trace.html#")
    )
    page, anchor = obs["href"].split("#")
    with launch() as b:
        b.command("Navigate", {"url": (bundle / "review.html").as_uri() + "#timers"})
        b.click(f'#timers a[href="{obs["href"]}"]')
        target = "location.pathname.endsWith('/'+arguments[0]) && location.hash==='#'+arguments[1] && !!document.getElementById(arguments[1])"
        b.wait(target, [page, anchor])
        b.wait(
            "document.querySelector(':target')?.textContent.includes('6 of 6 measured callbacks exceeded')"
        )
        b.click(f'#{anchor} a[href*="path=application.q"][href*="line=4"]')
        b.wait(
            "location.pathname.endsWith('/source.html') && document.querySelector('#file').value==='application.q' && "
            "Number(document.querySelector('#line').value)===4 && location.hash.includes('column=1')"
        )
        b.command("Back")
        b.wait(target, [page, anchor])
        b.command("Navigate", {"url": (bundle / "index.html").as_uri() + "#runtime"})
        b.click('#content a[href="#timer-delivery"]')
        b.wait(target, ["index.html", "timer-delivery"])
        b.command("Refresh")
        b.wait(target, ["index.html", "timer-delivery"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bundle", type=Path)
    check(cli.parse_args().bundle)
    print("Verified changed setting, busy window, callback source, Back and explorer reload.")
