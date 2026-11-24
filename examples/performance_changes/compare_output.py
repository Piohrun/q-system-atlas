"""Check every cached input/output file and every Python Unicode code point across an isolated candidate."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys


def marker(folder):
    return json.loads((folder/"data/review.json").read_bytes())["analyzer"]["rules_sha256"]


def compare(before, after):
    files=sorted(p.relative_to(before).as_posix() for p in before.rglob("*") if p.is_file())
    assert files==sorted(p.relative_to(after).as_posix() for p in after.rglob("*") if p.is_file())
    old=marker(before)
    new=marker(after)
    assert old!=new
    results=[]
    for name in files:
        a,b=(p.joinpath(name).read_bytes() for p in (before,after))
        normalized=a.replace(old.encode(),new.encode())
        if normalized!=b:
            raise AssertionError(f"Output differs beyond the rules SHA in {name}")
        results.append(dict(path=name,bytes=len(a),old_sha256=sha256(a).hexdigest(),new_sha256=sha256(b).hexdigest(),
                            replaced_occurrences=a.count(old.encode())))
    return dict(old_rules=old,new_rules=new,files=results)


def all_codepoints(app):
    sys.path.insert(0,str(app))
    from atlas.render import safe_text
    digest=sha256()
    number=0
    for start in range(0,sys.maxunicode+1,256):
        full="".join(chr(c) for c in range(start,start+256))
        values=[full,"unchanged\n\t"+full+" · tail",*full]
        for original in values:
            actual=safe_text(original)
            expected="".join(c if c.isprintable() or c in "\t\n" else ascii(c)[1:-1] for c in original)
            if actual!=expected:
                raise AssertionError((start,repr(original),repr(actual),repr(expected)))
            number+=1
            digest.update(actual.encode())
            digest.update(b"\0")
    return dict(inputs=number,code_points=sys.maxunicode+1,outputs_sha256=digest.hexdigest())


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--series",required=True,type=Path)
    args=cli.parse_args()
    root=args.series.resolve()
    result={w:compare(root/("first-before-"+w)/"bundle",root/("first-after-"+w)/"bundle") for w in ("torq","large")}
    outputs=json.loads((root/"pairs.json").read_bytes())["outputs"]
    for workload in ("torq","large"):
        before = outputs["before-"+workload+"-review"]
        after = outputs["after-"+workload+"-review"]
        assert before["review.html"] == after["review.html"]
        for arm, files in (("before",before),("after",after)):
            assert files["review.json"] == outputs[f"{arm}-{workload}-bundle"]["data/review.json"]
        result[workload]["standalone_html_sha256"]=before["review.html"]["sha256"]
        result[workload]["standalone_json_matches_checked_bundle_review"]=True
    result["unicode"]=all_codepoints(root/"after")
    print(json.dumps(result,indent=2,sort_keys=True))
