"""Gate G0–G8 (docs/spec/gate.md), run by tools only, producing a decision record (docs/spec/decision-record.schema.json).

    from sarms.verify.gate import run_gate
    record, path = run_gate(repo_dir, sha, rules_dir, draft_dir, rms_dir, tests="python -m pytest -q", policy=None)

The gate takes the draft step's patch (`patch.diff`) and re-applies it on its own fresh copy of the author's
commit, so nothing the draft step did is trusted (sarms.verify.candidate: the patch carries new files and Git's
normalised bytes, and is applied through the index so line endings follow the repository's own rules). Static lines
first, then the trials; the first failing line stops the run and later lines are recorded as not reached. Every line
has a `status`: "pass", "fail", "not_evaluated" (the line could not run, e.g. no mutation tool) or "not_reached".
Verdict: accept when every line passes, except that a not-evaluated G4 is allowed unless the policy requires G4 for
the draft's correction class; otherwise escalate (the kernel applies nothing; the deviation stays reported). Policy
comes from `.rms/policy.yaml` when present; defaults below.

  G0  the author's functional change is kept: the patch touches no test file; every line the author added is still
      present, in the author's files or in a file the fix touched (so a correct move of the author's code into
      another or a new module is kept, and a fix that drops it is not); every top-level function and class the
      author added is still defined; the author's added tests pass
  G1  the Differ on the candidate: the target violation is gone and no new violation appears
  G2  no new import cycle (an added edge that lies on a cycle; a deletion can split a cycle but never create one),
      no new unassigned package, no hub fan-in growth beyond policy
  G5  no protected path touched; files and lines changed under the class cap
  G6  the draft names the rule it serves and the rule is known and matches the violation
  G7  the patch becomes one commit that `git revert` undoes cleanly (dry run on the copy)
  G3  the test suite is run and passes (sarms.verify.runner, the same runner as the draft stage); the draft stage's
      run is reused only when it ran the same command on the same candidate tree in the same environment
  G4  mutation score on the moved code not below the policy floor (mutmut when available; otherwise the line is
      recorded as not evaluated, and the policy says for which correction classes that blocks: `g4_required_for`)
  G8  the rules compile and the checker passes in a clean run on the candidate (import-linter + our Differ)
"""
from __future__ import annotations

import ast
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import networkx as nx
import yaml

from sarms.differ.cache import diff_cached
from sarms.mining.common import git
from sarms.mining.tree import pythonpath
from sarms.rules.compile import load_bundle, load_rules
from sarms.verify.candidate import apply_patch, patch_text, read_patch, tree_id
from sarms.verify.runner import environment_fingerprint, run_command

VERIFIER_VERSION = "gate-0.2 (2026-11-28)"
DEFAULT_POLICY = {
    "version": "policy-0.2",
    "protected_paths": [r"^\.github/", r"^\.rms/policy\.yaml$", r"^CODEOWNERS$", r"^\.importlinter$", r"(^|/)pyproject\.toml$", r"(^|/)setup\.cfg$"],
    "test_paths": [r"(^|/)tests?/", r"(^|/)test_[^/]*\.py$", r"_test\.py$", r"(^|/)conftest\.py$"],
    "class_caps": {"delete_unused_import": [1, 20], "move_to_layer": [10, 300], "route_through_port": [15, 500], "record_amendment": [3, 120], "llm_draft": [10, 300], "template": [3, 60]},
    "hub_fan_in_growth_max": 2,
    # G4: a missing mutation tool is "not evaluated". It blocks only the correction classes listed here (or every
    # class when g4_required is true). Default: none, because G4 cannot run on every platform; the decision
    # record always says that it was not evaluated.
    "g4_required": False,
    "g4_required_for": [],
    "g4_floor": 0.60,
    "test_timeout": 1800,
    # G3: reuse the draft stage's passing run only when command, candidate tree and environment are identical
    "g3_reuse_draft_run": True,
}
VIOLATION = {"ADDITIONAL", "INVERTED", "MISSING"}


def load_policy(repo_dir: Path):
    p = Path(repo_dir) / ".rms" / "policy.yaml"
    pol = dict(DEFAULT_POLICY)
    if p.exists():
        pol.update(yaml.safe_load(p.read_text()) or {})
    return pol


def _copy(repo_dir: Path, sha: str, where: Path):
    if where.exists():
        shutil.rmtree(where)
    git(repo_dir, "worktree", "prune", check=False)
    subprocess.run(["git", "-C", str(repo_dir), "worktree", "add", "--detach", "-f", str(where), sha], check=True, capture_output=True)
    return where


