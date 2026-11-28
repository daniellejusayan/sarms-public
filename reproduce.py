"""Reproduce the results of the SARMS paper and see the system work.

Run from the repository root, after `uv sync --all-groups`:

    uv run python reproduce.py check              # minutes, offline: rebuild every table and number from the shipped results
    uv run python reproduce.py demo               # minutes, offline: the whole loop on a tiny repository, step by step
    uv run python reproduce.py subject usethis-python   # one field-run subject at its pinned commit, compared with the paper
    uv run python reproduce.py field              # hours: every field-run subject (RQ1), compared row by row

Every command prints its result and writes a Markdown report under results/. Nothing here needs an API key; a
language model is only used by the optional experiment scripts in experiments/ (see experiments/README.md).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXP = ROOT / "experiments"
RESULTS = ROOT / "results"
RAW = ROOT / "data" / "raw"
# Author e-mails are pseudonymised with a salt (docs/ethics.md). Any value works for reproduction: the salt changes
# only the pseudonyms, never a count. The team's own salt is private and not needed.
os.environ.setdefault("RMS_SALT", "public-reproduction-salt")

GREEN, RED, BOLD, END = ("\033[32m", "\033[31m", "\033[1m", "\033[0m") if sys.stdout.isatty() else ("", "", "", "")


def ok(flag):
    return f"{GREEN}MATCH{END}" if flag else f"{RED}DIFFERS{END}"


def header(title):
    print(f"\n{BOLD}{'=' * 78}\n {title}\n{'=' * 78}{END}")


def write_report(name, lines):
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport written to {path.relative_to(ROOT)}")
    return path


def macros(path):
    return dict(re.findall(r"\\newcommand\{\\(\w+)\}\{([^}]*)\}", path.read_text(encoding="utf-8")))


# --------------------------------------------------------------------------------------------------------- check
LABELS = {  # the numbers the paper reports, with what they mean
    "nRepos": "RQ1 repositories attempted", "nOk": "RQ1 runs completed unattended", "nCommits": "RQ1 commits analysed",
    "nVerified": "RQ1 independent certificate check passed", "nCertRepos": "RQ1 repositories with certified rules",
    "nCertified": "RQ1 certified rules", "nWritten": "RQ1 written rules compiled", "nViol": "RQ1 violations at head",
    "nEnf": "RQ1 direct, fixable violations", "nSilentRepos": "RQ1 repositories with no violation",
    "nRealFix": "RQ1 real violations drafted (7B model)", "nRealAccepted": "RQ1 real drafts accepted",
    "nPlants": "RQ2 planted violations", "nDetected": "RQ2 planted violations detected",
    "nControls": "RQ2 clean controls", "nSilentControls": "RQ2 controls left alone",
    "nGateRun": "RQ2 drafts through the full gate", "nGateAccept": "RQ2 fixes accepted by the gate",
    "nGateStopGzero": "RQ2 refused at G0", "nGateStopGtwo": "RQ2 refused at G2", "nGateStopGthree": "RQ2 refused at G3",
}


def recorded_rq3_rq4():
    """Numbers in the paper that come from the shipped reports rather than the batch CSVs."""
    out = []
    ax = (ROOT / "reports" / "axiom-study.md").read_text(encoding="utf-8")
    m = re.search(r"\| adopted \| (\d+) \| \d+ \((\d+)%\) \| \d+ \(([\d.]+)%\) \|", ax)
    out.append(("RQ3 loosely adopted rules / written share / contradicted", "2720 / 27% / 5.1%",
                f"{m.group(1)} / {m.group(2)}% / {m.group(3)}%" if m else "?", "reports/axiom-study.md"))
    m = re.search(r"\| certified \| (\d+) \| \d+ \((\d+)%\) \| (\d+) \(([\d.]+)%\) \|", ax)
    out.append(("RQ3 certified rules / written share / contradicted", "224 / 51% / 2 (0.9%)",
                f"{m.group(1)} / {m.group(2)}% / {m.group(3)} ({m.group(4)}%)" if m else "?", "reports/axiom-study.md"))
    held = ax.split("held-out repositories")[1] if "held-out repositories" in ax else ""
    m = re.search(r"\| certified \| (\d+) \| \d+ \((\d+)%\) \| (\d+) ", held)
    out.append(("RQ3 held-out certified rules / written share / contradicted", "24 / 62% / 0",
                f"{m.group(1)} / {m.group(2)}% / {m.group(3)}" if m else "?", "reports/axiom-study.md"))
    ds = (EXP / "dst-evidence.md").read_text(encoding="utf-8")
    m = re.search(r"\| all \| unused \| (\d+) \| (\d+) \| [\d.]+ \| ([\d.]+) \|", ds)
    out.append(("RQ4 deletions: test passed / static pass, 95% lower bound", "59/59, 0.94",
                f"{m.group(2)}/{m.group(1)}, {float(m.group(3)):.2f}" if m else "?", "experiments/dst-evidence.md"))
    m = re.search(r"\| all \| helper \| (\d+) \| (\d+) \| [\d.]+ \| ([\d.]+) \|", ds)
    out.append(("RQ4 moves: test passed / static pass, 95% lower bound", "10/14, 0.45",
                f"{m.group(2)}/{m.group(1)}, {float(m.group(3)):.2f}" if m else "?", "experiments/dst-evidence.md"))
    return out


def repaired_gate_claim():
    """The paper's Threats section: re-running 104 plant-drafter cases with the repaired gate accepted 6 more correct
    fixes, lost none, and cut the gate's median time from 11.8 to 6.7 s (reuse off -> on)."""
    b = EXP / "bench-safer-fixes"
    if not (b / "full" / "bench.csv").exists():
        return []
    import statistics  # noqa: PLC0415
    full = list(csv.DictReader(open(b / "full" / "bench.csv", encoding="utf-8")))
    rerun = list(csv.DictReader(open(b / "g8-rerun" / "bench.csv", encoding="utf-8")))
    redo = {r["repo"] for r in rerun}
    rows = [r for r in full if r["repo"] not in redo] + rerun
    pair = {}
    for r in rows:
        pair.setdefault((r["repo"], r["n"], r["drafter"]), {})[r["mode"]] = r
    old = {(r["repo"], r["n"], r["drafter"]): r for r in csv.DictReader(open(EXP / "fi-full-gate.csv", encoding="utf-8"))}
    gained = lost = 0
    for k, v in pair.items():
        o_acc = k in old and old[k]["verdict"] == "accept"
        n_acc = v["on"]["verdict"] == "accept"
        gained += (not o_acc) and n_acc
        lost += o_acc and not n_acc
    med = {m: statistics.median(float(r["gate_s"]) for r in rows if r["mode"] == m and float(r["gate_s"]) > 0) for m in ("off", "on")}
    return [("plant-drafter cases re-run", "104", str(len(pair))),
            ("more correct fixes accepted than the measured gate", "6", str(gained)),
            ("fixes accepted before and now refused", "0", str(lost)),
            ("gate median seconds, reuse off -> on", "11.8 -> 6.7", f"{med['off']:.1f} -> {med['on']:.1f}")]


