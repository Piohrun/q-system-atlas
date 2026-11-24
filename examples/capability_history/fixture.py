"""Construct a reproducible q capability history with transient code, scope and guide edits."""
import json
from pathlib import Path
from atlas.demo import fixture_git


LABEL = "Rates / close~out"
APP = ".desk.close:{[] update px:2*px from trade};\n"
EXTRA = ".desk.reconcile:{[px;qty] px*qty};\n"


def create(repo):
    git = fixture_git(repo)
    guide = dict(schema_version=1, processes={"RDB":["*.q"]},
                 capabilities={LABEL:[".desk.close"]},
                 catalog={LABEL:dict(description="Reprice and reconcile closing positions.",owner="Rates desk",
                                         tests=["close row count"]),
                          "Other":dict(description="Independent report")})
    app = repo/"close.q"
    app.write_text(APP,encoding="utf-8")
    (repo/"checks.q").write_text(EXTRA,encoding="utf-8")
    commits = {}
    def commit(key, subject):
        (repo/".qatlas.json").write_text(json.dumps(guide,sort_keys=True,indent=2)+"\n",encoding="utf-8")
        git("add",".")
        git("commit","-qm",subject)
        commits[key] = git("rev-parse","HEAD")
    commit("base","Identify the closing capability and its row-count check")
    guide["catalog"]["Other"]["description"] += " for audit"
    commit("unrelated_guide","Clarify another team's guide")
    app.write_text(APP.replace("from trade","from `trade"),encoding="utf-8")
    commit("writer","Store the closing prices by name")
    (repo/"other.q").write_text(".other.size:{count x};\n",encoding="utf-8")
    commit("unrelated_q","Count unrelated messages")
    app.write_text(APP,encoding="utf-8")
    commit("revert","Restore the table-valued update")
    guide["catalog"][LABEL].update(owner="Rates operations",tests=["close row count","close named state"])
    commit("guide","Transfer ownership and declare a state check")
    guide["capabilities"][LABEL] = [".desk.*"]
    commit("broaden","Include the existing reconciliation function")
    (repo/"checks.q").write_text(EXTRA + ".desk.reconcile:{[px;qty] 0};\n",encoding="utf-8")
    commit("repeat","Install a second reconciliation definition in the file")
    (repo/"checks.q").write_text(EXTRA,encoding="utf-8")
    commit("recover","Restore the single reconciliation definition")
    del guide["capabilities"][LABEL]
    commit("catalog_only","Keep only the authored capability record")
    del guide["catalog"][LABEL]
    commit("removed","Remove the retired catalog entry")
    return commits
