"""The candidate as data: one way to record a drafted change as a patch, apply it, and identify a tree.

    from sarms.verify.candidate import make_patch, apply_patch, tree_id

The draft step, the gate and the kernel all go through these three functions, so a patch means the same thing at every
stage:

  make_patch(worktree)          bytes of `git diff --cached --binary --full-index HEAD` taken through a throw-away
                                index that holds every working file, so files the draft created are included with
                                their contents (not only their names) and binary files survive. The diff carries
                                Git's normalised content; it is never re-encoded by Python, so it has no
                                platform line endings of its own.
  apply_patch(worktree, patch)  `git apply --index` from a file. Applying through the index lets Git write each file
                                back with the repository's own line-ending rules (`.gitattributes`, `core.autocrlf`),
                                so the same patch recreates the candidate in LF-only and CRLF checkouts.
  tree_id(worktree)             the Git tree id of every working file (tracked, or untracked and not ignored), taken
                                through a throw-away index. Two worktrees with the same tree id hold the same content,
                                which is how the draft step proves its patch is faithful and how the gate knows a test
                                result belongs to exactly this candidate.

Neither function touches the worktree's own index or HEAD except `apply_patch`, which is only used on fresh copies.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path


def _git(tree: Path, *args, env=None, check=True) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, env=env)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} failed in {tree}: {r.stderr.decode(errors='replace')[-300:]}")
    return r


def _with_temp_index(tree: Path, fn):
    with tempfile.TemporaryDirectory(prefix="sarms-index-") as d:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(d) / "index")}
        _git(tree, "read-tree", "HEAD", env=env)
        _git(tree, "add", "-A", env=env)
        return fn(env)


def make_patch(tree) -> bytes:
    tree = Path(tree)
    return _with_temp_index(tree, lambda env: _git(tree, "diff", "--cached", "--binary", "--full-index", "HEAD", env=env).stdout)


def tree_id(tree) -> str:
    tree = Path(tree)
    return _with_temp_index(tree, lambda env: _git(tree, "write-tree", env=env).stdout.decode().strip())


def apply_patch(tree, patch: bytes) -> tuple[bool, str]:
    """Apply `patch` to the fresh copy `tree`. -> (applied, git's message)."""
    tree = Path(tree)
    if not patch.strip():
        return True, ""
    with tempfile.TemporaryDirectory(prefix="sarms-patch-") as d:
        pf = Path(d) / "patch.diff"
        pf.write_bytes(patch)
        r = _git(tree, "apply", "--index", "--whitespace=nowarn", str(pf), check=False)
    return r.returncode == 0, r.stderr.decode(errors="replace")


def read_patch(draft_dir) -> bytes:
    p = Path(draft_dir) / "patch.diff"
    return p.read_bytes() if p.exists() else b""


def patch_text(patch: bytes) -> str:
    """The patch as text, for fingerprints and line counts only (never for applying)."""
    return patch.decode("utf-8", errors="replace")
