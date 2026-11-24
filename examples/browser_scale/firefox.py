"""Drive the existing offline Firefox/Marionette fixture with a new profile for each run."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time


class Browser:
    def __init__(self, channel, process):
        self.stream = channel.makefile("rwb", buffering=0)
        self.process = process
        self.serial = 0
        self.read()
        self.command("NewSession", {"capabilities": {}})
        self.command("SetWindowRect", {"width": 1280, "height": 900})

    def read(self):
        n = bytearray()
        while True:
            char = self.stream.read(1)
            if char == b":":
                break
            if not char or not char.isdigit():
                raise ValueError("Invalid Marionette frame")
            n.extend(char)
        remaining = int(n)
        parts = bytearray()
        while remaining:
            part = self.stream.read(remaining)
            if not part:
                raise ValueError("Truncated Marionette response")
            parts.extend(part)
            remaining -= len(part)
        return json.loads(parts)

    def command(self, method, params=None):
        self.serial += 1
        payload = json.dumps([0, self.serial, "WebDriver:" + method, params or {}]).encode()
        self.stream.write(str(len(payload)).encode() + b":" + payload)
        message = self.read()
        if message[:2] != [1, self.serial] or message[2]:
            raise ValueError(f"{method}: {message[2]}")
        return message[3]

    def js(self, script, *args):
        return self.command("ExecuteScript", {"script": script, "args": list(args)})["value"]

    def click(self, selector, label=None):
        # Activate the actual rendered link or control. No synthetic changes to the router.
        clicked = self.js("""const [selector, label] = arguments;
          const node = Array.from(document.querySelectorAll(selector)).find(n => label === null || n.textContent === label);
          if (node) node.click(); return !!node;""", selector, label)
        if not clicked:
            raise ValueError(f"Control missing: {selector}, {label}")

    def type_into(self, selector, text):
        ref = self.command("FindElement", {"using": "css selector", "value": selector})["value"]
        element = ref["element-6066-11e4-a52e-4f735466cecf"]
        self.command("ElementClear", {"id": element})
        self.command("ElementSendKeys", {"id": element, "text": text, "value": list(text)})

    def wait(self, expression, args=(), timeout=3):
        until = time.monotonic() + timeout
        while True:
            if self.js("return Boolean(" + expression + ")", *args):
                self.command("ExecuteAsyncScript", {"script":
                    "const done=arguments[arguments.length-1];requestAnimationFrame(()=>requestAnimationFrame(()=>done(true)));",
                    "args": []})
                return
            if time.monotonic() >= until:
                raise ValueError("Expected rendered destination did not appear")
            time.sleep(.015)

    def footprint(self):
        """Checkpoint PSS, summing resident pages proportionally across this browser's process tree."""
        todo, seen = [self.process.pid], set()
        total = 0
        measured = 0
        while todo:
            pid = todo.pop()
            if pid in seen:
                continue
            seen.add(pid)
            proc = Path("/proc") / str(pid)
            try:
                for children in (proc / "task").glob("*/children"):
                    todo.extend(int(x) for x in children.read_text().split())
                sample = (proc / "smaps_rollup").read_text()
                total += next(int(line.split()[1]) for line in sample.splitlines() if line.startswith("Pss:"))
                measured += 1
            except (PermissionError, FileNotFoundError, ProcessLookupError):
                pass
        return {"pss_kib": total if measured == len(seen) else None, "processes": len(seen), "readable_processes": measured}


@contextmanager
def launch():
    with TemporaryDirectory(prefix="qatlas-firefox-") as tmp:
        with socket.socket() as alloc:
            alloc.bind(("127.0.0.1", 0))
            port = alloc.getsockname()[1]
        Path(tmp, "user.js").write_text(f'user_pref("marionette.port", {port});\n')
        proc = subprocess.Popen(["firefox", "--headless", "--no-remote", "--marionette", "--profile", tmp],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env=dict(os.environ, MOZ_CRASHREPORTER_DISABLE="1"))
        try:
            deadline = time.monotonic() + 18
            while True:
                try:
                    channel = socket.create_connection(("127.0.0.1", port), .5)
                    break
                except OSError:
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("Firefox did not open its local Marionette listener")
                    time.sleep(.04)
            with channel:
                channel.settimeout(25)
                browser = Browser(channel, proc)
                try:
                    yield browser
                finally:
                    browser.stream.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
