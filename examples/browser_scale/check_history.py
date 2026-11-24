"""Check same-route search, reload, backward/forward travel and Escape in the fixed browser UI."""
import argparse
from pathlib import Path
import socket

from firefox import launch
from measure import FUNCTION, PROTOCOL, RESULT


def check(bundle):
    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Use an isolated Linux network namespace with loopback enabled.")
    fn = PROTOCOL["corpora"]["synthetic"]["function"]
    with launch() as browser:
        browser.command("Navigate", {"url": (bundle / "index.html").resolve().as_uri()})

        def open_result():
            found = browser.js("""const label=arguments[0]; const n=Array.from(document.querySelectorAll('.row strong'))
                                  .find(el=>el.textContent===label); if(n)n.closest('a').click(); return !!n;""", fn)
            if not found:
                raise ValueError("Expected function missing from the results")
            browser.wait(FUNCTION, [fn])

        browser.type_into("#query", fn)
        browser.wait(RESULT, [fn])
        open_result()
        original = browser.js("return location.href")

        # The result and current function have the same URL, but represent separate visible states.
        browser.type_into("#query", fn)
        browser.wait(RESULT, [fn])
        open_result()
        browser.command("Back")
        browser.wait(RESULT, [fn])
        if browser.js("return location.href") != original:
            raise ValueError("Back changed the originating function URL")
        browser.command("Refresh")
        browser.wait(RESULT, [fn])
        browser.command("Forward")
        browser.wait(FUNCTION, [fn])
        browser.command("Back")
        browser.wait(RESULT, [fn])
        browser.js("""document.querySelector('#query').dispatchEvent(new KeyboardEvent('keydown', {key:'Escape',bubbles:true}))""")
        browser.wait(FUNCTION, [fn])
        browser.command("Refresh")
        browser.wait(FUNCTION, [fn])
        if browser.js("return document.querySelector('#query').value") != "":
            raise ValueError("Cleared search reappeared on reload")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("synthetic_bundle", type=Path)
    check(cli.parse_args().synthetic_bundle)
    print("Same-URL results, retrieval after reload, Back, Forward and Escape passed.")
