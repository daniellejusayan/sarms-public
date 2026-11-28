"""Reproducing tests for the reported gate and patch defects (safer-fixes plan, phases 1-5 and 7).

Each test states the required behaviour:

  patch faithfulness   the saved patch alone recreates the drafted candidate in a clean worktree (new files and their
                       contents included, bytes and line endings preserved), for LF-only and CRLF repositories
  G0 preservation      a behaviour-preserving move of the author's code passes; a patch that drops it fails
  G2 new cycles        a deletion that splits a cycle is not a new cycle; an added edge on a cycle is, including an
                       edge inside an existing cycle and an edge that merges two cycles
  test execution       draft stage and gate run test commands the same way: quoted paths with spaces, environment
                       setup and command chaining
  G4 status            a mutation line that could not run is recorded as not evaluated, never as passed
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from test_scenario_faulty_push import CONFIG, g, push

TESTS = "python -m pytest -q -p no:cacheprovider"


def make_repo(root: Path, eol=None):
    """The tiny app with its two contracts. eol='lf' forces LF in the working tree (like sqlfluff's
    .gitattributes); eol=None leaves Git's platform default (CRLF on Windows with core.autocrlf)."""
    r = root / "subject"
    (r / "app").mkdir(parents=True)
    (r / "tests").mkdir()
    files = {
        ".importlinter": CONFIG,
        "app/__init__.py": "",
        "app/db.py": "def connect():\n    return 'db'\n",
        "app/service.py": "from app.db import connect\n\n\ndef run():\n    return connect()\n",
        "app/ui.py": "import os\n\n\ndef show():\n    return os.getcwd()\n",
        "tests/test_app.py": "from app.service import run\n\n\ndef test_run():\n    assert run() == 'db'\n",
    }
    if eol == "lf":
        files[".gitattributes"] = "* text=auto eol=lf\n"
    for rel, text in files.items():
        (r / rel).write_bytes(text.encode())
    g(r, "init", "-q", "-b", "main")
    g(r, "add", "-A")
    g(r, "commit", "-qm", "baseline")
    if eol == "lf":
        g(r, "rm", "-q", "--cached", "-r", ".")
        g(r, "reset", "-q", "--hard")
    return r


def replies(tmp, *texts):
    d = tmp / "replies"
    d.mkdir(exist_ok=True)
    for i, t in enumerate(texts, 1):
        (d / f"{i}.txt").write_text(textwrap.dedent(t))
    return f"fake:{d}"