def cmd_check(_a):
    header("CHECK: rebuild the paper's tables and numbers from the shipped raw results")
    gen = RESULTS / "generated"
    env = {**os.environ, "SARMS_TABLES_OUT": str(gen)}
    subprocess.run([sys.executable, str(EXP / "make_tables.py")], check=True, env=env, capture_output=True, text=True)
    expected, got = macros(EXP / "expected" / "numbers.tex"), macros(gen / "numbers.tex")
    lines = ["# Reproduction check", "", "Rebuilt from the raw results in experiments/ and compared with the numbers printed in the paper.", "",
             "| quantity | paper | rebuilt | |", "| --- | --- | --- | --- |"]
    print(f"\n  {'quantity':52} {'paper':>9} {'rebuilt':>9}")
    allok = True
    for k, label in LABELS.items():
        e, g = expected.get(k, "?"), got.get(k, "?")
        allok &= e == g
        print(f"  {label:52} {e:>9} {g:>9}   {ok(e == g)}")
        lines.append(f"| {label} | {e} | {g} | {'match' if e == g else 'DIFFERS'} |")
    rest = [k for k in expected if k not in LABELS]
    same = sum(expected[k] == got.get(k) for k in rest)
    allok &= same == len(rest)
    print(f"  ...and {same} of {len(rest)} further table macros identical")
    tables = []
    for t in ("field", "fi", "real"):
        same_t = (gen / f"{t}.tex").read_text(encoding="utf-8") == (EXP / "expected" / f"{t}.tex").read_text(encoding="utf-8")
        allok &= same_t
        tables.append((t, same_t))
        print(f"  Table {t + '.tex':48} {'':>9} {'':>9}   {ok(same_t)}")
    lines += ["", f"Further table macros identical: {same} of {len(rest)}.", ""]
    lines += [f"- Table `{t}.tex`: {'identical' if s else 'DIFFERS'}" for t, s in tables]
    print(f"\n  {BOLD}Numbers taken from the shipped reports (RQ3 rules, RQ4 evidence){END}")
    lines += ["", "## Numbers from the shipped reports", "", "| quantity | paper | report | source |", "| --- | --- | --- | --- |"]
    for label, paper, rep, src in recorded_rq3_rq4():
        same_r = paper.replace(" ", "") == rep.replace(" ", "")
        allok &= same_r
        print(f"  {label:60} paper {paper:>16}  report {rep:>16}   {ok(same_r)}")
        lines.append(f"| {label} | {paper} | {rep} | {src} |")
    rep = repaired_gate_claim()
    if rep:
        print(f"\n  {BOLD}The repaired gate (Threats to Validity), from experiments/bench-safer-fixes{END}")
        lines += ["", "## The repaired gate", "", "| quantity | paper | rebuilt |", "| --- | --- | --- |"]
        for label, paper, got in rep:
            same_g = paper == got
            allok &= same_g
            print(f"  {label:60} paper {paper:>16}  rebuilt {got:>16}   {ok(same_g)}")
            lines.append(f"| {label} | {paper} | {got} |")
    verdict = "ALL NUMBERS MATCH THE PAPER" if allok else "SOME NUMBERS DIFFER (see the report)"
    print(f"\n  {BOLD}{verdict}{END}")
    lines += ["", f"**{verdict}**"]
    write_report("check.md", lines)
    return 0 if allok else 1


