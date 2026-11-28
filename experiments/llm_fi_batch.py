"""RQ2 with a real language model: re-judge every fault-injection plant with Gemini, the template and the oracle,
this time WITH the planted tests (G3) run against each drafted copy.

Run from the repository root (it needs that project's environment):

    uv run --no-sync python experiments/llm_fi_batch.py --out experiments/llm-fi-batch.csv
    ... --only kedro --plants 1            # smoke test on one plant

What it adds to tools/eval_drafts.py, without changing the sarms repository:
  * retries on HTTP 429/500/503 with back-off and a minimum gap between calls (free-tier limits);
  * one throw-away virtual environment per subject (outside the clone) with the subject and pytest installed, so the
    planted test can import the drafted module. The test runs in the drafted copy with PYTHONPATH pointing at it, an
    empty pytest config (the subject's addopts/plugins are not applied) and --noconftest. If a subject cannot be
    installed, its plants are still drafted and gated, and the row says tests=unavailable (never counted as passed);
  * resumable: a subject whose results-llm.csv exists is skipped.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import runpy
import subprocess
import sys
import time
from pathlib import Path

MODEL = "gemini:gemini-3.5-flash"
RUN_ID = "llm"
SCRATCH = Path(os.environ.get("SARMS_FI_VENVS", Path.home() / ".sarms-fi-venvs"))


def patch_llm(min_gap: float, log):
    from sarms.synthesize import llm
    orig = llm.complete
    state = {"last": 0.0, "calls": 0}

    def complete(*args, **kw):
        for attempt in range(10):
            wait = state["last"] + min_gap - time.time()
            if wait > 0:
                time.sleep(wait)
            state["last"] = time.time()
            try:
                out = orig(*args, **kw)
                state["calls"] += 1
                return out
            except llm.LLMError as e:
                msg = str(e)
                if "per day" in msg.lower() or "PerDay" in msg or "exceeded your current quota" in msg:
                    log(f"daily quota exhausted: {msg[:200]}")
                    raise SystemExit(3)
                if not re.search(r"HTTP (429|500|502|503|504)|cannot reach", msg) or attempt == 9:
                    raise
                pause = min(300, 15 * 2 ** attempt)
                log(f"    LLM busy ({msg[:60]}...), retry {attempt + 1} in {pause}s")
                time.sleep(pause)
    llm.complete = complete
    return state


def make_venv(repo: Path, log) -> Path | None:
    v = SCRATCH / repo.name
    py = v / "Scripts" / "python.exe" if os.name == "nt" else v / "bin" / "python"
    ok = v / ".installed"
    if ok.exists():
        return py
    if (v / ".failed").exists():
        return None
    SCRATCH.mkdir(parents=True, exist_ok=True)
    log(f"  installing {repo.name} into {v} ...")
    cmds = [["uv", "venv", "-q", "--python", "3.12", str(v)],
            ["uv", "pip", "install", "-q", "--python", str(py), str(repo), "pytest"]]
    for c in cmds:
        r = subprocess.run(c, capture_output=True, text=True, timeout=3600)
        if r.returncode:
            log(f"  install failed: {(r.stderr or r.stdout)[-300:]}")
            v.mkdir(parents=True, exist_ok=True)
            (v / ".failed").write_text(r.stderr[-4000:])
            return None
    ok.write_text("ok")
    return py


def test_cmd(py: Path) -> str:
    empty = SCRATCH / "empty-pytest.ini"
    empty.write_text("[pytest]\n")
    if os.name == "nt":
        return (f'set "PYTHONPATH=%CD%\\src;%CD%" && "{py}" -m pytest tests/sarms_fi -q -p no:cacheprovider '
                f'--noconftest -c "{empty}" --rootdir .')
    return (f'PYTHONPATH="$PWD/src:$PWD" "{py}" -m pytest tests/sarms_fi -q -p no:cacheprovider '
            f'--noconftest -c "{empty}" --rootdir .')


def main():
    global RUN_ID
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*", help="subject names")
    ap.add_argument("--plants", help="comma-separated plant numbers (smoke test)")
    ap.add_argument("--min-gap", type=float, default=7.0, help="seconds between LLM calls")
    ap.add_argument("--no-tests", action="store_true")
    ap.add_argument("--model", default=MODEL, help="eval_drafts model spec, e.g. ollama:qwen2.5-coder:latest")
    ap.add_argument("--run-id", default=RUN_ID)
    a = ap.parse_args()
    RUN_ID = a.run_id
    if a.plants:
        RUN_ID = "llm-smoke"
    logf = open(Path(a.out).with_suffix(".log"), "a", encoding="utf-8")

    def log(s):
        print(s, flush=True)
        logf.write(s + "\n")
        logf.flush()

    if a.model.startswith("gemini:") and not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY is not set")
    state = patch_llm(a.min_gap, log)
    subjects = sorted(p.parent.parent.parent for p in Path("data").glob("*/rms/fi-paper/plants.json"))
    if a.only:
        subjects = [s for s in subjects if s.name in a.only]
    rows_out = []
    for s in subjects:
        pj = s / "rms" / "fi-paper" / "plants.json"
        res = pj.parent / f"results-{RUN_ID}.csv"
        if res.exists() and not a.plants:
            log(f"{s.name}: done earlier, skipping")
        else:
            log(f"\n=== {s.name} ===")
            repo = Path("data/raw") / s.name
            py = None if a.no_tests else make_venv(repo, log)
            argv = ["eval_drafts.py", str(pj), "--models", a.model, "template", "oracle", "--run-id", RUN_ID]
            if py:
                argv += ["--tests", test_cmd(py)]
            if a.plants:
                argv += ["--only", a.plants]
            t0 = time.time()
            sys.argv = argv
            try:
                runpy.run_path("tools/eval_drafts.py", run_name="__main__")
            except SystemExit as e:
                if e.code == 3:
                    log("stopping: daily quota; rerun later to resume")
                    break
                if e.code not in (0, None):
                    log(f"{s.name}: eval_drafts exited {e.code}")
            except Exception as e:  # keep going with the next subject
                log(f"{s.name}: error {type(e).__name__}: {str(e)[:300]}")
                continue
            log(f"{s.name}: {time.time() - t0:.0f}s, tests={'on' if py else 'unavailable'}, LLM calls so far {state['calls']}")
            (pj.parent / f"tests-{RUN_ID}.txt").write_text("on" if py else "unavailable")
        if res.exists():
            tests = (pj.parent / f"tests-{RUN_ID}.txt")
            for r in csv.DictReader(open(res, encoding="utf-8")):
                r["repo"] = s.name
                r["tests"] = tests.read_text() if tests.exists() else "?"
                rows_out.append(r)
    if rows_out and not a.plants:
        keys = ["repo", "tests"] + [k for k in rows_out[0] if k not in ("repo", "tests")]
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows_out)
        log(f"wrote {len(rows_out)} rows to {a.out}")


if __name__ == "__main__":
    main()
