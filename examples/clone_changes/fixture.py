"""Create the two immutable synthetic copy-divergence revisions used in this exercise."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atlas.demo import fixture_git

FEE = "{[amount] (amount*25)+1}"
BLOCK = "px:(x+10)*2; lots:px*2; fee:lots-1"
BASE = {
    "front.q": ".front.fee:"
    + FEE
    + ";\n.front.calc:{[x] initial:x+7; "
    + BLOCK
    + "; total:fee*3; total+initial};\n",
    "back.q": ".back.fee:"
    + FEE
    + ";\n.back.calc:{[x] basis:x-4; "
    + BLOCK
    + "; signed:neg fee; signed-basis};\n",
    "ops.q": ".ops.fee:" + FEE + ";\n",
    "archive.q": ".archive.fee:" + FEE + ";\n",
    "rebate.q": ".rebate.fee:" + FEE.replace("25", "40") + ";\n",
    "swap.q": ".same.fee:" + FEE + ";\n.same.fee:0;\n",
    "second.q": ".same.fee:" + FEE + ";\n",
    "scoped.q": ".nested:{[x] px:x+10;helper:{[y]y+1};lots:px*2;fee:lots-1};\n",
}
CONFIG = dict(
    schema_version=1,
    processes={"front-office": ["front.q", "swap.q"], "back-office": ["back.q", "second.q"]},
    capabilities={"fee calculation": ["*.fee"]},
    catalog={"fee calculation": {"tests": ["fees-native"]}},
)


def create(repo):
    git = fixture_git(repo)
    for name, data in BASE.items():
        (repo / name).write_text(data, encoding="utf-8")
    (repo / ".qatlas.json").write_text(json.dumps(CONFIG, sort_keys=True) + "\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "Synthetic fee sources and differing calculation wrappers")
    base = git("rev-parse", "HEAD")
    changed = BASE["front.q"].replace("amount*25", "amount*26").replace("lots:px*2", "lots:px*3")
    (repo / "front.q").write_text(changed, encoding="utf-8")
    (repo / "back.q").write_text("/ unrelated source line\n" + BASE["back.q"], encoding="utf-8")
    (repo / "ops.q").write_text(BASE["ops.q"].replace("amount*25", "amount*30"), encoding="utf-8")
    (repo / "rebate.q").write_text(BASE["rebate.q"].replace("amount*40", "amount*26"), encoding="utf-8")
    (repo / "archive.q").unlink()
    git("add", "-A")
    git("commit", "-qm", "Change front-office fees and lots; retire archive and independently edit two rates")
    return base, git("rev-parse", "HEAD")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("repo", type=Path)
    print(*create(cli.parse_args().repo))
