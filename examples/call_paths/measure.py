"""Compare the existing ordinary explorer before and after adding directed source paths."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import socket
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


def benchmark(args):
    if [n for _,n in socket.if_nameindex()]!=["lo"]:
        raise ValueError("Use a private network namespace with only loopback")
    runs=[]
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        for repetition,order in enumerate((("before","after"),("after","before"),("before","after")),1):
            for name in order:
                build=getattr(args,name)
                cache=root/f"{name}.sqlite"
                html=root/f"{name}.html"
                model=root/f"{name}.json"
                phase="cold" if not cache.exists() else "warm"
                # A separate fresh process warms both builds before collecting the three warm measurements.
                for state in (("cold","warm") if phase=="cold" else ("warm",)):
                    mem=root/"rss"
                    cmd=["/usr/bin/time","-o",str(mem),"-f","%M",sys.executable,str(build/"qatlas"),"explore",
                         "--repo",str(args.repo),"--ref",args.ref,"--cache",str(cache),"--html",str(html),"--json",str(model)]
                    now=time.monotonic()
                    subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL,
                                   env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1",QATLAS_PARSER_DIR=str(args.parser)))
                    elapsed=time.monotonic()-now
                    data=json.loads(model.read_bytes())
                    index=data.get("call_path_index",{})
                    runs.append(dict(build=name,phase=state,repetition=repetition,elapsed_seconds=round(elapsed,4),
                                     peak_rss_kib=int(mem.read_text()),html_bytes=html.stat().st_size,
                                     html_sha256=sha256(html.read_bytes()).hexdigest(),revision=data["revision"],analyzer=data["analyzer"],
                                     functions=len(data["functions"]),scope_rows=sum(sum(map(len,s["rows"].values())) for s in index.get("scopes",[])),
                                     call_index_limited=index.get("limited")))
    stats={}
    for name in ("before","after"):
        records=[r for r in runs if r["build"]==name]
        if len({r["html_sha256"] for r in records})!=1:
            raise ValueError("Repeated report bytes differ")
        stats[name]=dict(html_bytes=records[0]["html_bytes"],cold_seconds=records[0]["elapsed_seconds"],
                         warm_median_seconds=median(r["elapsed_seconds"] for r in records if r["phase"]=="warm"),
                         peak_rss_kib=max(r["peak_rss_kib"] for r in records))
    return dict(samples=runs,summary=stats,platform=platform.platform(),python=platform.python_version())


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("before","after","repo","parser"):p.add_argument("--"+key,type=Path,required=True)
    p.add_argument("--ref",required=True)
    args=p.parse_args();print(json.dumps(benchmark(args),sort_keys=True,indent=2))