def file_map(tree: Path):
    """Every tracked or untracked (not ignored) file with its bytes."""
    out = subprocess.run(["git", "-C", str(tree), "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True, check=True).stdout
    return {p: (tree / p).read_bytes() for p in out.decode().split("\0") if p and (tree / p).is_file()}


def rules(repo, tmp):
    from sarms.rules.compile import compile_repo
    rd = tmp / "rms" / "rules"
    compile_repo(repo, out_dir=rd, repo_label="app")
    return rd


def gate_lines(record):
    return [(x["line"], x["pass"], x.get("status"), x["evidence"]) for x in record["gate"]]


NEW_FILE_REPLY = """\
    FILE: app/ui_support.py
    <<<<<<< FIND
    =======
    def tag():
        return 'db'
    >>>>>>> REPLACE
    FILE: app/ui.py
    <<<<<<< FIND
    from app.db import connect
    =======
    from app.ui_support import tag as connect
    >>>>>>> REPLACE
    REASON: the UI only needs a constant; give it its own module
    """


# ---------------------------------------------------------------- patch faithfulness (phase 2)

@pytest.mark.parametrize("eol", ["lf", None])
def test_saved_patch_recreates_the_candidate_including_new_files(tmp_path, eol):
    from sarms.mining.common import worktree_path
    from sarms.synthesize.draft import draft_one

    repo = make_repo(tmp_path, eol)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui reads db", {"app/ui.py": "import os\nfrom app.db import connect\n\n\ndef show():\n    return os.getcwd() + connect()\n"})
    result, d = draft_one(repo, rules_dir=rd, rms_dir=tmp_path / "rms", base_url=replies(tmp_path, NEW_FILE_REPLY), log=lambda s: None)
    assert result["verdict"] == "draft_passes", result["attempts"]
    drafted = file_map(worktree_path(repo, "draft").resolve())
    assert "app/ui_support.py" in drafted

    fresh = tmp_path / "fresh"
    g(repo, "worktree", "add", "-q", "--detach", str(fresh), sha)
    r = subprocess.run(["git", "-C", str(fresh), "apply", "--whitespace=nowarn", str((d / "patch.diff").resolve())], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert file_map(fresh) == drafted


@pytest.mark.parametrize("eol", ["lf", None])
def test_gate_applies_the_saved_patch_in_lf_and_crlf_repositories(tmp_path, eol):
    from sarms.synthesize.draft import draft_one
    from sarms.verify.gate import run_gate

    repo = make_repo(tmp_path, eol)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui reads db, unused", {"app/ui.py": "import os\nfrom app.db import connect  # noqa\n\n\ndef show():\n    return os.getcwd()\n"})
    result, d = draft_one(repo, rules_dir=rd, rms_dir=tmp_path / "rms", template=True, log=lambda s: None)
    assert result["verdict"] == "draft_passes", result["attempts"]
    record, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS, log=lambda s: None)
    assert record["verdict"] == "accept", gate_lines(record)


@pytest.mark.parametrize("eol", ["lf", None])
def test_patch_round_trip_for_added_modified_deleted_renamed_and_binary_files(tmp_path, eol):
    from sarms.verify.candidate import apply_patch, make_patch, tree_id

    repo = make_repo(tmp_path, eol)
    (repo / "app" / "blob.bin").write_bytes(bytes(range(256)))
    (repo / "app" / "old_name.py").write_bytes(b"X = 1\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-qm", "more files")
    sha = g(repo, "rev-parse", "HEAD").strip()
    cand = tmp_path / "cand"
    g(repo, "worktree", "add", "-q", "--detach", str(cand), sha)
    (cand / "app" / "service.py").write_bytes((cand / "app" / "service.py").read_bytes().replace(b"run()", b"run2()"))   # modified
    (cand / "app" / "new_mod.py").write_bytes(b"Y = 2\n")                                                              # added
    (cand / "app" / "db.py").unlink()                                                                                 # deleted
    (cand / "app" / "old_name.py").rename(cand / "app" / "new_name.py")                                               # moved
    (cand / "app" / "blob.bin").write_bytes(bytes(reversed(range(256))))                                             # binary
    patch = make_patch(cand)
    fresh = tmp_path / "fresh"
    g(repo, "worktree", "add", "-q", "--detach", str(fresh), sha)
    ok, msg = apply_patch(fresh, patch)
    assert ok, msg
    assert tree_id(fresh) == tree_id(cand)
    # existing, moved and binary files come back byte for byte
    for rel in ("app/service.py", "app/new_name.py", "app/blob.bin"):
        assert (fresh / rel).read_bytes() == (cand / rel).read_bytes(), rel
    assert not (fresh / "app" / "db.py").exists() and not (fresh / "app" / "old_name.py").exists()


# ---------------------------------------------------------------- G0 preservation (phase 3)

AUTHOR_HELPER = {
    "app/db.py": "def connect():\n    return 'db'\n\n\ndef fmt(x):\n    return '<' + x + '>'\n",
    "app/ui.py": "import os\nfrom app.db import fmt\n\n\ndef show():\n    return fmt(os.getcwd())\n",
    "tests/test_ui.py": "from app.ui import show\n\n\ndef test_show():\n    assert show().startswith('<')\n",
}

MOVE_REPLY = """\
    FILE: app/db.py
    <<<<<<< FIND
    def connect():
        return 'db'


    def fmt(x):
        return '<' + x + '>'
    =======
    def connect():
        return 'db'
    >>>>>>> REPLACE
    FILE: app/service.py
    <<<<<<< FIND
    def run():
        return connect()
    =======
    def run():
        return connect()


    def fmt(x):
        return '<' + x + '>'
    >>>>>>> REPLACE
    FILE: app/ui.py
    <<<<<<< FIND
    from app.db import fmt
    =======
    from app.service import fmt
    >>>>>>> REPLACE
    REASON: fmt belongs above the database layer; move it to the service module
    """

DROP_REPLY = """\
    FILE: app/db.py
    <<<<<<< FIND
    def fmt(x):
        return '<' + x + '>'
    =======
    >>>>>>> REPLACE
    FILE: app/ui.py
    <<<<<<< FIND
    from app.db import fmt
    =======
    def fmt(x):
        return '<'
    >>>>>>> REPLACE
    REASON: inline a simpler fmt
    """


def test_g0_accepts_a_behaviour_preserving_move_of_the_authors_code(tmp_path):
    from sarms.synthesize.draft import draft_one
    from sarms.verify.gate import run_gate

    repo = make_repo(tmp_path)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui formats with a db helper", AUTHOR_HELPER)
    result, d = draft_one(repo, rules_dir=rd, rms_dir=tmp_path / "rms", base_url=replies(tmp_path, MOVE_REPLY), tests=TESTS, log=lambda s: None)
    assert result["verdict"] == "draft_passes", result["attempts"]
    record, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS, log=lambda s: None)
    assert record["gate"][0]["pass"] is True, gate_lines(record)
    assert record["verdict"] == "accept", gate_lines(record)


def test_g0_refuses_a_patch_that_drops_the_authors_code(tmp_path):
    from sarms.verify.gate import run_gate
    import json

    repo = make_repo(tmp_path)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui formats with a db helper", AUTHOR_HELPER)
    # a hand-made draft that deletes the author's fmt and replaces it with something else (tests are not run here,
    # so G0's own preservation check must catch it)
    d = tmp_path / "rms" / "drafts" / "drop"
    d.mkdir(parents=True)
    (d / "result.json").write_text(json.dumps({"sha": sha, "class": "llm_draft", "prompt_hash": "x", "violation": {
        "rule_id": "R-app-UI-must-not-import-the-database-layer-1", "contract": "ui-db", "edge_from": "app.ui", "edge_to": "app.db"}}))
    wt = tmp_path / "drop-wt"
    g(repo, "worktree", "add", "-q", "--detach", str(wt), sha)
    (wt / "app" / "db.py").write_bytes(b"def connect():\n    return 'db'\n")
    (wt / "app" / "ui.py").write_bytes(b"import os\n\n\ndef fmt(x):\n    return '<'\n\n\ndef show():\n    return fmt(os.getcwd())\n")
    (d / "patch.diff").write_bytes(subprocess.run(["git", "-C", str(wt), "diff", "--binary"], capture_output=True, check=True).stdout)
    record, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=None, log=lambda s: None)
    assert record["stopped_at"] == "G0", gate_lines(record)


