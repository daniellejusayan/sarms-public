"""Before judging real-violation fixes with tests (G3), check that each subject's own test suite runs at HEAD.
Run from the repository root:

    python experiments/real_baseline.py kedro ramses_rf ... --out experiments/real-baseline.csv

Per subject: a fresh venv outside the clone, the package plus the test dependencies the project itself declares
(RECIPES: an extra, a PEP 735 group, a requirements file, a Poetry group or a Pipfile section), then the whole suite
in the clone with PYTHONPATH on the clone (30-minute limit for the suite, killed as a process tree; 5 minutes per test
via pytest-timeout, so a hanging test counts as failing at HEAD; pytest-randomly and xdist disabled). Tests that already
fail at HEAD are written to <venv>/baseline-failures.txt; the G3 command later deselects exactly those, so a fix is
judged only on tests that passed before it. A subject whose suite cannot be collected is "tests unavailable".
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import time
import tomllib
from pathlib import Path

SCRATCH = Path.home() / ".sarms-real-venvs"


def poetry_group(repo, g):
    deps = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["poetry"]["group"][g]["dependencies"]
    out = []
    for k, v in deps.items():
        spec = v if isinstance(v, str) else v.get("version", "*")
        out.append(k if spec in ("*", "") else k + spec.replace("^", ">="))
    return out


def pipfile_dev(repo):
    pf = tomllib.loads((repo / "Pipfile").read_text(encoding="utf-8"))
    out = []
    for k, v in pf.get("dev-packages", {}).items():
        ver, mk = (v, "") if isinstance(v, str) else (v.get("version", "*"), v.get("markers", ""))
        out.append(k + ("" if ver in ("*", "") else ver) + (f"; {mk}" if mk else ""))
    return out


# how each subject declares its test dependencies (read from its own files)
RECIPES = {
    "kedro": [["{repo}[test]"]],
    "ramses_rf": [["{repo}", "-r", "{repo}/requirements/requirements_dev.txt"]],
    "wemake-python-styleguide": [["{repo}"], lambda r: poetry_group(r, "dev")],
    "sqlfluff": [["{repo}", "-r", "{repo}/requirements_dev.txt"]],
    "checkov": [["{repo}"], pipfile_dev],
    "mlrun": [["-r", "{repo}/requirements.txt", "-r", "{repo}/dev-requirements.txt"]],
    "faststream": [["{repo}[cli]", "--group", "testing"]],
    "ggshield": [["{repo}", "--group", "tests"]],
    "nilearn": [["{repo}", "--group", "test"]],
}


TEST_TIMEOUT = 300  # seconds per test
PYTHON = {"ramses_rf": "3.13",  # its pyproject requires-python >= 3.13
          "mlrun": "3.11"}      # its setup.py python_requires >=3.11, <3.12
LOGS = Path(__file__).resolve().parent / "logs" / "baseline"  # full output of every step, one folder per repo


def multiprocessing_test_files(repo):
    """kedro's ParallelRunner tests (process pools) hang on Windows; 8 class-by-class reruns (98 min) did not get
    past them, so every test file that uses ParallelRunner is left out up front."""
    return sorted(str(p.relative_to(repo)).replace("\\", "/") for p in (repo / "tests").rglob("*.py")
                  if "ParallelRunner" in p.read_text(encoding="utf-8", errors="replace"))


PRE_IGNORE = {"kedro": multiprocessing_test_files}
# checkov's suite exceeds 60 min serially; it ships pytest-xdist in its dev packages. Under xdist a hung test only
# takes down its worker (reported as a failure) instead of the whole run.
# nilearn likewise (> 60 min serially; pytest-xdist is in its test group, it marks xdist-unsafe tests single_process).
PARALLEL = {"checkov": "-n 4", "nilearn": "-n 4"}


PLUGIN = '''"""Installed by real_baseline.py into the throw-away test venv (never into the repo): leave out the tests listed
in $SARMS_LEFT_OUT. "ignore <path>" lines skip a file at collection; other lines drop every test whose node id starts
with them, the same prefix rule as pytest's own --deselect."""
import os
from pathlib import Path


def _lines():
    f = os.environ.get("SARMS_LEFT_OUT")
    return [l.rstrip("\\n") for l in open(f, encoding="utf-8")] if f and os.path.exists(f) else []


def pytest_ignore_collect(collection_path, config):
    try:
        rel = Path(collection_path).resolve().relative_to(Path(config.rootpath).resolve()).as_posix()
    except ValueError:
        return None
    if any(l[7:] == rel for l in _lines() if l.startswith("ignore ")):
        return True
    return None