def _cleanup(repo_dir: Path, where: Path):
    subprocess.run(["git", "-C", str(repo_dir), "worktree", "remove", "--force", str(where)], capture_output=True)
    if where.exists():
        shutil.rmtree(where, ignore_errors=True)


def _changed_files(patch: str):
    return sorted({m.group(1) for m in re.finditer(r"^\+\+\+ b/(.+)$", patch, re.M)})


def _cycles(rows_edges):
    g = nx.DiGraph()
    g.add_edges_from(rows_edges)
    return {frozenset(c) for c in nx.strongly_connected_components(g) if len(c) > 1}


def new_cycles(before_edges, after_edges):
    """Cycles the change created. A cycle is new exactly when an edge the change added lies on a cycle of the graph
    after the change (both ends in one strongly connected component, or a self-loop). A pure deletion therefore
    never creates one, even when it splits a cycle into smaller ones; an added edge inside an existing cycle, or one
    that merges two cycles, does. -> [{"edge": "a -> b", "cycle": [members]}], empty when none."""
    before, after = {tuple(e) for e in before_edges}, {tuple(e) for e in after_edges}
    g = nx.DiGraph()
    g.add_edges_from(after)
    comp = {}
    for i, c in enumerate(nx.strongly_connected_components(g)):
        for m in c:
            comp[m] = (i, c)
    out = []
    for a, b in sorted(after - before):
        if a == b or (comp[a][0] == comp[b][0] and len(comp[a][1]) > 1):
            out.append({"edge": f"{a} -> {b}", "cycle": sorted(comp[a][1])})
    return out