# ---------------------------------------------------------------------------------------------------------- demo
CONFIG = """[importlinter]
root_package = app

[importlinter:contract:ui-db]
name = UI must not import the database layer
type = forbidden
source_modules = app.ui
forbidden_modules = app.db
allow_indirect_imports = True
"""


def git(repo, *args, author="Dev A"):
    return subprocess.run(["git", "-C", str(repo), "-c", f"user.name={author}", "-c", "user.email=dev@example.invalid", *args],
                          check=True, capture_output=True, text=True).stdout


def push(repo, message, files):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD").strip()


def cmd_demo(_a):
    from sarms import product  # noqa: PLC0415

    work = Path(tempfile.mkdtemp(prefix="sarms-demo-"))
    repo, out = work / "shop", work / "rms"
    header("DEMO 1/4  A tiny project with one architecture rule: the UI must not import the database layer")
    push_files = {".importlinter": CONFIG, "app/__init__.py": "", "app/db.py": "def connect():\n    return 'db'\n",
                  "app/service.py": "from app.db import connect\n\n\ndef run():\n    return connect()\n",
                  "app/ui.py": "import os\n\n\ndef show():\n    return os.getcwd()\n",
                  "tests/test_app.py": "from app.service import run\nfrom app.ui import show\n\n\ndef test_run():\n    assert run() == 'db'\n\n\ndef test_show():\n    assert show()\n"}
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    push(repo, "baseline", push_files)
    for i in range(5):
        push(repo, f"work {i}", {"app/service.py": f"from app.db import connect\n\n\ndef run():\n    return connect()  # {i}\n"})
    print(f"  repository: {repo}\n  history: 6 commits; tests: 2; rule: app.ui must not import app.db")

    header("DEMO 2/4  A developer pushes code that breaks the rule (an import of the database layer from the UI)")
    bad = push(repo, "feature: ui shortcut", {"app/ui.py": "import os\nfrom app.db import connect  # noqa: F401\n\n\ndef show():\n    return os.getcwd()\n"})
    print(f"  pushed {bad[:12]}: app/ui.py now contains `from app.db import connect`")

    header("DEMO 3/4  SARMS runs after the push: mine -> certify -> Differ -> draft -> gate G0-G8 -> kernel")
    log = []
    # a plain command: the measured version's G3 splits the command on spaces (defect F3, fixed in paper-repaired)
    report = product.run(repo, out, template=True, every=1, tests="python -m pytest -q -p no:cacheprovider",
                         log=lambda s: (log.append(str(s)), print("  " + str(s))))

    header("DEMO 4/4  The result")
    o = report["outcomes"][0] if report["outcomes"] else {}
    fixes = git(repo, "log", "--format=%h %an: %s", "main..sarms/fixes") if o.get("outcome") == "applied" else ""
    rows = [("violations found", report["violations"]), ("fixable", report["enforceable"]),
            ("outcome", o.get("outcome", "none")), ("fix commit (author)", fixes.strip() or "-"),
            ("developer's branch touched?", "no" if git(repo, "rev-parse", "main").strip() == bad else "YES")]
    for k, v in rows:
        print(f"  {k:30} {v}")
    dec = sorted((out / "decisions").glob("*.json"))
    if dec:
        rec = json.loads(dec[-1].read_text())
        gate = " ".join(f"{ln['line']}:{'pass' if ln.get('pass') else ('n/e' if ln.get('pass') is None else 'FAIL')}" for ln in rec.get("gate", []))
        print(f"  {'gate (decision record)':30} {rec.get('verdict')}  [{gate}]")
    print("\n  Undo it any time with:  git revert <fix commit>   (SARMS then demotes the rule and never re-drafts it)")
    lines = ["# Demo run", "", f"Repository: `{repo}`", ""] + [f"- **{k}**: {v}" for k, v in rows] + ["", "## Log", "", "```", *log, "```"]
    write_report("demo.md", lines)
    good = report["violations"] == 1 and o.get("outcome") == "applied"
    print(f"\n  {BOLD}{'DEMO PASSED: the violation was detected, fixed, verified and committed separately' if good else 'DEMO DID NOT PRODUCE THE EXPECTED FIX'}{END}")
    return 0 if good else 1