def pytest_collection_modifyitems(config, items):
    pre = tuple(l for l in _lines() if l and not l.startswith("ignore "))
    if not pre:
        return
    drop = [i for i in items if i.nodeid.startswith(pre)]
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = [i for i in items if not i.nodeid.startswith(pre)]
'''


def list_file_cmd(v, pre, rest, broken_files, fails):
    """Same leave-out list as inline --ignore/--deselect, but read from a file by a tiny plugin (sarms_left_out)."""
    site = v / "Lib" / "site-packages" if os.name == "nt" else next((v / "lib").glob("python*/site-packages"))
    (site / "sarms_left_out.py").write_text(PLUGIN, encoding="utf-8")
    lst = v / "left-out-list.txt"
    lst.write_text("\n".join([f"ignore {b}" for b in sorted(broken_files)] + sorted(fails)) + "\n", encoding="utf-8")
    env = f'set "SARMS_LEFT_OUT={lst}" && ' if os.name == "nt" else f'SARMS_LEFT_OUT="{lst}" '
    return f"{env}{pre}{rest} -p sarms_left_out"


def sh(cmd, cwd=None, timeout=3600):
    # Popen + tree kill: with shell=True on Windows, subprocess.run's timeout only kills cmd.exe and the pytest it
    # started keeps the pipes open, so the call never returns.
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", shell=isinstance(cmd, str))
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            p.kill()
        rest, _ = p.communicate()
        return None, (rest or "") + "\n[stopped: suite exceeded the time limit]\ntimeout"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("subjects", nargs="+")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    # merge with earlier results so single repos can be rerun
    old = {r["repo"]: r for r in csv.DictReader(open(a.out, encoding="utf-8"))} if Path(a.out).exists() else {}
    for name in a.subjects:
        repo = (Path("data/raw") / name).resolve()
        v = SCRATCH / name
        py = v / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        logdir = LOGS / name
        logdir.mkdir(parents=True, exist_ok=True)
        for f in logdir.glob("*.txt"):
            f.unlink()

        def keep(step, cmd, rc, out):
            (logdir / f"{step}.txt").write_text(f"$ {cmd}\n(cwd: {repo})\nexit code: {rc}\n\n{out}", encoding="utf-8")

        t0 = time.time()
        row = {"repo": name, "install": "ok", "detail": "", "baseline": "", "failed_at_head": 0, "hung": 0, "broken_files": 0,
               "pre_ignored": 0, "g3_at_head": "", "summary": "", "test_cmd": "", "seconds": 0, "logs": str(logdir)}
        sh(["uv", "venv", "-q", "--clear", "--python", PYTHON.get(name, "3.12"), str(v)])
        for k, step in enumerate(RECIPES[name], 1):
            args = step(repo) if callable(step) else [s.format(repo=repo) for s in step]
            cmd = ["uv", "pip", "install", "-q", "--python", str(py), *args, "pytest", "pytest-timeout"]
            rc, out = sh(cmd, cwd=repo)
            keep(f"0-install-{k}", " ".join(cmd), rc, out)
            if rc != 0:
                row["install"], row["detail"] = "failed", out.strip()[-300:].replace("\n", " ")
                break
        if row["install"] == "ok":
            src = "%CD%\\src;%CD%" if os.name == "nt" else "$PWD/src:$PWD"
            pre = f'set "PYTHONPATH={src}" && ' if os.name == "nt" else f'PYTHONPATH="{src}" '
            # xdist: some projects put -n in addopts, so keep the plugin loaded where installed and force -n 0
            has_xdist = sh([str(py), "-c", "import xdist"])[0] == 0
            serial = "-n 0" if has_xdist else "-p no:xdist"
            if name in PARALLEL and has_xdist:
                serial = PARALLEL[name]
            # coverage thresholds in addopts (wemake: --cov-fail-under=100) fail the run once tests are left out;
            # G3 judges tests, not coverage
            if sh([str(py), "-c", "import pytest_cov"])[0] == 0:
                serial += " --no-cov"
            # likewise a warnings budget (nilearn: --max-warnings=650 in addopts; 4 workers emit more): later value wins
            # (--max-warnings is a pytest >= 9 core option; only override it where the repo's own config sets it)
            cfgs = [repo / c for c in ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini") if (repo / c).exists()]
            if any("max-warnings" in c.read_text(encoding="utf-8", errors="replace") for c in cfgs):
                serial += " --max-warnings=1000000"
            base = f'{pre}"{py}" -m pytest -q -p no:cacheprovider -p no:randomly {serial} --timeout={TEST_TIMEOUT}'
            pre_ignored = PRE_IGNORE[name](repo) if name in PRE_IGNORE else []
            row["pre_ignored"] = len(pre_ignored)
            base += "".join(f' --ignore "{p}"' for p in pre_ignored)
            # On Windows pytest-timeout can only use its thread method, which ends the WHOLE run when one test hangs.
            # So run verbosely, take the test that was running when the banner appeared, deselect it and run again.
            # Node ids of parametrized tests can hold spaces/newlines; --deselect matches by prefix, so exclude the
            # whole test function (the id up to "["). Files that fail to import are --ignore'd instead.
            func = lambda nid: nid.split("[", 1)[0]
            hung = []
            for t in range(1, 9):
                desel = "".join(f' --deselect "{h}"' for h in hung)
                cmd = base.replace(" -q ", " ") + " -v -rfE --continue-on-collection-errors" + desel  # -q would cancel -v
                rc, out = sh(cmd, cwd=repo, timeout=3600)
                keep(f"1-baseline-try{t}", cmd, rc, out)
                if rc is None or "+ Timeout +" not in out or name in PARALLEL:  # xdist reports a hung test as failed
                    break
                before = out.split("+ Timeout +")[0].rstrip("+ \n").splitlines()
                last = next((l for l in reversed(before) if "::" in l), None)
                if not last:
                    break
                h = func(re.sub(r"\s+(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b.*$", "", last).strip())
                # a hang is usually a fixture/runner shared by the whole class (e.g. kedro's ParallelRunner cases
                # on Windows), so exclude the class rather than one function per 20-minute rerun
                parts = h.split("::")
                if len(parts) > 2:
                    h = "::".join(parts[:2])
                if h in hung:
                    break
                hung.append(h)
                print(f"  {name}: {h} hung (>{TEST_TIMEOUT} s), deselecting and rerunning", flush=True)
            bad = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", out, re.M))
            broken_files = {b for b in bad if "::" not in b}
            fails = {func(b) for b in bad if "::" in b} | set(hung)
            tail = [l for l in out.strip().splitlines() if l.strip()]
            row["summary"] = (tail[-1] if tail else "")[:200]
            collected = re.search(r"\d+ passed", row["summary"]) is not None
            row["baseline"] = "timeout" if rc is None else ("pass" if rc == 0 else ("pass-with-known-failures" if collected else f"cannot run ({rc})"))
            # the command G3 will use must itself pass at HEAD, otherwise every fix would be rejected for nothing.
            # Tests that fail only in this second, quiet run (order-dependent or flaky) are left out as well; 3 tries.
            if collected:
                for t in range(1, 4):
                    row["test_cmd"] = (base + "".join(f' --ignore "{b}"' for b in sorted(broken_files))
                                       + "".join(f' --deselect "{f}"' for f in sorted(fails)))
                    if len(row["test_cmd"]) > 8000:  # Windows caps a command line at 32,767 characters
                        row["test_cmd"] = list_file_cmd(v, pre, base.split(f'{pre}', 1)[1], broken_files, fails)
                    rc2, out2 = sh(row["test_cmd"] + " -rfE", cwd=repo, timeout=3600)
                    keep(f"2-g3-command-at-HEAD-try{t}", row["test_cmd"] + " -rfE", rc2, out2)
                    row["g3_at_head"] = "pass" if rc2 == 0 else f"fail ({rc2})"
                    t2 = [l for l in out2.strip().splitlines() if l.strip()]
                    row["detail"] = "" if rc2 == 0 else (t2[-1] if t2 else "")[:300]
                    more = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", out2, re.M))
                    new_files = {b for b in more if "::" not in b} - broken_files
                    new_fails = {func(b) for b in more if "::" in b} - fails
                    if rc2 == 0 or not (new_files or new_fails):
                        break
                    broken_files |= new_files
                    fails |= new_fails
            (v / "baseline-failures.txt").write_text("\n".join(sorted(broken_files) + sorted(fails)), encoding="utf-8")
            (logdir / "left-out.txt").write_text(
                "files left out up front (multiprocessing, Windows):\n" + "\n".join(pre_ignored)
                + "\n\nfiles that fail to import:\n" + "\n".join(sorted(broken_files))
                + "\n\ntests (functions/classes) that fail or hang at HEAD:\n" + "\n".join(sorted(fails)), encoding="utf-8")
            row["hung"], row["broken_files"], row["failed_at_head"] = len(hung), len(broken_files), len(fails)
        row["seconds"] = round(time.time() - t0)
        print({k: row[k] for k in ("repo", "install", "baseline", "failed_at_head", "hung", "broken_files", "pre_ignored", "g3_at_head", "summary", "seconds")}, flush=True)
        old[name] = row
        keys = list(row)
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore", restval="")
            w.writeheader()
            w.writerows(old.values())


if __name__ == "__main__":
    main()
