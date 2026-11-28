"""Fault injection over every repository the product batch prepared (run from the repository root).

    uv run --no-sync python experiments/fi_batch.py --out experiments/fi-batch.csv

For each data/<name>/rms/rules-active that has contracts.json: plant 2 pushes of each kind (unused, helper,
constant, control) with tools/fault_injection.py, then judge them with tools/eval_drafts.py using the
deterministic drafters only (template, oracle; no LLM). One CSV row per plant. Re-runnable: repos already in --out are skipped.
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import time
from pathlib import Path

COLS = ["repo", "n", "kind", "rule_kind", "edge", "detected", "new_violations", "template", "oracle", "status", "seconds"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--per-kind", type=int, default=2)
    ap.add_argument("--timeout", type=int, default=3600)
    a = ap.parse_args()
    out = Path(a.out)
    done = {r["repo"] for r in csv.DictReader(open(out, encoding="utf-8"))} if out.exists() else set()
    run_id = "paper"
    for rules in sorted(Path("data").glob("*/rms/rules-active")):
        name = rules.parent.parent.name
        raw = Path("data/raw") / name
        if name in done or not (rules / "contracts.json").exists() or not raw.exists():
            continue
        fi = rules.parent / "fi-paper"
        t0, base = time.time(), {"repo": name}
        print(f"\n### {name}", flush=True)
        try:
            p = subprocess.run([sys.executable, "tools/fault_injection.py", str(raw), "--rules", str(rules), "--out", str(fi),
                                "--per-kind", str(a.per_kind), "--run-id", run_id], capture_output=True, text=True, timeout=a.timeout)
            (fi.mkdir(parents=True, exist_ok=True), (fi / "plant.log").write_text(p.stdout + p.stderr, encoding="utf-8"))
            if p.returncode != 0 or not (fi / "plants.json").exists():
                write(out, [{**base, "status": "plant_failed", "seconds": round(time.time() - t0)}])
                continue
            p = subprocess.run([sys.executable, "tools/eval_drafts.py", str(fi / "plants.json"), "--models", "template", "oracle",
                                "--run-id", run_id], capture_output=True, text=True, timeout=a.timeout)
            (fi / "eval.log").write_text(p.stdout + p.stderr, encoding="utf-8")
            res = fi / f"results-{run_id}.csv"
            if p.returncode != 0 or not res.exists():
                write(out, [{**base, "status": "eval_failed", "seconds": round(time.time() - t0)}])
                continue
            rows = [{**base, **{k: r.get(k, "") for k in COLS if k in r}, "status": "ok", "seconds": round(time.time() - t0)}
                    for r in csv.DictReader(open(res, encoding="utf-8"))]
            write(out, rows or [{**base, "status": "no_plants"}])
        except subprocess.TimeoutExpired:
            write(out, [{**base, "status": "timeout", "seconds": round(time.time() - t0)}])
        print(f"  done in {round(time.time() - t0)}s", flush=True)


def write(out, rows):
    new = not out.exists()
    with open(out, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        if new:
            w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in COLS})


if __name__ == "__main__":
    main()
