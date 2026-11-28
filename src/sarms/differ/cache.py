"""Reuse a Differ result only when every input it depends on is provably unchanged.

    from sarms.differ.cache import diff_cached
    result = diff_cached(repo_dir, sha, rules_dir, out_dir, cache_dir, tree=None)

`diff_commit` is a pure function of: the commit (`sha`, and its timestamp, which the labels carry), the content of the
tree it analyses, the rule files, the source-root setting, and the checker code (sarms' Differ and labeller, grimp,
import-linter). The cache key covers all of them:

  sha, tree id of the analysed tree (sarms.verify.candidate.tree_id; for `tree=None` the commit itself),
  sha-256 of every file in `rules_dir`, `src`, sha-256 of sarms/differ/diff.py and sarms/differ/*.py,
  installed versions of grimp and import-linter.

Change any of them and the key changes, so a stale result can never be returned. A hit is re-written to `out_dir`
exactly as a fresh run would be (differ.json and differ.sarif), so callers see no difference except time.
Disable with SARMS_DIFFER_CACHE=0 (used by the benchmark to compare with and without reuse).
"""
from __future__ import annotations

import hashlib
import json
import os
from importlib import metadata
from pathlib import Path

from sarms.differ import diff as D


def _digest_dir(d: Path) -> str:
    h = hashlib.sha256()
    if d.exists():
        for f in sorted(p for p in d.rglob("*") if p.is_file()):
            h.update(f.relative_to(d).as_posix().encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def _code_digest() -> str:
    h = hashlib.sha256()
    for f in sorted(Path(D.__file__).parent.glob("*.py")):
        h.update(f.read_bytes())
    for pkg in ("grimp", "import-linter"):
        try:
            h.update(f"{pkg}={metadata.version(pkg)}".encode())
        except metadata.PackageNotFoundError:
            h.update(f"{pkg}=absent".encode())
    return h.hexdigest()


def cache_key(sha: str, tree_ident: str, rules_dir: Path, src) -> str:
    parts = [sha, tree_ident, _digest_dir(Path(rules_dir)), json.dumps(src), _code_digest()]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def default_cache_dir(repo_dir) -> Path:
    """One cache per repository, next to it (like the import-linter cache), shared by the draft step and the gate."""
    return D.worktree_path(Path(repo_dir), "differcache").resolve()


def diff_cached(repo_dir, sha, rules_dir, out_dir, cache_dir="default", src=None, tree=None, write_files=True, repo_label=None):
    if cache_dir == "default":
        cache_dir = default_cache_dir(repo_dir)
    if os.environ.get("SARMS_DIFFER_CACHE", "1") == "0" or cache_dir is None:
        return D.diff_commit(repo_dir, sha, rules_dir, out_dir, src=src, tree=tree, write_files=write_files, repo_label=repo_label)
    repo_dir = Path(repo_dir)
    sha = D.git(repo_dir, "rev-parse", sha).strip()
    if tree is None:
        ident = D.git(repo_dir, "rev-parse", f"{sha}^{{tree}}").strip()     # the commit's own tree
    else:
        from sarms.verify.candidate import tree_id
        ident = tree_id(tree)          # a clean copy of the commit has the same id, so draft and gate share entries
    key = cache_key(sha, ident, rules_dir, src)
    f = Path(cache_dir) / f"{key}.json"
    if f.exists():
        result = json.loads(f.read_text())
        result["cache"] = {"hit": True, "key": key[:16]}
    else:
        result = D.diff_commit(repo_dir, sha, rules_dir, out_dir, src=src, tree=tree, write_files=False, repo_label=repo_label)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({k: v for k, v in result.items() if k != "paths"}, default=str))
        result["cache"] = {"hit": False, "key": key[:16]}
    if write_files:
        out = Path(out_dir) if out_dir else repo_dir / ".rms"
        d = out / "differ" / sha[:12]
        d.mkdir(parents=True, exist_ok=True)
        (d / "differ.json").write_text(json.dumps({k: v for k, v in result.items() if k != "cache"}, indent=1, default=str))
        (d / "differ.sarif").write_text(json.dumps(D.sarif(result, repo_label or repo_dir.name, tree or D.checkout(repo_dir, sha)), indent=1))
        result["paths"] = {"json": str(d / "differ.json"), "sarif": str(d / "differ.sarif")}
    return result