def _top_level_defs(text: str):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    return {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


def _line(gate, name, ok, evidence, status=None):
    gate[name]["pass"] = ok
    gate[name]["status"] = status or ("pass" if ok else "fail")
    gate[name]["evidence"] = evidence


def run_gate(repo_dir, sha, rules_dir, draft_dir, rms_dir, tests=None, policy=None, salt=None, log=print, author_parent=None):
    repo_dir, rules_dir, draft_dir, rms_dir = Path(repo_dir).resolve(), Path(rules_dir), Path(draft_dir), Path(rms_dir)
    t0 = time.time()
    timings = {}
    pol = {**DEFAULT_POLICY, **(policy or load_policy(repo_dir))}
    sha = sha or git(repo_dir, "rev-parse", "HEAD").strip()
    draft = json.loads((draft_dir / "result.json").read_text())
    patch_bytes = read_patch(draft_dir)
    patch = patch_text(patch_bytes)
    gate = {f"G{i}": {"line": f"G{i}", "pass": None, "status": "not_reached", "evidence": None} for i in range(9)}
    trial_runs = []
    stop = None
    cand_tree = None
    before = after = {}
    cand = _copy(repo_dir, sha, (rms_dir / "gate-candidate").resolve())
    try:
        t = time.time()
        files = _changed_files(patch)
        ok_apply, msg = apply_patch(cand, patch_bytes)
        if not ok_apply:
            _line(gate, "G0", False, {"error": "patch does not apply: " + msg[-300:]})
            stop = "G0"
        else:
            cand_tree = tree_id(cand)
        # ---- G0: the author's change is kept; no test touched
        if stop is None:
            parent = author_parent or (git(repo_dir, "rev-parse", f"{sha}^", check=False).strip() or None)
            author_diff = git(repo_dir, "diff", f"{parent}..{sha}", "--", ".", check=False) if parent else ""
            author_files = _changed_files(author_diff)
            # where the author's code may legitimately be after the fix: the author's files, or any file the fix touched
            search = sorted(set(author_files) | set(files))
            text = {f: ((cand / f).read_text(errors="replace") if (cand / f).exists() else "") for f in search}
            author_hunks = [h for h in re.split(r"^@@.*$", author_diff, flags=re.M)[1:]] if author_diff else []
            added_lines = [ln[1:] for h in author_hunks for ln in h.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
            # the one thing the fix may remove from the author's change is the violating import itself
            forbidden = (draft.get("violation") or {}).get("edge_to", "")
            viol_line = re.compile(r"^\s*(from\s+" + re.escape(forbidden) + r"(\.|\s)|import\s+" + re.escape(forbidden) + r"(\.|\s|$))") if forbidden else None
            kept, missing = 0, []
            for ln in added_lines:
                s_ = ln.strip()
                if not s_ or (viol_line and viol_line.match(ln)) or any(s_ in text[f] for f in search):
                    kept += 1
                else:
                    missing.append(s_[:120])
            # every top-level function and class the author added (outside tests) is still defined somewhere
            is_test = lambda f: any(re.search(p, f) for p in pol["test_paths"])
            added_defs = set()
            for f in author_files:
                if not f.endswith(".py") or is_test(f):
                    continue
                now = _top_level_defs(git(repo_dir, "show", f"{sha}:{f}", check=False) or "") or set()
                was = _top_level_defs(git(repo_dir, "show", f"{parent}:{f}", check=False) or "") if parent else set()
                added_defs |= now - (was or set())
            defined = set()
            for f in search:
                if f.endswith(".py"):
                    defined |= _top_level_defs(text[f]) or set()
            defs_missing = sorted(added_defs - defined)
            tests_touched = [f for f in files if is_test(f)]
            # the author's own tests still pass (only when a test runner is configured)
            author_tests = [f for f in author_files if is_test(f) and (cand / f).exists()]
            author_tests_ok = True
            if tests and author_tests:
                r = run_command(tests, cand, pol["test_timeout"], extra_args=author_tests)
                author_tests_ok = r["pass"]
                trial_runs.append(f"G0:{hashlib.sha1(r['tail'].encode()).hexdigest()[:10]}")
            ok = not tests_touched and kept == len(added_lines) and not defs_missing and author_tests_ok
            _line(gate, "G0", ok, {"diff_lines_kept": f"{kept}/{len(added_lines)}", "missing_lines": missing[:10],
                                   "author_definitions": sorted(added_defs), "definitions_missing": defs_missing,
                                   "searched_files": search, "tests_touched": tests_touched,
                                   "author_tests": author_tests, "author_tests_pass": author_tests_ok})
            if not ok:
                stop = "G0"
        timings["G0"] = round(time.time() - t, 2)
        # ---- G1: Differ before/after
        t = time.time()
        # reused only when commit, tree content, rules and checker code are identical (sarms.differ.cache)
        before = diff_cached(repo_dir, sha, rules_dir, rms_dir / "gate-before", write_files=True)
        after = diff_cached(repo_dir, sha, rules_dir, rms_dir / "gate-after", tree=cand, write_files=True)
        timings["differ_cache"] = {"before": (before.get("cache") or {}).get("hit"), "after": (after.get("cache") or {}).get("hit")}
        if stop is None:
            b = {(r["contract"], r["edge_from"], r["edge_to"]) for r in before["rows"] if r["label"] in VIOLATION}
            a = {(r["contract"], r["edge_from"], r["edge_to"]) for r in after["rows"] if r["label"] in VIOLATION}
            target = draft.get("violation") or {}
            tkey = (target.get("contract"), target.get("edge_from"), target.get("edge_to"))
            gone = tkey not in a if all(tkey) else len(a) < len(b)
            new = sorted(a - b)
            ok = gone and not new
            _line(gate, "G1", ok, {"violations_before": len(b), "violations_after": len(a), "target_gone": gone,
                                   "new_violations": [f"{x[1]} -> {x[2]}" for x in new]})
            if not ok:
                stop = "G1"
        timings["G1"] = round(time.time() - t, 2)
        # ---- G2: indicators
        t = time.time()
        if stop is None:
            cyc = new_cycles(before.get("edges", []), after.get("edges", []))
            ub = {i["edge_from"] for i in before.get("indicators", []) if i["indicator"] == "unassigned"}
            ua = {i["edge_from"] for i in after.get("indicators", []) if i["indicator"] == "unassigned"}
            fan_b, fan_a = {}, {}
            for e in before.get("edges", []):
                fan_b[e[1]] = fan_b.get(e[1], 0) + 1
            for e in after.get("edges", []):
                fan_a[e[1]] = fan_a.get(e[1], 0) + 1
            hub_growth = {m: fan_a[m] - fan_b.get(m, 0) for m in fan_a if fan_a[m] - fan_b.get(m, 0) > pol["hub_fan_in_growth_max"]}
            ok = not cyc and not (ua - ub) and not hub_growth
            _line(gate, "G2", ok, {"new_cycles": cyc, "new_unassigned": sorted(ua - ub), "hub_growth": hub_growth})
            if not ok:
                stop = "G2"
        timings["G2"] = round(time.time() - t, 2)
        # ---- G5: protected paths and blast radius
        if stop is None:
            prot = [f for f in files if any(re.search(p, f) for p in pol["protected_paths"])]
            n_lines = sum(1 for ln in patch.splitlines() if (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---")))
            cls = draft.get("class", "llm_draft")
            cap_files, cap_lines = pol["class_caps"].get(cls, pol["class_caps"]["llm_draft"])
            ok = not prot and len(files) <= cap_files and n_lines <= cap_lines
            _line(gate, "G5", ok, {"paths_touched": files, "protected": prot, "blast_radius": {"files": len(files), "lines": n_lines, "cap": [cap_files, cap_lines]}})
            if not ok:
                stop = "G5"
        # ---- G6: rule link
        if stop is None:
            rid = (draft.get("violation") or {}).get("rule_id")
            known = {r["id"]: r for r in load_rules(rules_dir)}
            v = draft.get("violation") or {}
            ok = rid in known and known[rid]["from"] == v.get("edge_from") and known[rid]["to"] == v.get("edge_to")
            _line(gate, "G6", ok, {"rule_id": rid, "known": rid in known})
            if not ok:
                stop = "G6"
        # ---- G7: one commit, revertible (dry run on the candidate copy)
        t = time.time()
        if stop is None:
            subprocess.run(["git", "-C", str(cand), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(cand), "-c", "user.name=sensolens-sarms", "-c", "user.email=sensolens-sarms@sarms.invalid",
                            "commit", "-q", "-m", "sarms: candidate"], check=True, capture_output=True)
            fix_sha = git(cand, "rev-parse", "HEAD").strip()
            r = subprocess.run(["git", "-C", str(cand), "-c", "user.name=sensolens-sarms", "-c", "user.email=sensolens-sarms@sarms.invalid",
                                "revert", "--no-edit", fix_sha], capture_output=True, text=True)
            same = git(cand, "diff", sha, "--", ".", check=False).strip() == "" if r.returncode == 0 else False
            # back to the candidate state for the trials
            subprocess.run(["git", "-C", str(cand), "reset", "-q", "--hard", fix_sha], check=True, capture_output=True)
            ok = r.returncode == 0 and same
            _line(gate, "G7", ok, {"revert_dry_run": "clean" if ok else r.stderr[-200:], "tree_restored": same})
            if not ok:
                stop = "G7"
        timings["G5-G7"] = round(time.time() - t, 2)
        # ---- G3: full suite
        t = time.time()
        if stop is None:
            if tests:
                reuse = _reusable_draft_run(draft, tests, cand_tree) if pol.get("g3_reuse_draft_run", True) else None
                if reuse:
                    trial_runs.append(f"G3:{hashlib.sha1(reuse['tail'].encode()).hexdigest()[:10]}")
                    _line(gate, "G3", True, {"reused_draft_run": True, "candidate_tree": cand_tree, "command": tests,
                                             "seconds_saved": reuse.get("seconds"), "tail": reuse["tail"][-600:]})
                else:
                    r = run_command(tests, cand, pol["test_timeout"])
                    run_id = f"G3:{hashlib.sha1(r['tail'].encode()).hexdigest()[:10]}"
                    trial_runs.append(run_id)
                    _line(gate, "G3", r["pass"], {"pytest_run_id": run_id, "returncode": r["exit"], "seconds": r["seconds"],
                                                  "candidate_tree": cand_tree, "tail": r["tail"][-600:]})
            else:
                _line(gate, "G3", False, {"pytest_run_id": None, "error": "no test command configured"})
            if not gate["G3"]["pass"]:
                stop = "G3"
        timings["G3"] = round(time.time() - t, 2)
        # ---- G4: mutation score (mutmut if present)
        t = time.time()
        if stop is None:
            cls = draft.get("class", "llm_draft")
            required = bool(pol.get("g4_required")) or cls in (pol.get("g4_required_for") or [])
            if shutil.which("mutmut") and files:
                r = subprocess.run(["mutmut", "run", "--paths-to-mutate", ",".join(files), "--no-progress"], cwd=cand, capture_output=True, text=True, timeout=pol["test_timeout"])
                m = re.search(r"(\d+)/(\d+)\s+.*killed", r.stdout)
                score = int(m.group(1)) / max(int(m.group(2)), 1) if m else None
                if score is None:
                    _line(gate, "G4", None, {"mutmut_after": None, "note": "mutmut ran but reported no score", "required": required}, status="not_evaluated")
                else:
                    _line(gate, "G4", score >= pol["g4_floor"], {"mutmut_after": score, "floor": pol["g4_floor"], "required": required})
            else:
                _line(gate, "G4", None, {"mutmut_after": None, "required": required,
                                         "note": "not evaluated: mutmut is not available here" + ("; the policy requires G4 for this class" if required else
                                                                                                  "; the policy does not require G4 for this class")},
                      status="not_evaluated")
            if gate["G4"]["status"] == "fail" or (gate["G4"]["status"] == "not_evaluated" and required):
                stop = "G4"
        timings["G4"] = round(time.time() - t, 2)
        # ---- G8: clean run of the checker on the candidate
        t = time.time()
        if stop is None:
            # the checker must find the package wherever it lives (src/ layouts, monorepos), independent of the
            # caller's environment: the same source roots the Differ uses
            roots_paths, _ = pythonpath(cand.resolve(), load_bundle(rules_dir)["session"]["root_packages"])
            env = {**os.environ, "PYTHONPATH": os.pathsep.join([*roots_paths, *filter(None, [os.environ.get("PYTHONPATH")])])}
            r = subprocess.run(["lint-imports"], cwd=cand, capture_output=True, text=True, env=env) if (cand / ".importlinter").exists() or (cand / "setup.cfg").exists() else None
            rules_ok = all(x["label"] not in VIOLATION or x.get("enforce") is False for x in after["rows"]) or len({(x["edge_from"], x["edge_to"]) for x in after["rows"] if x["label"] in VIOLATION}) < len(
                {(x["edge_from"], x["edge_to"]) for x in before["rows"] if x["label"] in VIOLATION})
            ok = rules_ok and (r is None or r.returncode == 0 or "Contracts:" in (r.stdout + r.stderr))
            run_id = f"G8:{hashlib.sha1(((r.stdout + r.stderr) if r else 'differ').encode()).hexdigest()[:10]}"
            trial_runs.append(run_id)
            _line(gate, "G8", ok, {"ci_run_id": run_id, "lint_imports": (r.stdout + r.stderr)[-300:] if r else "n/a (Differ only)"})
            if not ok:
                stop = "G8"
        timings["G8"] = round(time.time() - t, 2)
    finally:
        _cleanup(repo_dir, cand)
    verdict = "accept" if stop is None else "escalate"
    record = {"sha": sha, "verdict": verdict, "class": draft.get("class", "llm_draft"), "gate": [gate[f"G{i}"] for i in range(9)],
              "candidate_tree": cand_tree,
              "differ_before": str(before["paths"]["sarif"]) if before.get("paths") else "", "differ_after": str(after["paths"]["sarif"]) if after.get("paths") else "",
              "trial_runs": trial_runs, "prompt_hash": draft.get("prompt_hash") or hashlib.sha256(patch_bytes).hexdigest(),
              "policy_version": pol["version"], "verifier_version": VERIFIER_VERSION, "applied_commit": None}
    key = (salt or _salt(repo_dir)).encode()
    record["signature"] = hmac.new(key, json.dumps(record, sort_keys=True, default=str).encode(), hashlib.sha256).hexdigest()
    record["seconds"] = round(time.time() - t0, 1)
    record["timings"] = timings
    record["stopped_at"] = stop
    out = rms_dir / "decisions"
    out.mkdir(parents=True, exist_ok=True)
    # one record per draft: two violations judged on the same commit must not overwrite each other's record
    path = out / f"{sha}-{draft_dir.name}.json"
    path.write_text(json.dumps(record, indent=1, default=str))
    log(f"gate: {verdict}" + (f" (stopped at {stop})" if stop else " (G0-G8 pass)") + f" in {record['seconds']}s -> {path}")
    return record, path


def _reusable_draft_run(draft: dict, tests: str, cand_tree):
    """The draft stage's passing G3 run, if it is provably the same trial: same command, same candidate tree (the
    gate's independently re-applied copy has the tree id the draft stage tested), same environment."""
    if not cand_tree or draft.get("candidate_tree") != cand_tree:
        return None
    for att in reversed(draft.get("attempts", [])):
        g3 = att.get("g3")
        if g3 and att.get("pass") and g3.get("pass") and g3.get("command") == tests and g3.get("candidate_tree") == cand_tree \
                and g3.get("environment") == environment_fingerprint():
            return g3
    return None


def _salt(repo_dir: Path) -> str:
    for p in (repo_dir / ".salt", Path.cwd() / ".salt"):
        if p.exists():
            return p.read_text().strip()
    return "sarms-dev-salt"


def verify_signature(record: dict, salt: str) -> bool:
    body = {k: v for k, v in record.items() if k not in ("signature", "seconds", "stopped_at", "timings")}
    expect = hmac.new(salt.encode(), json.dumps(body, sort_keys=True, default=str).encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expect, record.get("signature", ""))
