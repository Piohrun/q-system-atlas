"""Check timer semantics using fresh native q processes and synthetic local scripts."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


CASES = [
    (r"\t", "12"), (r"\t 0", "0"), (r"\t 1", "1"), (r"\t 000250", "250"),
    (r"\t 250 ", "250"), (r"\t 250i", "12"), (r"\t 250j", "12"),
    (r"\t  250", "12"), ("\\t\t250", "250"), (r"\t 250 / note", "12"),
    (r"\t -1", "12"), (r"\t 1+2", "12"), (r"\ts 250", "12"), (r"\t:2 250", "12"),
    (r"\t 2147483646","2147483646"), (r"\t 2147483647","0W"), (r"\t 2147483648","12"),
    ('system "t 25";', "25"), ('system["t 25"];', "25"), ('.q.system "t 25";', "25"),
    ('system "t 25 ";', "12"), ('system["t 25";];', "12"), ('if[0b;system "t 25"];', "12"),
    ('if[1b;system "t 25"];', "25"), ('f:{system "t 25"};', "12"), ('f:{system "t 25"};f[];', "25"),
]


def run(binary, path, content):
    path.write_bytes(content.encode())
    with subprocess.Popen([binary, str(path), "-q"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, cwd=path.parent) as proc:
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise ValueError("Native fixture timed out")
        stdout, stderr = proc.communicate()
        lines = [line.removeprefix(b"RESULT ") for line in stdout.splitlines() if line.startswith(b"RESULT ")]
        if proc.returncode or stderr.strip() or len(lines) != 1:
            raise ValueError(f"Native fixture failed: {stderr[:300]!r}")
        return json.loads(lines[0])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--q", default="q")
    binary = shutil.which(p.parse_args().q)
    if not binary:
        p.error("A locally licensed q executable is required")
    with tempfile.TemporaryDirectory(prefix="atlas-native-timer-") as tmp:
        path = Path(tmp) / "fixture.q"
        records = []
        for command, expected in CASES:
            data = run(binary, path, 'system "t 12";\r\n' + command +
                       '\r\n-1 "RESULT ",.j.j (string .z.K;string .z.k;string system "t");\r\nexit 0;\r\n')
            if data[2] != expected:
                raise ValueError(f"Unexpected configured interval after {command!r}: {data[2]}")
            records.append(dict(command=command, setting=data[2]))
        # Reassigning the source name after registration leaves the copied function value in .z.ts.
        callback = run(binary, path, '''countTicks:0;
worker:{[x] countTicks+:1;if[countTicks=2;-1 "RESULT ",.j.j (countTicks;type x;system "t");exit 0]};
.z.ts:worker;
worker:{[x]exit 3};
\\t 12
''')
        if callback != [2,-12,12]:
            raise ValueError(f"Unexpected native callback observation: {callback!r}")
        print(json.dumps(dict(q_version=data[0], q_build=data[1], controls=records,
                              callback=dict(deliveries=callback[0], argument_type=callback[1],
                                            configured_ms=callback[2], used_value_at_assignment=True)), indent=2))


if __name__ == "__main__":
    main()