# ---------------------------------------------------------------- G2 new cycles (phase 4)

def test_g2_cycle_semantics():
    from sarms.verify.gate import new_cycles

    big = [("a", "b"), ("b", "a"), ("c", "d"), ("d", "c"), ("b", "c"), ("d", "a")]          # one SCC {a,b,c,d}
    split = [e for e in big if e != ("b", "c")]                                            # deletion splits it in two
    assert new_cycles(big, split) == []
    assert new_cycles([("a", "b")], [("a", "b"), ("b", "a")])                                # added edge closes a cycle
    tri = [("a", "b"), ("b", "c"), ("c", "a")]
    assert new_cycles(tri, tri + [("c", "b")])                                             # new cycle inside an existing SCC
    two = [("a", "b"), ("b", "a"), ("c", "d"), ("d", "c")]
    assert new_cycles(two, two + [("b", "c"), ("d", "a")])                                  # merge of two cycles
    assert new_cycles(two, two + [("b", "c")]) == []                                       # a bridge without a way back
    reroute_before = [("a", "b"), ("b", "c"), ("c", "a")]
    reroute_after = [("a", "b"), ("b", "c"), ("c", "b")]                                    # c->a replaced by c->b: still a cycle, but new
    assert new_cycles(reroute_before, reroute_after)


