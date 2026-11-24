"""Exercise document symbols and definition lookups in one q-lang-server distribution."""
import argparse
import hashlib
import json
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


WHEEL = "ba66c1896921e6378e280035199b9d732a6a13dae1f8492b3b30c67e09d217d6"


def send(proc, **message):
    body = json.dumps({"jsonrpc": "2.0", **message}).encode()
    proc.stdin.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
    proc.stdin.flush()


def receive(proc):
    fields = {}
    while (line := proc.stdout.readline()) != b"\r\n":
        if not line:
            raise EOFError("Language server closed its output")
        name, value = line.decode().split(":", 1)
        fields[name.lower()] = value.strip()
    return json.loads(proc.stdout.read(int(fields["content-length"])))


def request(proc, ident, method, params=None):
    fields = {} if params is None else {"params": params}
    send(proc, id=ident, method=method, **fields)
    while True:
        message = receive(proc)
        if "method" not in message and message.get("id") == ident:
            if "error" in message:
                raise ValueError(message)
            return message["result"]
        if "method" in message and "id" in message:
            send(proc, id=message["id"], error={"code": -32601, "message": "Unsupported client request"})


def check(executable, root):
    src = root / "src"
    src.mkdir()
    calc = src / "calc.q"
    caller = src / "caller.q"
    calc.write_text(".calc.double:{2*x};\n")
    caller.write_text('.desk.run:{.calc.double[x]};\n.desk.indirect:{value x};\n')
    proc = subprocess.Popen([executable], cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        request(proc, 1, "initialize", {"processId": None, "rootUri": root.as_uri(),
                "workspaceFolders": [{"name": "synthetic", "uri": root.as_uri()}], "capabilities": {}})
        send(proc, method="initialized", params={})
        for path in [calc, caller]:
            send(proc, method="textDocument/didOpen", params={"textDocument": {
                "uri": path.as_uri(), "languageId": "q", "version": 1, "text": path.read_text()}})
        document = {"textDocument": {"uri": caller.as_uri()}}
        symbols = request(proc, 2, "textDocument/documentSymbol", document)

        def lookup(ident, line, column):
            return request(proc, ident, "textDocument/definition", {
                **document, "position": {"line": line, "character": column}})

        direct = lookup(3, 0, 16)
        indirect = lookup(4, 1, 22)
        labels = sorted([s["name"], s["location"]["range"]["start"]["line"]] for s in symbols)
        assert labels == [[".desk.indirect", 1], [".desk.run", 0]]
        assert all(s["location"]["uri"] == caller.as_uri() for s in symbols)
        assert len(direct) == 1 and direct[0]["uri"] == calc.as_uri()
        assert direct[0]["range"] == {"start": {"line": 0, "character": 0},
                                      "end": {"line": 0, "character": 18}}
        assert indirect is None
        request(proc, 5, "shutdown")
        send(proc, method="exit")
        proc.stdin.close()
        if proc.wait(timeout=5) != 0:
            raise RuntimeError("Language server failed at shutdown")
        return {"wheel_sha256": WHEEL, "caller_symbols_zero_based": labels,
                "direct_target": {"path": "src/calc.q", "range_zero_based": direct[0]["range"]},
                "definition_on_implicit_x_in_value_x": indirect}
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    wheel = parser.parse_args().wheel
    signal.alarm(20)
    if hashlib.sha256(wheel.read_bytes()).hexdigest() != WHEEL:
        raise ValueError("Unexpected q-lang-server distribution")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        executable = root / "qls"
        with ZipFile(wheel) as archive:
            executable.write_bytes(archive.read("q_lang_server-1.0.6.data/scripts/qls"))
        executable.chmod(0o700)
        print(json.dumps(check(executable, root), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
