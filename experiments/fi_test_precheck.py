"""Sanity check for RQ2 with tests: does each planted test pass on the PLANTED commit, before any fix?

If it does not, the test cannot judge a fix for that plant (missing optional dependency, generated file absent from a
git checkout, code too old for the interpreter, ...): every drafter, the oracle included, would fail G3 for a reason
that has nothing to do with the fix. Such plants are re-judged without tests and reported as "tests unavailable".

Run from the repository root:

    uv run --no-sync python experiments/fi_test_precheck.py experiments/llm-fi-batch.csv \
        --out experiments/fi-test-precheck.csv
"""
from __future__ import annotations

import argparse
import csv
import runpy
from pathlib import Path

from sarms.synthesize.draft import fresh_copy, run_tests

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("batch_csv")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    batch = runpy.run_path(str(HERE / "llm_fi_batch.py"))
    rows = [r for r in csv.DictReader(open(a.batch_csv, encoding="utf-8")) if r["kind"] != "control" and r["tests"] == "on"]
    out = []
    for r in rows:
        repo = Path("data/raw") / r["repo"]
        py = batch["SCRATCH"] / r["repo"] / "Scripts" / "python.exe"
        if not py.exists():
            py = batch["SCRATCH"] / r["repo"] / "bin" / "python"
        cmd = batch["test_cmd"](py).replace("tests/sarms_fi", f"tests/sarms_fi/test_sarms_fi_{r['n']}.py")
        wt = fresh_copy(repo, r["sha"])
        res = run_tests(wt, cmd, 600)
        lines = [l.strip() for l in res.get("tail", "").splitlines() if l.strip()]
        why = next((l for l in lines if l.startswith("E ")), lines[-1] if lines else "")
        out.append({"repo": r["repo"], "n": r["n"], "kind": r["kind"], "sha": r["sha"],
                    "planted_test_at_plant": "pass" if res["pass"] else f"fail ({res['exit']})",
                    "why": "" if res["pass"] else why[:200]})
        print(out[-1], flush=True)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    bad = [o for o in out if o["planted_test_at_plant"] != "pass"]
    print(f"{len(out) - len(bad)}/{len(out)} planted tests pass at the plant; unusable: "
          + ", ".join(f"{o['repo']}#{o['n']}" for o in bad))


if __name__ == "__main__":
    main()
