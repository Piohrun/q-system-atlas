"""Generate two versions of one source file with 768 queries and a long accumulation function."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from atlas.demo import fixture_git


def module(changed):
    lines = ["/ Generated sample price aggregations. Prices and quantities come from the caller."]
    for i in range(768):
        predicate = ">=" if changed and i == 767 else ">"
        lines.extend([
            f"/ Price bucket {i:04} produces the gross amount for the admitted rows.",
            f".policy.bucket{i:04}:{{[rows;cutoff]",
            f" recent:select qty,price from rows where price{predicate}cutoff;",
            " amounts:update gross:qty*price from recent;",
            " sum amounts\x60gross};",
            "",
        ])
    lines.extend(["/ The generated adjustments share one running total.", ".policy.total:{[n]", " total:0j;"])
    for i in range(192):
        increment = 2 if changed and i == 165 else 1
        lines.append(f" do[n;total+:{increment}]; / adjustment {i:03}")
    lines.append(" total}")
    return "\n".join(lines) + "\n"


def create(repo):
    git = fixture_git(repo)
    revisions = []
    for changed in (False, True):
        (repo / "policy.q").write_text(module(changed), encoding="utf-8")
        git("add","policy.q")
        git("commit","-qm","Include the cutoff in bucket 767 and revise adjustment 165" if changed else "Generated policies")
        revisions.append(git("rev-parse","HEAD"))
    return revisions


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo", type=Path, required=True)
    for ref in create(cli.parse_args().repo):
        print(ref)
