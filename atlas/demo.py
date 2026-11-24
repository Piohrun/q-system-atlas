"""Create a small, deterministic two-revision repository for the review example."""
import os
from pathlib import Path
import shutil
import subprocess

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def fixture_git(repo: Path):
    """Initialize a reproducible synthetic Git repository and return its local Git runner."""
    repo.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for role in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{role}_NAME"] = "Atlas fixture"
        env[f"GIT_{role}_EMAIL"] = "fixture@example.invalid"
        env[f"GIT_{role}_DATE"] = "2000-01-01T00:00:00Z"
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")

    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "-C", repo, "-c", "core.hooksPath=" + os.devnull, *args], text=True, env=env
        ).strip()

    git("init", "-q", "--template=", "--object-format=sha1", "--initial-branch=demo")
    return git


def create_demo(repo: Path, *, system: bool = False) -> tuple[str, str]:
    fixture = EXAMPLES / "pricing"
    git = fixture_git(repo)
    shutil.copytree(fixture / "common", repo, dirs_exist_ok=True)
    if system:
        shutil.copytree(EXAMPLES / "system/sources", repo, dirs_exist_ok=True)
    commits = []
    for side in ("base", "head"):
        shutil.copyfile(fixture / side / "pricing.q", repo / "src/pricing.q")
        git("add", ".")
        git("commit", "-qm", side)
        commits.append(git("rev-parse", "HEAD"))
    return commits[0], commits[1]
