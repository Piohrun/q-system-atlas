"""Follow a changed insert through the retained fan-out capture using a local Firefox session."""
import argparse
import json
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser_scale"))
from firefox import launch


def check(bundle):
    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Enable loopback in a private Linux network namespace.")
    bundle = bundle.resolve()
    trace = json.loads((bundle / "data/trace.json").read_bytes())
    if trace["run_id"] != "fanout-reconnect-rejection-1":
        raise ValueError("Use the extended replay matrix bundle.")
    anchors = {(e["process"],e["seq"]): f"at-event-{i}" for i,e in enumerate(trace["events"])}
    marker = anchors["book-b@2",2]
    send, receive = anchors["tp",9], anchors["book-b@2",1]
    with launch() as b:
        def target(page, anchor):
            b.wait("location.pathname.endsWith('/'+arguments[0]) && location.hash==='#'+arguments[1] && "
                   "!!document.getElementById(arguments[1])", [page, anchor])

        b.command("Navigate", {"url": (bundle / "review.html").as_uri()+"#investigate-0"})
        b.click(f'#investigate-0 a[href="trace.html#{marker}"]')
        target("trace.html", marker)
        b.click(f'#{marker} a[href="#{send}"]', "Publisher tp #9")
        target("trace.html", send)
        b.command("Back")
        target("trace.html", marker)
        b.click(f'#{marker} a[href="#{receive}"]', "Subscriber receipt book-b@2 #1")
        target("trace.html", receive)
        b.command("Navigate", {"url": (bundle / "index.html").as_uri()+"#runtime"})
        b.click('#content a[href="#message-paths"]')
        target("index.html", "message-paths")
        rejected = anchors["book-b@1",4]
        b.click(f'#content a[href="#{rejected}"]', "reject book-b@1 #4")
        target("index.html", rejected)
        b.wait("document.querySelector(':target')?.textContent.includes('subscriber reported rejection for this delivery')")
        b.command("Back")
        target("index.html", "message-paths")
        b.command("Refresh")
        target("index.html", "message-paths")
        b.click('#content ol a[href*="path=sink.q"][href*="column=2"]')
        b.wait("location.pathname.endsWith('/source.html') && document.querySelector('#file').value==='sink.q' && "
               "Number(document.querySelector('#line').value)===7 && location.hash.includes('column=2')")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bundle", type=Path)
    check(cli.parse_args().bundle)
    print("Changed insert, publisher, subscriber, rejection, source, Back and reload verified.")
