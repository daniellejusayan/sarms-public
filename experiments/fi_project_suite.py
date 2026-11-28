"""Does an accepted fix preserve the whole program, not only the planted function? For every fault-injection draft the
full gate accepted, in a repository whose own suite has a valid G3 baseline (real-baseline.csv, g3_at_head == pass),
apply the recorded patch to a fresh checkout of the planted commit and run the project's entire suite with the same
command as G3 on the real violations. If it fails, the same suite is also run on the planted commit without the fix,
to tell a regression caused by the fix from one caused by the plant.

Run from the repository root:

    uv run --no-sync python experiments/fi_project_suite.py kedro wemake-python-styleguide ggshield
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from real_baseline import sh  # noqa: E402  (process-tree kill on timeout)


def last_line(out):
    t = [l for l in out.strip().splitlines() if l.strip()]
    return (t[-1] if t else "")[:200]


def main():
    repos = sys.argv[1:]
    base = {r["repo"]: r for r in csv.DictReader(open(HERE / "real-baseline.csv", encoding="utf-8"))}
    gate = [g for g in csv.DictReader(open(HERE / "fi-full-gate.csv", encoding="utf-8")) if g["verdict"] == "accept"]
    out_csv = HERE / "fi-project-suite.csv"
    rows = list(csv.DictReader(open(out_csv, encoding="utf-8"))) if out_csv.exists() else []
    logs = HERE / "logs" / "fi-project-suite"
    logs.mkdir(parents=True, exist_ok=True)
    for g in gate:
        repo = g["repo"]
        if repos and repo not in repos:
            continue
        b = base.get(repo, {})
        if b.get("g3_at_head") != "pass":
            continue
        if any(r["repo"] == repo and r["n"] == g["n"] and r["drafter"] == g["drafter"] and r.get("suite_with_fix") for r in rows):
            continue  # resumable: already measured
        rec = json.loads(Path(g["decision"]).read_text())
        meta = json.loads((Path("data") / repo / "rms" / "fi-paper" / "plants.json").read_text())
        plant = next(p for p in meta["plants"] if str(p["n"]) == g["n"])
        res = next(Path(x) for x in [csv_dir(repo, g)] if x)
        wt = (Path("data") / repo / "rms" / "fi-suite-wt").resolve()
        clone = Path("data/raw") / repo
        subprocess.run(["git", "-C", str(clone), "worktree", "remove", "--force", str(wt)], capture_output=True)
        shutil.rmtree(wt, ignore_errors=True)
        subprocess.run(["git", "-C", str(clone), "worktree", "add", "--detach", "-f", str(wt), plant["sha"]], check=True, capture_output=True)
        t0 = time.time()
        try:
            patch = (res / "patch.diff").read_text()
            ap = subprocess.run(["git", "-C", str(wt), "apply", "--whitespace=nowarn", "-"], input=patch, text=True, capture_output=True)
            if ap.returncode:
                row = {"suite_with_fix": "patch does not apply", "summary": ap.stderr[-200:]}
            else:
                rc, out = sh(b["test_cmd"], cwd=wt, timeout=3600)
                (logs / f"{repo}-{g['n']}-{g['drafter']}.txt").write_text(f"$ {b['test_cmd']}\nexit {rc}\n\n{out}", encoding="utf-8")
                row = {"suite_with_fix": "pass" if rc == 0 else f"fail ({rc})", "summary": last_line(out)}
                if rc != 0:
                    subprocess.run(["git", "-C", str(wt), "checkout", "-q", "--", "."], capture_output=True)
                    rc0, out0 = sh(b["test_cmd"], cwd=wt, timeout=3600)
                    row["suite_at_plant_without_fix"] = "pass" if rc0 == 0 else f"fail ({rc0})"
        finally:
            subprocess.run(["git", "-C", str(clone), "worktree", "remove", "--force", str(wt)], capture_output=True)
        row = {"repo": repo, "n": g["n"], "kind": g["kind"], "drafter": g["drafter"], **row, "seconds": round(time.time() - t0)}
        rows = [r for r in rows if not (r["repo"] == repo and r["n"] == g["n"] and r["drafter"] == g["drafter"])] + [row]
        print(row, flush=True)
        with open(out_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["repo", "n", "kind", "drafter", "suite_with_fix", "suite_at_plant_without_fix", "summary", "seconds"],
                               restval="", extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)


def csv_dir(repo, g):
    """The draft folder of this drafter's draft for this plant."""
    col = {"qwen": "ollama:qwen2.5-coder:latest", "template": "template", "oracle": "oracle"}[g["drafter"]] + "_dir"
    for f in ("llm-fi-batch.csv", "llm-fi-notests.csv"):
        for r in csv.DictReader(open(HERE / f, encoding="utf-8")):
            if r["repo"] == repo and r["n"] == g["n"] and r.get(col) and str(r.get(col[:-4], "")).startswith("draft_passes"):
                return r[col]
    return None


if __name__ == "__main__":
    main()
