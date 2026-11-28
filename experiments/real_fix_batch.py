"""RQ1/RQ2 on the real violations: `sarms run --dry-run` with a local model on every repo that has fixable (direct)
violations. Spot -> draft -> gate (G0-G8), nothing is committed.

Run from the repository root:

    uv run --no-sync python experiments/real_fix_batch.py wemake-python-styleguide sqlfluff ...

G3 uses the repo's own suite through the command from real-baseline.csv, and only where that exact command passes on
the unmodified code (g3_at_head == pass); elsewhere the run goes without tests and the row says so.
Per repo: the full console log in logs/real-fix/<repo>.txt and SARMS's run.json in real-fix/<repo>-run.json;
one row per drafted violation in real-fix.csv (merged, so repos can be rerun one at a time).
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL, BASE_URL = "qwen2.5-coder:latest", "http://localhost:11434/v1"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repos", nargs="+")
    a = ap.parse_args()
    base = {r["repo"]: r for r in csv.DictReader(open(HERE / "real-baseline.csv", encoding="utf-8"))}
    (HERE / "logs" / "real-fix").mkdir(parents=True, exist_ok=True)
    (HERE / "real-fix").mkdir(exist_ok=True)
    out_csv = HERE / "real-fix.csv"
    rows = [r for r in csv.DictReader(open(out_csv, encoding="utf-8"))] if out_csv.exists() else []
    for name in a.repos:
        b = base.get(name, {})
        tests = b.get("test_cmd") if b.get("g3_at_head") == "pass" else None
        why_no_tests = "" if tests else (b.get("baseline") or "no baseline") + (f"; {b['summary'][:120]}" if b.get("summary") else "")
        cmd = [sys.executable, "-m", "sarms.product", "run", f"data/raw/{name}", "--dry-run", "--model", MODEL, "--base-url", BASE_URL]
        if tests:
            cmd += ["--tests", tests]
        print(f"=== {name}: tests {'on' if tests else 'unavailable (' + why_no_tests + ')'}", flush=True)
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        log = p.stdout + p.stderr
        (HERE / "logs" / "real-fix" / f"{name}.txt").write_text(f"$ {' '.join(cmd)}\nexit code: {p.returncode}\n\n{log}", encoding="utf-8")
        rj = Path("data") / name / "rms" / "run.json"
        rows = [r for r in rows if r["repo"] != name]
        if p.returncode != 0 or not rj.exists():
            rows.append({"repo": name, "tests": "on" if tests else "unavailable", "edge": "", "rule": "", "outcome": f"run failed (exit {p.returncode})",
                         "why": log.strip().splitlines()[-1][:200] if log.strip() else "", "decision": "", "seconds": round(time.time() - t0)})
        else:
            shutil.copy(rj, HERE / "real-fix" / f"{name}-run.json")
            rep = json.loads(rj.read_text())
            for o in rep.get("outcomes", []):
                rows.append({"repo": name, "tests": "on" if tests else "unavailable", "edge": o.get("edge", ""), "rule": o.get("rule", ""),
                             "outcome": o.get("outcome", ""), "why": o.get("why", ""), "decision": o.get("decision", ""),
                             "seconds": round(time.time() - t0)})
        print(f"    {name}: exit {p.returncode}, {round(time.time() - t0)} s; " +
              ", ".join(f"{r['edge']} -> {r['outcome']} ({r['why']})" for r in rows if r["repo"] == name), flush=True)
        with open(out_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["repo", "tests", "edge", "rule", "outcome", "why", "decision", "seconds"])
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
