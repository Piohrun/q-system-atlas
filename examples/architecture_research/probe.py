"""Compile and exercise pinned public implementations with staged dependencies."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile


HERE = Path(__file__).resolve().parent
PINS = {
    "structurizr": "ad34036c5a1227535fc9adea9a0f97de5962189d",
    "codemap": "996b1fde065f61750017fa23ea0b53affa882926",
    "codecharta": "fff099cb5ff4c68e078dd6a2c0de2c23b69cf292",
    "understand_anything": "8ec75de1de8c9d2eef685d8d6cbc50782ad31fbb",
}
JARS = {
    "commons-logging-1.4.0.jar": "d175dbd751dd782a63bde28c7a039520e971f25e84b79c19b8435edc3603e0dc",
    "jackson-annotations-2.22.jar": "21ddb598807d3a51a876704eb979d9296e1c6a6f47ab1826ff88c6d6a127a2d0",
    "jsr305-3.0.2.jar": "766ad2a0783f2687962c8ad74ceecc38a28b9f72a2d085ee438b7813e928d0c7",
}
STRUCTURIZR_CORE = "structurizr-core/src/main/java"
CONVERTER = "visualization/app/codeCharta/stores/fileStore/loaders/ccJson/util/ccJson2/ccJson2ToCCFile.ts"
UA_ANALYZER = "understand-anything-plugin/packages/core/src/analyzer/"


def run(*command, cwd):
    return subprocess.run(command, cwd=cwd, check=True, stdout=subprocess.PIPE).stdout


def extract_pinned(repo, project, path, temp):
    archive = run("git", "archive", PINS[project], path, cwd=repo)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(temp, filter="data")


def codemap_probe(repo, temp):
    extract_pinned(repo, "codemap", "src/codemap", temp)
    sys.path.insert(0, str(temp / "src"))
    from codemap.application.analyzer import analyze
    from codemap.application.config import CodeMapConfig
    from codemap.application.scanner import scan_repository

    root = temp / "codemap-fixture"
    root.mkdir()
    files = {"worker.q": "\\l calc.q\n.calc.double[2]\n", "calc.q": ".calc.double:{2*x}\n",
             "worker.py": "import calc\n", "calc.py": "x = 3\n"}
    for name, content in files.items():
        (root / name).write_text(content)
    config = CodeMapConfig(repo_path=root, enable_git=False)

    def scan():
        graph = analyze(scan_repository(config), config)
        return {"files": sorted(graph.nodes),
                "edges": sorted([item.source, item.target] for item in graph.edges)}

    default = scan()
    config.supported_extensions = config.supported_extensions | {".q"}
    extended = scan()
    assert default == {"files": ["calc.py", "worker.py"], "edges": [["worker.py", "calc.py"]]}
    assert extended == {"files": sorted(files), "edges": default["edges"]}
    return {"default": default, "q_extension_added": extended}


def java_probe(repo, jars, temp):
    for name, expected in JARS.items():
        if hashlib.sha256((jars / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected dependency bytes for {name}")
    extract_pinned(repo, "structurizr", STRUCTURIZR_CORE, temp)
    classes = temp / "classes"
    classes.mkdir()
    classpath = os.pathsep.join(str(jars / name) for name in JARS)
    sources = sorted((temp / STRUCTURIZR_CORE).rglob("*.java"))
    # Relative inputs keep the response file valid when a checkout path contains spaces.
    (temp / "sources.txt").write_text("".join(p.relative_to(temp).as_posix() + "\n" for p in sources))
    run("javac", "--release", "21", "-proc:none", "-cp", classpath, "-d", classes,
        "@sources.txt", HERE / "ViewProbe.java", cwd=temp)
    return json.loads(run("java", "-cp", os.pathsep.join((str(classes), classpath)), "ViewProbe", cwd=temp))


def ts_probes(codecharta, understand_anything, temp):
    sources = [(codecharta, "codecharta", CONVERTER)]
    sources.extend((understand_anything, "understand_anything", UA_ANALYZER + name + ".ts")
                   for name in ("tour-generator", "layer-detector"))
    for repo, project, source in sources:
        (temp / Path(source).name).write_bytes(run("git", "show", PINS[project] + ":" + source, cwd=repo))
    # All imports for these three isolated modules are TypeScript types.
    run("tsc", "--target", "es2020", "--module", "commonjs", "--noCheck", "--noResolve",
        "--outDir", "js", *(Path(source).name for _, _, source in sources), cwd=temp)
    return json.loads(run("node", HERE / "views.cjs", temp / "js", cwd=temp))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("structurizr", "codecharta", "codemap", "understand-anything", "jars"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        results = ts_probes(args.codecharta, args.understand_anything, temp)
        results["codemap"] = codemap_probe(args.codemap, temp)
        results["structurizr"] = java_probe(args.structurizr, args.jars.resolve(), temp)
    print(json.dumps({"source_revisions": PINS, "observed": results}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