# ------------------------------------------------------------------------------------------------ subject / field
FIELDS = ["written_rules", "certified_rules", "verified", "violations", "enforceable"]


def subjects():
    return list(csv.DictReader(open(EXP / "subjects.csv", encoding="utf-8")))


def pinned_clone(s):
    d = RAW / s["name"]
    if not (d / ".git").exists():
        RAW.mkdir(parents=True, exist_ok=True)
        print(f"  cloning {s['url']} ...")
        subprocess.run(["git", "clone", "-q", s["url"], str(d)], check=True)
    have = subprocess.run(["git", "-C", str(d), "cat-file", "-e", s["commit"] + "^{commit}"], capture_output=True).returncode == 0
    if not have:
        subprocess.run(["git", "-C", str(d), "fetch", "-q", "origin"], check=True)
    subprocess.run(["git", "-C", str(d), "checkout", "-q", "-f", "-B", "sarms-pinned", s["commit"]], check=True)
    return d


def run_subject(s, timeout):
    t0 = time.time()
    row = {"name": s["name"], "paper_status": s["paper_status"]}
    try:
        d = pinned_clone(s)
        rms = ROOT / "data" / s["name"] / "rms"
        if rms.exists():
            shutil.rmtree(rms, ignore_errors=True)  # a clean run: the loop skips mining when a ledger exists
        cmd = ["uv", "run", "--no-sync", "sarms", "run", str(d), "--template", "--every", s["every"] or "25"]
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        rms.mkdir(parents=True, exist_ok=True)
        (rms / "reproduce.log").write_text(p.stdout + "\n--- stderr ---\n" + p.stderr, encoding="utf-8")
        rj = rms / "run.json"
        if p.returncode != 0 or not rj.exists():
            tail = (p.stderr or p.stdout).strip().splitlines()[-1:]
            row.update(status="run_failed", note=(tail[0] if tail else "")[:160])
        else:
            r = json.loads(rj.read_text())
            row.update(status="ok", head=r["head"][:12], written_rules=r["rules"]["written"], certified_rules=r["rules"]["certified"],
                       verified=r["rules"]["verified"], violations=r["violations"], enforceable=r["enforceable"])
    except subprocess.TimeoutExpired:
        row.update(status="timeout")
    except Exception as e:  # noqa: BLE001
        row.update(status="error", note=f"{type(e).__name__}: {e}"[:160])
    row["seconds"] = round(time.time() - t0)
    return row


