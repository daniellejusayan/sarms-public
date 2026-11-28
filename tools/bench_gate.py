"""Benchmark for the safer-fixes work: draft + full gate on the fault-injection plants, with reuse off and on.

    python tools/bench_gate.py --data C:/Projects/sarms/data --precheck <fi-test-precheck.csv> --out <dir> [--only kedro ...]

For every plant whose planted test can judge a fix (precheck: it passes, or fails only because the plant itself breaks
the code), both deterministic drafters (template, oracle) draft a fix with the planted test as G3, and every draft that
passes goes through the full gate G0-G8. Each plant is run twice, in alternating order (off-on, on-off, ...), so neither
mode benefits from a warmer disk cache:

  off   no reuse at all: SARMS_DIFFER_CACHE=0 and policy g3_reuse_draft_run=false
  on    reuse where provably unchanged: Differ results keyed by commit, tree, rules and checker code; the draft
        stage's G3 run reused by the gate only for the same command, tree id and environment

Outputs: <out>/bench.csv (one row per plant x drafter x mode: verdict, stopped_at, line statuses, seconds) and
<out>/summary.md (outcome agreement between modes and runtime median / p90). Outcomes must be identical between
the modes; any difference is reported as a failure of the reuse rules.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import statistics as st
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_drafts import oracle_reply  # noqa: E402

from sarms.mining.common import worktree_path  # noqa: E402
from sarms.synthesize.draft import draft_one  # noqa: E402
from sarms.verify.gate import run_gate  # noqa: E402

FI_VENVS = Path(os.environ.get("SARMS_FI_VENVS", Path.home() / ".sarms-fi-venvs"))


def planted_test_cmd(repo_name: str, n) -> str:
    """The same shell-style planted-test command as the fault-injection study (PYTHONPATH on the copy, the subject's
    venv, an empty pytest config), restricted to this plant's test."""
    py = FI_VENVS / repo_name / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    empty = FI_VENVS / "empty-pytest.ini"
    if not empty.exists():
        empty.write_text("[pytest]\n")
    pre = 'set "PYTHONPATH=%CD%\\src;%CD%" && ' if os.name == "nt" else 'PYTHONPATH="$PWD/src:$PWD" '
    return (f'{pre}"{py}" -m pytest tests/sarms_fi/test_sarms_fi_{n}.py -q -p no:cacheprovider --noconftest '
            f'-c "{empty}" --rootdir .')