def test_gate_g2_passes_a_deletion_that_splits_a_cycle(tmp_path):
    from sarms.synthesize.draft import draft_one
    from sarms.verify.gate import run_gate

    repo = make_repo(tmp_path)
    cfg = CONFIG + textwrap.dedent("""\

        [importlinter:contract:b-c]
        name = B must not import C
        type = forbidden
        source_modules = app.b
        forbidden_modules = app.c
        allow_indirect_imports = True
        """)
    push(repo, "modules a-d in one cycle", {
        ".importlinter": cfg,
        "app/a.py": "from app import b  # noqa\n",
        "app/b.py": "from app import a  # noqa\n",
        "app/c.py": "from app import d  # noqa\n",
        "app/d.py": "from app import c  # noqa\nfrom app import a  # noqa\n",
    })
    rd = rules(repo, tmp_path)
    sha = push(repo, "b reaches c", {"app/b.py": "from app import a  # noqa\nimport app.c  # noqa\n"})
    result, d = draft_one(repo, rules_dir=rd, rms_dir=tmp_path / "rms", template=True, log=lambda s: None)
    assert result["verdict"] == "draft_passes", result["attempts"]
    record, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS, log=lambda s: None)
    assert record["gate"][2]["pass"] is True, gate_lines(record)


# ---------------------------------------------------------------- test execution (phase 5)

def _commands(tmp_path):
    spaced = tmp_path / "dir with space"
    spaced.mkdir()
    (spaced / "check.py").write_text("import os, sys\nsys.exit(0 if os.environ.get('SARMS_T', '1') == '1' else 3)\n")
    py, script = f'"{sys.executable}"', f'"{spaced / "check.py"}"'
    setenv = 'set "SARMS_T=1" && ' if os.name == "nt" else "SARMS_T=1 "
    return {
        "quoted paths with spaces": f"{py} {script}",
        "environment setup": f"{setenv}{py} {script}",
        "command chaining": f"{py} -c \"print(1)\" && {py} {script}",
        "failing command": f"{py} -c \"import sys; sys.exit(3)\"",
    }


def test_draft_stage_and_gate_run_test_commands_the_same_way(tmp_path):
    from sarms.verify.runner import run_command

    for name, cmd in _commands(tmp_path).items():
        res = run_command(cmd, cwd=tmp_path, timeout=120)
        expect = name != "failing command"
        assert res["pass"] is expect, (name, res)


def test_gate_g3_runs_shell_style_commands(tmp_path):
    from sarms.synthesize.draft import draft_one
    from sarms.verify.gate import run_gate

    repo = make_repo(tmp_path)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui reads db, unused", {"app/ui.py": "import os\nfrom app.db import connect  # noqa\n\n\ndef show():\n    return os.getcwd()\n"})
    result, d = draft_one(repo, rules_dir=rd, rms_dir=tmp_path / "rms", template=True, log=lambda s: None)
    setenv = 'set "SARMS_T=1" && ' if os.name == "nt" else "SARMS_T=1 "
    cmd = f'{setenv}"{sys.executable}" -m pytest -q -p no:cacheprovider'
    record, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=cmd, log=lambda s: None)
    assert record["gate"][3]["pass"] is True, gate_lines(record)


