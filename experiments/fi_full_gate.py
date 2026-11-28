"""RQ2, second half: the FULL gate (G0-G8, sarms.verify.gate.run_gate) on every fault-injection draft that passed the
draft-stage checks (FIND/REPLACE applies, imports resolve, G1, and the planted test where it can run).

tools/eval_drafts.py stops at the draft stage. This script asks the next question: would the system actually accept the
draft? The oracle (correct by construction) is the positive control: if the gate rejected it, the gate would be useless.

Run from the repository root:

    uv run --no-sync python experiments/fi_full_gate.py --out experiments/fi-full-gate.csv

G3 gets the planted-test command where the planted test can judge a fix (fi-test-precheck.csv), otherwise no command,
and the gate then refuses by design (G3: "no test command configured"). Each run writes its signed decision record to
data/<repo>/rms/fi-gate/<drafter>/<n>/decisions/.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import runpy
import time
from pathlib import Path

from sarms.verify.gate import run_gate

HERE = Path(__file__).resolve().parent
DRAFTERS = {"ollama:qwen2.5-coder:latest": "qwen", "template": "template", "oracle": "oracle"}
ENV_SUBJECTS = {"faststream", "gt4py", "kopf", "MSS", "nilearn"}
BASE_PATH = os.environ.get("PATH", "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*", help="subject names (smoke test)")
    a = ap.parse_args()
    batch = runpy.run_path(str(HERE / "llm_fi_batch.py"))
    with_tests = {(r["repo"], r["n"]): r for r in csv.DictReader(open(HERE / "llm-fi-batch.csv", encoding="utf-8"))}
    no_tests = {(r["repo"], r["n"]): r for r in csv.DictReader(open(HERE / "llm-fi-notests.csv", encoding="utf-8"))}
    pre = {(r["repo"], r["n"]): r for r in csv.DictReader(open(HERE / "fi-test-precheck.csv", encoding="utf-8"))}
    out_rows = []
    for key, r in with_tests.items():
        repo, n = key
        if r["kind"] == "control" or (a.only and repo not in a.only):
            continue
        env = repo in ENV_SUBJECTS or (repo == "abis-mapping" and n in ("3", "4"))
        if env and key in no_tests:
            r = no_tests[key]
        usable = (not env) and r["tests"] == "on" and key in pre
        meta = json.loads((Path("data") / repo / "rms" / "fi-paper" / "plants.json").read_text())
        plant = next(p for p in meta["plants"] if str(p["n"]) == n)
        tests = None
        venv_bin = batch["SCRATCH"] / repo / "Scripts"
        for col, label in DRAFTERS.items():
            if not str(r.get(col, "")).startswith("draft_passes"):
                continue
            dd = Path(r[col + "_dir"])
            t0 = time.time()
            rec_dir = (Path("data") / repo / "rms" / "fi-gate" / label / n).resolve()
            rec_dir.mkdir(parents=True, exist_ok=True)
            # The gate's G3 runs the command WITHOUT a shell, split on whitespace (sarms.verify.gate._test_cmd), so the
            # draft-stage form (set PYTHONPATH=... && "C:\path with spaces\python.exe" ...) cannot be passed. Same
            # test, same environment: the venv's python first on PATH, PYTHONPATH on the gate's candidate copy, and an
            # empty pytest config at a path without spaces.
            cand = rec_dir / "gate-candidate"
            if usable:
                (rec_dir / "empty-pytest.ini").write_text("[pytest]\n")
                tests = (f"python -m pytest tests/sarms_fi/test_sarms_fi_{n}.py -q -p no:cacheprovider --noconftest "
                         f"-c {rec_dir / 'empty-pytest.ini'} --rootdir .")
                os.environ["PATH"] = f"{venv_bin}{os.pathsep}{BASE_PATH}"
                os.environ["PYTHONPATH"] = f"{cand / 'src'}{os.pathsep}{cand}"
            else:
                os.environ["PATH"] = BASE_PATH
                os.environ.pop("PYTHONPATH", None)
            try:
                rec, path = run_gate(Path("data/raw") / repo, plant["sha"], meta["rules_dir"], dd, rec_dir, tests=tests,
                                     author_parent=plant.get("parent"), log=lambda s: None)
                lines = {g["line"]: g["pass"] for g in rec["gate"]}
                row = {"repo": repo, "n": n, "kind": r["kind"], "drafter": label, "tests": "planted test" if tests else "none",
                       "verdict": rec["verdict"], "stopped_at": rec.get("stopped_at") or "",
                       **{f"G{i}": lines.get(f"G{i}") for i in range(9)},
                       "why": json.dumps(next((g["evidence"] for g in rec["gate"] if g["line"] == rec.get("stopped_at")), ""), default=str)[:300],
                       "decision": str(path), "seconds": round(time.time() - t0)}
            except Exception as e:  # a crash is a result too; keep going
                row = {"repo": repo, "n": n, "kind": r["kind"], "drafter": label, "tests": "planted test" if tests else "none",
                       "verdict": "error", "stopped_at": "", "why": f"{type(e).__name__}: {str(e)[:250]}", "decision": "",
                       "seconds": round(time.time() - t0)}
            out_rows.append(row)
            print(f"{repo}#{n} {r['kind']:8} {label:8} tests={row['tests']:12} -> {row['verdict']}"
                  + (f" at {row['stopped_at']}" if row.get("stopped_at") else "") + f" ({row['seconds']}s)", flush=True)
            keys = ["repo", "n", "kind", "drafter", "tests", "verdict", "stopped_at"] + [f"G{i}" for i in range(9)] + ["why", "decision", "seconds"]
            with open(a.out, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=keys, restval="")
                w.writeheader()
                w.writerows(out_rows)


if __name__ == "__main__":
    main()