def run_one(repo, rules_dir, root, p, drafter, mode, out):
    rms = out / mode / repo.name / f"{p['n']}-{drafter}"
    shutil.rmtree(rms, ignore_errors=True)
    rms.mkdir(parents=True)
    os.environ["SARMS_DIFFER_CACHE"] = "0" if mode == "off" else "1"
    policy = {"g3_reuse_draft_run": mode == "on"}
    tests = planted_test_cmd(repo.name, p["n"])
    kw = {"template": True} if drafter == "template" else {}
    if drafter == "oracle":
        reply = oracle_reply(p, root)
        if reply is None:
            return None
        fdir = rms / "oracle-reply"
        fdir.mkdir()
        (fdir / "1.txt").write_text(reply)
        kw = {"base_url": f"fake:{fdir}", "model": "oracle"}
    t0 = time.time()
    res, d = draft_one(repo, p["sha"], rules_dir, rms, edge=p["edge"], tests=tests, log=lambda s: None, **kw)
    t_draft = time.time() - t0
    row = {"repo": repo.name, "n": p["n"], "kind": p["kind"], "drafter": drafter, "mode": mode, "draft": res["verdict"],
           "draft_s": round(t_draft, 1)}
    if res["verdict"] == "draft_passes":
        t1 = time.time()
        rec, _ = run_gate(repo, p["sha"], rules_dir, d, rms, tests=tests, policy=policy, author_parent=p.get("parent"), log=lambda s: None)
        row.update({"verdict": rec["verdict"], "stopped_at": rec.get("stopped_at") or "", "gate_s": round(time.time() - t1, 1),
                    "lines": " ".join(f"{x['line']}={x.get('status')}" for x in rec["gate"]),
                    "g3_reused": bool((rec["gate"][3].get("evidence") or {}).get("reused_draft_run")),
                    "differ_cache": json.dumps(rec.get("timings", {}).get("differ_cache")),
                    "timings": json.dumps({k: v for k, v in rec.get("timings", {}).items() if k != "differ_cache"})})
    else:
        last = res["attempts"][-1] if res["attempts"] else {}
        row.update({"verdict": "draft_escalate", "stopped_at": "draft", "gate_s": 0,
                    "lines": "; ".join(map(str, last.get("problems") or []))[:200]})
    row["total_s"] = round(row["draft_s"] + row["gate_s"], 1)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="the sarms data folder (with <repo>/rms/fi-paper/plants.json)")
    ap.add_argument("--precheck", required=True, help="fi-test-precheck.csv: which planted tests can judge a fix")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--exclude", nargs="*", default=["faststream", "gt4py", "kopf", "MSS", "nilearn"],
                    help="subjects whose planted tests cannot run in this environment")
    a = ap.parse_args()
    data, out = Path(a.data), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    usable = {(r["repo"], r["n"]) for r in csv.DictReader(open(a.precheck, encoding="utf-8"))}
    rows = []
    i = 0
    for pj in sorted(data.glob("*/rms/fi-paper/plants.json")):
        meta = json.loads(pj.read_text())
        repo = Path(meta["repo"])
        if (a.only and repo.name not in a.only) or repo.name in a.exclude:
            continue
        rules_dir = data.parent / meta["rules_dir"] if not Path(meta["rules_dir"]).is_absolute() else Path(meta["rules_dir"])
        root = json.loads((rules_dir / "contracts.json").read_text())["session"]["root_packages"][0].split(".")[0]
        shutil.rmtree(worktree_path(repo, "differcache"), ignore_errors=True)     # every subject starts cold
        for p in meta["plants"]:
            if p["kind"] == "control" or (repo.name, str(p["n"])) not in usable:
                continue
            if repo.name == "abis-mapping" and p["n"] in (3, 4):
                continue                                                         # pytest_mock missing: no valid test
            for drafter in ("template", "oracle"):
                order = ("off", "on") if i % 2 == 0 else ("on", "off")
                i += 1
                for mode in order:
                    row = run_one(repo, rules_dir, root, p, drafter, mode, out)
                    if row:
                        rows.append(row)
                        print(json.dumps(row), flush=True)
                        keys = ["repo", "n", "kind", "drafter", "mode", "draft", "verdict", "stopped_at", "draft_s", "gate_s",
                                "total_s", "g3_reused", "differ_cache", "lines", "timings"]
                        with open(out / "bench.csv", "w", newline="", encoding="utf-8") as f:
                            w = csv.DictWriter(f, fieldnames=keys, restval="", extrasaction="ignore")
                            w.writeheader()
                            w.writerows(rows)
    summarise(rows, out)


def summarise(rows, out):
    pair = {}
    for r in rows:
        pair.setdefault((r["repo"], r["n"], r["drafter"]), {})[r["mode"]] = r
    same = [k for k, v in pair.items() if "on" in v and "off" in v and (v["on"]["verdict"], v["on"]["stopped_at"]) == (v["off"]["verdict"], v["off"]["stopped_at"])]
    diff = [k for k, v in pair.items() if "on" in v and "off" in v and k not in same]

    def stats(mode, col):
        xs = sorted(float(r[col]) for r in rows if r["mode"] == mode)
        return (st.median(xs), xs[int(0.9 * (len(xs) - 1))]) if xs else (0, 0)

    lines = ["# Gate benchmark: reuse off vs on", "",
             f"{len(pair)} plant x drafter cases, {len(same)} with identical outcomes in both modes, {len(diff)} different.", ""]
    if diff:
        lines += ["Different outcomes (reuse must never change a decision):", ""] + [f"- {k}: off={pair[k]['off']['verdict']}/{pair[k]['off']['stopped_at']} on={pair[k]['on']['verdict']}/{pair[k]['on']['stopped_at']}" for k in diff] + [""]
    lines += ["| seconds | off median | off p90 | on median | on p90 |", "| --- | --- | --- | --- | --- |"]
    for col in ("draft_s", "gate_s", "total_s"):
        (om, o9), (nm, n9) = stats("off", col), stats("on", col)
        lines.append(f"| {col} | {om:.1f} | {o9:.1f} | {nm:.1f} | {n9:.1f} |")
    acc = lambda mode: sum(r["verdict"] == "accept" for r in rows if r["mode"] == mode)
    lines += ["", f"Accepted: off {acc('off')}, on {acc('on')}."]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
