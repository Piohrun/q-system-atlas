"""Measure disjoint elapsed buckets inside an ordinary Atlas bundle invocation in a fresh interpreter."""
import argparse
from collections import defaultdict
from functools import wraps
import importlib
import json
from pathlib import Path
import sys
from time import perf_counter_ns

STAGES = {
    "review orchestration": ("cli.review_context",),
    "index Git snapshots": ("workspace.snapshots",),
    "compare revisions": ("review.compare",),
    "exact expression edits": ("text_edits.add_executable_edits",),
    "resQ case locations": ("test_source.attach",),
    "system model": ("explore.build_explorer",),
    "source model": ("source_browser.source_model",),
    "change navigator model": ("change_inventory.inventory",),
    "lineage model": ("lineage.collect_lineage",),
    "duplicate model": ("duplicates.find_duplicates",),
    "investigation models": ("investigation.build_investigations",),
    "HTML source": ("source_browser.render_source",),
    "HTML lineage": ("lineage.render_lineage_document",),
    "HTML duplicate": ("duplicates.render_duplicates",),
    "HTML review": ("render.render_html",),
    "HTML explorer": ("explorer_view.render_explorer",),
    "JSON encode": ("stdlib.dumps",),
    "publish files": ("system_demo.publish_directory",),
    "bundle orchestration": ("system_demo.build_bundle",),
}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("atlas",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("cli",nargs=argparse.REMAINDER)
    args=parser.parse_args()
    sys.path.insert(0,str(args.atlas.resolve()))
    from atlas import cli, system_demo
    replacements={}
    stack=[]
    measured=defaultdict(lambda:[0,0,0])
    def decorate(fn,label):
        @wraps(fn)
        def timed(*args,**kwargs):
            start=perf_counter_ns()
            frame=[0]
            stack.append(frame)
            try:
                return fn(*args,**kwargs)
            finally:
                elapsed=perf_counter_ns()-start
                stack.pop()
                if stack:
                    stack[-1][0]+=elapsed
                stats=measured[label]
                stats[0]+=elapsed-frame[0]
                stats[1]+=elapsed
                stats[2]+=1
        return timed
    for label,targets in STAGES.items():
        for key in targets:
            module,attribute=key.split(".")
            try:
                mod=json if module=="stdlib" else importlib.import_module("atlas."+module)
                fn=getattr(mod,attribute)
            except (ModuleNotFoundError,AttributeError):
                continue
            replacements[fn]=decorate(fn,label)
    # Include previously imported aliases. Late imports bind to the same wrapped object.
    for module in [json,*(m for n,m in sys.modules.copy().items() if n.startswith("atlas.") and m)]:
        for name,value in list(vars(module).items()):
            if callable(value) and (wrapped:=replacements.get(value)) is not None:
                setattr(module,name,wrapped)
    start=perf_counter_ns()
    result=cli.main(args.cli)
    total=perf_counter_ns()-start
    if result:
        raise SystemExit(result)
    unmatched=total-sum(v[0] for v in measured.values())
    json.dumps=next(fn for fn,v in replacements.items() if v is json.dumps)
    args.output.write_text(json.dumps(dict(total_ns=total,unclassified_ns=unmatched,
        buckets={k:dict(exclusive_ns=v[0],inclusive_ns=v[1],calls=v[2]) for k,v in sorted(measured.items())}),sort_keys=True))


if __name__=="__main__":
    main()