def test_gate_reuses_the_draft_run_only_for_the_identical_trial(tmp_path):
    from sarms.synthesize.draft import draft_one
    from sarms.verify.gate import run_gate

    repo = make_repo(tmp_path)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui reads db, unused", {"app/ui.py": "import os\nfrom app.db import connect  # noqa\n\n\ndef show():\n    return os.getcwd()\n"})
    result, d = draft_one(repo, rules_dir=rd, rms_dir=tmp_path / "rms", template=True, tests=TESTS, log=lambda s: None)
    assert result["verdict"] == "draft_passes"
    same, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS, log=lambda s: None)
    assert same["verdict"] == "accept" and same["gate"][3]["evidence"].get("reused_draft_run") is True, gate_lines(same)
    other, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS + " -x", log=lambda s: None)
    assert other["verdict"] == "accept" and not other["gate"][3]["evidence"].get("reused_draft_run"), gate_lines(other)
    off, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS, log=lambda s: None,
                      policy={"g3_reuse_draft_run": False})
    assert not off["gate"][3]["evidence"].get("reused_draft_run")


def test_kernel_lands_exactly_the_tree_the_gate_verified(tmp_path):
    from sarms.kernel.apply import apply_decision
    from sarms.synthesize.draft import draft_one
    from sarms.verify.candidate import tree_id
    from sarms.verify.gate import run_gate

    repo = make_repo(tmp_path)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui reads db, unused", {"app/ui.py": "import os\nfrom app.db import connect  # noqa\n\n\ndef show():\n    return os.getcwd()\n"})
    result, d = draft_one(repo, rules_dir=rd, rms_dir=tmp_path / "rms", template=True, log=lambda s: None)
    record, path = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS, log=lambda s: None)
    assert record["verdict"] == "accept", gate_lines(record)
    # someone edits the saved patch after the gate signed off: the kernel must refuse to land it (the edited patch
    # either no longer applies or no longer recreates the verified tree)
    good = (d / "patch.diff").read_bytes()
    (d / "patch.diff").write_bytes(good.replace(b"-from app.db import connect  # noqa", b"-from app.db import connect  # noqa\n+X = 1"))
    with pytest.raises(RuntimeError):
        apply_decision(repo, path, d, log=lambda s: None)
    (d / "patch.diff").write_bytes(good)
    fix = apply_decision(repo, path, d, log=lambda s: None)
    lands = tmp_path / "lands"
    g(repo, "worktree", "add", "-q", "--detach", str(lands), fix)
    assert tree_id(lands) == record["candidate_tree"]
    assert g(repo, "log", "-1", "--format=%an", fix).strip() == "sensolens-sarms"


def test_differ_cache_reuses_only_identical_inputs(tmp_path):
    from sarms.differ.cache import diff_cached
    from sarms.differ.diff import diff_commit

    repo = make_repo(tmp_path)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui reads db", {"app/ui.py": "import os\nfrom app.db import connect\n\n\ndef show():\n    return os.getcwd() + connect()\n"})
    cache = tmp_path / "cache"
    strip = lambda r: {k: v for k, v in r.items() if k not in ("cache", "paths", "seconds")}
    first = diff_cached(repo, sha, rd, tmp_path / "o1", cache)
    again = diff_cached(repo, sha, rd, tmp_path / "o2", cache)
    fresh = diff_commit(repo, sha, rd, tmp_path / "o3")
    assert first["cache"]["hit"] is False and again["cache"]["hit"] is True
    assert strip(again) == strip(first) == strip(fresh)
    assert Path(again["paths"]["sarif"]).exists()                        # files written exactly as a fresh run would
    # any change to the rules invalidates
    f = next(p for p in rd.glob("*") if p.is_file())
    f.write_bytes(f.read_bytes() + b"\n")
    assert diff_cached(repo, sha, rd, None, cache, write_files=False)["cache"]["hit"] is False
    # a different tree (an edited copy of the commit) is a different key
    wt = tmp_path / "edited"
    g(repo, "worktree", "add", "-q", "--detach", str(wt), sha)
    (wt / "app" / "ui.py").write_bytes(b"import os\n\n\ndef show():\n    return os.getcwd()\n")
    edited = diff_cached(repo, sha, rd, None, cache, tree=wt, write_files=False)
    assert edited["cache"]["hit"] is False
    assert strip(edited) != strip(again)


