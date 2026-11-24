"""Replay the registered browser tasks against local Atlas bundles in an isolated Linux network namespace."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import socket
from statistics import median
import subprocess
from time import perf_counter

from firefox import launch

HERE = Path(__file__).resolve().parent
PROTOCOL = json.loads((HERE / "protocol.json").read_text())
SAME_LINE = ("location.pathname.endsWith('/source.html') && document.querySelector('#file')?.value===arguments[0] && "
             "document.querySelector('#side')?.value==='head' && Number(document.querySelector('#line')?.value)===arguments[1] && "
             "document.querySelector('.source-line.current code')?.textContent===arguments[2]")
FUNCTION = "document.querySelector('#content .fn-title')?.textContent===arguments[0]"
RESULT = "document.querySelector('#query')?.value===arguments[0] && Array.from(document.querySelectorAll('.row strong')).some(n=>n.textContent===arguments[0])"


def trial(browser, bundle, case, sample):
    runs, memory = sample["stages"], sample["memory"]
    if not (bundle / "index.html").is_file():
        raise ValueError(f"Missing bundle in {bundle}")

    def stage(name, action, expected, *args):
        start = perf_counter()
        try:
            action()
            browser.wait(expected, args, timeout=3)
        except ValueError as exc:
            state = browser.js("""return {page:location.pathname.split('/').pop()+location.hash, query:document.querySelector('#query')?.value,
              heading:document.querySelector('h1')?.textContent, current:document.querySelector('.source-line.current code')?.textContent}""")
            runs[name] = {"correct": False, "reason": str(exc), "state": state}
            return False
        runs[name] = {"correct": True, "ms": round((perf_counter() - start) * 1000, 1)}
        return True

    def search(query):
        browser.type_into("#query", query)

    def result_click(name):
        found = browser.js("""const n=Array.from(document.querySelectorAll('#content .row strong')).find(n=>n.textContent===arguments[0]);
                              if(n)n.closest('a').click();return !!n;""", name)
        if not found:
            raise ValueError("Expected search result was absent")

    def report_source():
        found = browser.js("""const section=document.getElementById(location.hash.slice(1));
          const link=Array.from(section?.querySelectorAll('a')||[]).find(a=>{
            const u=new URL(a.href),h=new URLSearchParams(u.hash.slice(1));return u.pathname.endsWith('/source.html')
            && h.get('side')==='head' && h.get('path')===arguments[0] && h.get('line')===String(arguments[1]);});
          if(link)link.click();return !!link;""", case["path"], case["line"])
        if not found:
            raise ValueError("The investigation has no exact head source citation")

    memory["blank_profile"] = browser.footprint()
    stage("fresh_explorer", lambda: browser.command("Navigate", {"url": (bundle / "index.html").as_uri()}),
          "document.querySelector('#content h1')?.textContent==='Architecture' && !!document.querySelector('.fn-title')")
    memory["explorer"] = browser.footprint()
    cap = case["capability"]
    if cap is None:
        stage("capability_search", lambda: search(case["capability_search"]),
              "document.querySelector('#content h1')?.textContent==='Search results' && document.querySelector('.sub')?.textContent==='0 matches'")
        stage("capability_detail", lambda: browser.click('.rail a[href="#catalog"]'),
              "document.querySelector('#content')?.textContent.includes('No capabilities declared')")
    else:
        stage("capability_search", lambda: search(case["capability_search"]),
              "Array.from(document.querySelectorAll('.row strong')).some(n=>n.textContent===arguments[0])", cap)
        stage("capability_detail", lambda: result_click(cap),
              "document.querySelector('#content article h2')?.textContent===arguments[0] && "
              "document.querySelector('#content article')?.textContent.includes(arguments[1])", cap, case["owner"])
    fn = case["function"]
    stage("function_search", lambda: search(fn), RESULT, fn)
    stage("function_detail", lambda: result_click(fn), FUNCTION, fn)
    recovered = not stage("back_to_function_results", lambda: browser.command("Back"), RESULT, fn)
    if recovered:
        # Keep the failed stage in the evidence. Recover the starting state for independent tasks.
        search(fn)
    result_click(fn)
    browser.wait(FUNCTION, [fn])
    cite = [case[k] for k in ("path", "line", "line_text")]
    stage("open_citation", lambda: browser.click('#content a[href^="source.html"]', "Open full file"), SAME_LINE, *cite)
    memory["source"] = browser.footprint()
    stage("back_to_function", lambda: browser.command("Back"), FUNCTION, fn)
    stage("open_review_investigation", lambda: browser.click('#content a[href^="review.html#investigate-"]'),
          "location.pathname.endsWith('/review.html') && location.hash.startsWith('#investigate-') && "
          "document.getElementById(location.hash.slice(1))?.closest('article.change')?.querySelector('h3 code')?.textContent===arguments[0]", fn)
    memory["review"] = browser.footprint()
    if not stage("review_to_source", report_source, SAME_LINE, *cite):
        raise ValueError("Cannot continue source-search tasks after unreachable review citation")

    def source_search():
        browser.type_into("#needle", case["source_search"])
        browser.click("#find button")

    target = f'{case["path"]}:{case["hit_line"]}'
    stage("literal_source_search", source_search,
          "Array.from(document.querySelectorAll('#results li a')).some(a=>a.textContent===arguments[0])", target)
    stage("open_source_hit", lambda: browser.click("#results li a", target), SAME_LINE,
          case["path"], case["hit_line"], case["hit_text"])
    stage("back_to_citation", lambda: browser.command("Back"), SAME_LINE, *cite)


def bundle_metadata(path):
    files = {name: (path / name).stat().st_size for name in ("index.html", "source.html", "review.html")}
    project = json.loads((path / "data/system.json").read_bytes())
    return {"q_files": project["file_count"], "functions": len(project["functions"]), "capabilities": len(project["catalog"]),
            "revision": project["revision"], "bytes": files, "total_bytes": sum(p.stat().st_size for p in path.rglob("*") if p.is_file()),
            "sha256": {name: sha256((path / name).read_bytes()).hexdigest() for name in files}}


def measure(root, repeats, atlas_rev):
    interfaces = [n for _, n in socket.if_nameindex()]
    if interfaces != ["lo"]:
        raise ValueError("Run in a Linux network namespace with only the loopback interface.")
    build = json.loads((root / "build.json").read_bytes())
    if build["atlas_revision"] != atlas_rev:
        raise ValueError("Requested Atlas revision differs from the recorded bundle build.")
    data = dict(protocol_sha256=sha256((HERE / "protocol.json").read_bytes()).hexdigest(),
                atlas_revision=atlas_rev, environment=dict(system=platform.platform(), python=platform.python_version(),
                firefox=subprocess.check_output(["firefox", "--version"], text=True).strip(), interfaces=interfaces,
                cpu=next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")),
                affinity_cpus=len(os.sched_getaffinity(0)), mem_total_kib=int(Path("/proc/meminfo").read_text().splitlines()[0].split()[1])),
                corpora={key: dict(bundle=bundle_metadata(root / key), runs=[]) for key in PROTOCOL["corpora"]})
    for rep in range(repeats):
        keys = list(PROTOCOL["corpora"])
        if rep % 2: keys.reverse()
        for key in keys:
            print(f"{key}, fresh browser {rep + 1}", flush=True)
            case = PROTOCOL["corpora"][key]
            corpus = data["corpora"][key]
            if corpus["bundle"]["revision"] != case["head"]:
                raise ValueError("Bundle does not match the registered Git revision")
            start = perf_counter()
            with launch() as browser:
                startup = round((perf_counter() - start) * 1000, 1)
                sample = {"stages": {}, "memory": {}}
                try:
                    trial(browser, root / key, case, sample)
                except ValueError as exc:
                    for name in PROTOCOL["median_budgets_ms"]:
                        sample["stages"].setdefault(name, {"correct": False, "reason": "Missing prerequisite: " + str(exc)})
            corpus["runs"].append(dict(repetition=rep + 1, browser_session_start_ms=startup, **sample))
    for corpus in data["corpora"].values():
        corpus["results"] = {}
        for stage, budget in PROTOCOL["median_budgets_ms"].items():
            raw = [r["stages"][stage] for r in corpus["runs"]]
            times = [r["ms"] for r in raw if r["correct"]]
            middle = round(median(times), 1) if len(times) == len(raw) else None
            corpus["results"][stage] = dict(correct=len(times), total=len(raw), median_ms=middle,
                                            within_budget=middle is not None and middle <= budget)
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bundles", type=Path, required=True, help="Directory with torq/ and synthetic/ bundles")
    cli.add_argument("--atlas-revision", required=True, help="Full Git revision of the Atlas build used for both bundles")
    cli.add_argument("--repeats", type=int, default=PROTOCOL["repetitions"])
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    if len(args.atlas_revision) not in (40, 64) or any(c not in "0123456789abcdef" for c in args.atlas_revision):
        cli.error("Supply the full Git object ID of the Atlas build.")
    if args.repeats < 1 or args.out.exists():
        cli.error("Use at least one repetition and a new output file")
    result = measure(args.bundles.resolve(), args.repeats, args.atlas_revision)
    with args.out.open("x") as output:
        output.write(json.dumps(result, sort_keys=True, indent=2) + "\n")
    passed = all(r["within_budget"] for corpus in result["corpora"].values() for r in corpus["results"].values())
    raise SystemExit(0 if passed else 1)