def paper_row(name):
    rank = {"ok": 0, "run_failed": 1, "timeout": 2, "error": 3}
    best = None
    for f in sorted(EXP.glob("product-batch*.csv")):
        for r in csv.DictReader(open(f, encoding="utf-8")):
            if r["repo"].rstrip("/").removesuffix(".git").split("/")[-1] == name and (
                    best is None or rank.get(r["status"], 9) < rank.get(best["status"], 9)):
                best = r
    return best or {}


def compare(row):
    ref = paper_row(row["name"])
    if row.get("status") != "ok" or ref.get("status") != "ok":
        same = row.get("status") == ref.get("status")
        return same, [("status", ref.get("status", "?"), row.get("status", "?"), same)]
    checks = [(f, str(ref.get(f, "")), str(row.get(f, "")), str(ref.get(f, "")) == str(row.get(f, ""))) for f in FIELDS]
    checks.insert(0, ("commit", ref.get("head", ""), row.get("head", ""), ref.get("head", "") == row.get("head", "")))
    return all(c[3] for c in checks), checks


def cmd_subject(a):
    s = next((x for x in subjects() if x["name"] == a.name), None)
    if not s:
        sys.exit(f"unknown subject {a.name!r}; choose one of: {', '.join(x['name'] for x in subjects())}")
    header(f"SUBJECT {s['name']}: the field-run loop at the pinned commit {s['commit'][:12]}, compared with the paper")
    row = run_subject(s, a.timeout)
    same, checks = compare(row)
    for f, ref, got, eq in checks:
        print(f"  {f:18} paper {ref:>14}   now {got:>14}   {ok(eq)}")
    print(f"  ({row['seconds']} s; full log in data/{s['name']}/rms/reproduce.log)")
    write_report(f"subject-{s['name']}.md", [f"# Subject {s['name']}", "", "| field | paper | now | |", "| --- | --- | --- | --- |"]
                 + [f"| {f} | {r} | {g} | {'match' if e else 'DIFFERS'} |" for f, r, g, e in checks])
    return 0 if same else 1


def cmd_field(a):
    todo = [s for s in subjects() if not a.only_ok or s["paper_status"] == "ok"]
    header(f"FIELD RUN (RQ1): {len(todo)} subjects at their pinned commits; this takes hours")
    out_csv = RESULTS / "field-rerun.csv"
    RESULTS.mkdir(exist_ok=True)
    rows, lines = [], ["# Field run reproduction (RQ1)", "", "| subject | paper | now | match |", "| --- | --- | --- | --- |"]
    for i, s in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] {s['name']} ...", flush=True)
        row = run_subject(s, a.timeout)
        same, checks = compare(row)
        rows.append(row)
        ref = paper_row(s["name"])
        summ = lambda r: f"{r.get('status')} {r.get('violations', '')}/{r.get('enforceable', '')} viol." if r.get("status") == "ok" else r.get("status", "?")  # noqa: E731
        print(f"  paper: {summ(ref):24} now: {summ(row):24} {ok(same)}  ({row['seconds']} s)")
        lines.append(f"| {s['name']} | {summ(ref)} | {summ(row)} | {'yes' if same else 'NO'} |")
        with open(out_csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=sorted({k for r in rows for k in r}))
            w.writeheader()
            w.writerows(rows)
    n = sum(compare(r)[0] for r in rows)
    print(f"\n  {BOLD}{n} of {len(rows)} subjects match the paper{END}  (raw rows: {out_csv.relative_to(ROOT)})")
    lines += ["", f"**{n} of {len(rows)} subjects match the paper.**"]
    write_report("field.md", lines)
    return 0 if n == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="rebuild every table and number from the shipped results (minutes, offline)")
    sub.add_parser("demo", help="the whole loop on a tiny repository (minutes, offline)")
    p = sub.add_parser("subject", help="one field-run subject at its pinned commit")
    p.add_argument("name")
    p.add_argument("--timeout", type=int, default=7200)
    p = sub.add_parser("field", help="every field-run subject (hours)")
    p.add_argument("--only-ok", action="store_true", help="only the 29 subjects whose run completed in the paper")
    p.add_argument("--timeout", type=int, default=7200)
    a = ap.parse_args()
    sys.exit({"check": cmd_check, "demo": cmd_demo, "subject": cmd_subject, "field": cmd_field}[a.cmd](a))


if __name__ == "__main__":
    main()