def test_g8_finds_a_src_layout_package_without_help_from_the_caller(tmp_path, monkeypatch):
    from sarms.synthesize.draft import draft_one
    from sarms.verify.gate import run_gate

    monkeypatch.delenv("PYTHONPATH", raising=False)
    r = tmp_path / "subject"
    (r / "src" / "app").mkdir(parents=True)
    (r / "tests").mkdir()
    for rel, text in {".importlinter": CONFIG, "src/app/__init__.py": "", "src/app/db.py": "def connect():\n    return 'db'\n",
                      "src/app/service.py": "from app.db import connect\n\n\ndef run():\n    return connect()\n",
                      "src/app/ui.py": "import os\n\n\ndef show():\n    return os.getcwd()\n",
                      "tests/test_app.py": "from app.service import run\n\n\ndef test_run():\n    assert run() == 'db'\n"}.items():
        (r / rel).write_bytes(text.encode())
    g(r, "init", "-q", "-b", "main")
    g(r, "add", "-A")
    g(r, "commit", "-qm", "baseline")
    rd = rules(r, tmp_path)
    sha = push(r, "feature: ui reads db, unused", {"src/app/ui.py": "import os\nfrom app.db import connect  # noqa\n\n\ndef show():\n    return os.getcwd()\n"})
    result, d = draft_one(r, rules_dir=rd, rms_dir=tmp_path / "rms", template=True, log=lambda s: None)
    assert result["verdict"] == "draft_passes", result["attempts"]
    setenv = 'set "PYTHONPATH=src" && ' if os.name == "nt" else "PYTHONPATH=src "
    record, _ = run_gate(r, sha, rd, d, tmp_path / "rms", tests=f"{setenv}python -m pytest -q -p no:cacheprovider", log=lambda s: None)
    assert record["gate"][8]["pass"] is True, gate_lines(record)
    assert record["verdict"] == "accept", gate_lines(record)


# ---------------------------------------------------------------- G4 status (phase 7)

def test_g4_not_evaluated_is_never_recorded_as_passed(tmp_path, monkeypatch):
    import shutil as _sh
    from sarms.synthesize.draft import draft_one
    from sarms.verify.gate import run_gate

    real_which = _sh.which
    monkeypatch.setattr(_sh, "which", lambda name, *a, **k: None if name == "mutmut" else real_which(name, *a, **k))
    repo = make_repo(tmp_path)
    rd = rules(repo, tmp_path)
    sha = push(repo, "feature: ui reads db, unused", {"app/ui.py": "import os\nfrom app.db import connect  # noqa\n\n\ndef show():\n    return os.getcwd()\n"})
    result, d = draft_one(repo, rules_dir=rd, rms_dir=tmp_path / "rms", template=True, log=lambda s: None)
    record, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS, log=lambda s: None)
    g4 = record["gate"][4]
    assert g4.get("status") == "not_evaluated" and g4["pass"] is not True, g4
    assert record["verdict"] == "accept"          # default policy: a missing G4 does not block this correction class
    # the record conforms to the published schema
    import json
    import jsonschema
    schema = json.loads((Path(__file__).resolve().parents[1] / "docs" / "spec" / "decision-record.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(record)
    # and a class the policy names does block on a missing G4
    strict, _ = run_gate(repo, sha, rd, d, tmp_path / "rms", tests=TESTS, log=lambda s: None, policy={"g4_required_for": ["template"]})
    assert strict["verdict"] == "escalate" and strict["stopped_at"] == "G4"
