"""Deterministic simulation testing (phase 8): seeded scenarios through the whole loop, kernel included.

Each seed builds a small repository (line endings, extra modules and authors chosen by the seed), pushes one change,
runs `sarms run` with the deterministic template drafter and the project's tests, and checks the outcome against
what the scenario must produce:

  clean      a push that breaks no rule: no draft, no commit, no fixes branch (a clean control)
  unused     an unused forbidden import: the fix is applied as one bot commit on sarms/fixes, its parent is the
             developer's push, the decision record names it, and one `git revert` restores the developer's tree
  used       a forbidden import whose names are used: the template cannot fix it, so it is escalated, nothing lands
  two        two unused forbidden imports in one push: both fixes land, one commit each, each revertible on its own
  split      a deletion that splits an import cycle: accepted (G2 must not mistake the split for a new cycle)

The developer's checkout must be untouched in every scenario.
"""
import random
import subprocess
import sys
from pathlib import Path

import pytest
from test_safer_fixes import TESTS, make_repo
from test_scenario_faulty_push import CONFIG, g, push

SCENARIOS = ["clean", "unused", "used", "two", "split", "unused"]
SEEDS = list(range(12))

TWO_CFG = CONFIG + """
[importlinter:contract:svc-ui]
name = Service must not import the UI
type = forbidden
source_modules = app.service
forbidden_modules = app.ui
allow_indirect_imports = True
"""

SPLIT_CFG = CONFIG + """
[importlinter:contract:b-c]
name = B must not import C
type = forbidden
source_modules = app.b
forbidden_modules = app.c
allow_indirect_imports = True
"""


def scenario(seed):
    rng = random.Random(seed)
    kind = SCENARIOS[seed % len(SCENARIOS)]
    eol = rng.choice(["lf", None])
    extra = {f"app/extra_{rng.randint(0, 999)}.py": f"VALUE = {rng.randint(0, 99)}\n" for _ in range(rng.randint(0, 2))}
    author = rng.choice(["Dev A", "Dev B", "Dev C"])
    return kind, eol, extra, author


def build(tmp_path, seed):
    kind, eol, extra, author = scenario(seed)
    repo = make_repo(tmp_path, eol)
    setup = dict(extra)
    if kind == "two":
        setup[".importlinter"] = TWO_CFG
    if kind == "split":
        setup.update({".importlinter": SPLIT_CFG, "app/a.py": "from app import b  # noqa\n", "app/b.py": "from app import a  # noqa\n",
                      "app/c.py": "from app import d  # noqa\n", "app/d.py": "from app import c  # noqa\nfrom app import a  # noqa\n"})
    if setup:
        push(repo, "setup", setup, author=author)
    change = {
        "clean": {"app/ui.py": "import os\n\n\ndef show():\n    return os.getcwd() + '!'\n"},
        "unused": {"app/ui.py": "import os\nfrom app.db import connect  # noqa\n\n\ndef show():\n    return os.getcwd()\n"},
        "used": {"app/ui.py": "import os\nfrom app.db import connect\n\n\ndef show():\n    return os.getcwd() + connect()\n"},
        "two": {"app/ui.py": "import os\nfrom app.db import connect  # noqa\n\n\ndef show():\n    return os.getcwd()\n",
                "app/service.py": "from app.db import connect\nimport app.ui  # noqa\n\n\ndef run():\n    return connect()\n"},
        "split": {"app/b.py": "from app import a  # noqa\nimport app.c  # noqa\n"},
    }[kind]
    head = push(repo, f"push ({kind})", change, author=author)
    return kind, repo, head


@pytest.mark.parametrize("seed", SEEDS)
def test_simulated_push(tmp_path, seed, monkeypatch):
    from sarms.product import run

    kind, repo, head = build(tmp_path, seed)
    monkeypatch.chdir(tmp_path)                           # the loop writes relative paths under the working directory
    report = run(repo, out=tmp_path / "rms", tests=TESTS, template=True, log=lambda s: None)
    outcomes = [o["outcome"] for o in report["outcomes"]]
    branch = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "-q", "sarms/fixes"], capture_output=True, text=True).stdout.strip()

    # the developer's checkout is never touched
    assert g(repo, "rev-parse", "HEAD").strip() == head
    assert g(repo, "status", "--short").strip() == ""

    if kind in ("clean", "used"):
        assert not branch, (kind, report["outcomes"])
        assert outcomes == ([] if kind == "clean" else ["left_standing"]), report["outcomes"]
        return

    expected = 2 if kind == "two" else 1
    assert outcomes == ["applied"] * expected, report["outcomes"]
    fixes = [o["commit"] for o in report["outcomes"]]
    # all fixes are on the branch, one commit each, the first one's parent is the developer's push
    chain = g(repo, "rev-list", "--reverse", f"{head}..sarms/fixes").split()
    assert chain == fixes, (chain, fixes)
    assert g(repo, "rev-parse", f"{fixes[0]}^").strip() == head
    for f in fixes:
        assert g(repo, "log", "-1", "--format=%an", f).strip() == "sensolens-sarms"
        assert "Decision record" in g(repo, "log", "-1", "--format=%b", f)
    # each fix reverts on its own in one step, and reverting all of them restores the developer's tree exactly
    wt = tmp_path / "revert-check"
    g(repo, "worktree", "add", "-q", "--detach", str(wt), "sarms/fixes")
    for f in reversed(fixes):
        g(wt, "revert", "--no-edit", f)
    assert g(wt, "diff", head, "--", ".").strip() == ""
