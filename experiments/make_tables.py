"""Merge the batch CSVs and write LaTeX tables + number macros for the paper.

    python experiments/make_tables.py          # -> experiments/generated/{field.tex, fi.tex, real.tex, numbers.tex}, experiments/summary.md

Pure standard library. A repository run by both workers keeps its best row (ok > run_failed > timeout/error).
"""
from __future__ import annotations

import csv
from collections import defaultdict
import os
from pathlib import Path

HERE = Path(__file__).parent
GEN = Path(os.environ.get("SARMS_TABLES_OUT", HERE / "generated"))
RANK = {"ok": 0, "run_failed": 1, "timeout": 2, "error": 3}


def short(url):
    return url.rstrip("/").removesuffix(".git").split("github.com/")[-1]


def tex(s):
    return str(s).replace("_", r"\_").replace("&", r"\&").replace("%", r"\%")


def field_rows():
    best = {}
    for f in sorted(HERE.glob("product-batch*.csv")):
        for r in csv.DictReader(open(f, encoding="utf-8")):
            if "Repository not found" in (r.get("note") or ""):
                continue  # a mistyped URL is not a subject
            k = short(r["repo"])
            if k not in best or RANK.get(r["status"], 9) < RANK.get(best[k]["status"], 9):
                best[k] = r
    order = []
    for f in ("repos.csv", "repos-c.csv", "repos-d.csv"):
        if (HERE / f).exists():
            order += [short(r["Repository"]) for r in csv.DictReader(open(HERE / f, encoding="utf-8"))]
    order += sorted(k for k in best if k not in order)
    return [(k, best[k]) for k in dict.fromkeys(order) if k in best]


def fi_rows():
    f = HERE / "fi-batch.csv"
    by = defaultdict(list)
    if f.exists():
        for r in csv.DictReader(open(f, encoding="utf-8")):
            by[r["repo"]].append(r)
    return by


def i(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


ENV_SUBJECTS = {"faststream", "gt4py", "kopf", "MSS", "nilearn"}
QWEN = "ollama:qwen2.5-coder:latest"


def load(name):
    p = HERE / name
    return list(csv.DictReader(open(p, encoding="utf-8"))) if p.exists() else []


def llm_tables():
    """Fault injection with planted tests and a real model (llm-fi-*.csv, fi-test-precheck.csv, fi-full-gate.csv) and
    the real violations (real-baseline.csv, real-fix.csv) -> fi.tex, real.tex and number macros."""
    import re
    with_t = {(r["repo"], r["n"]): r for r in load("llm-fi-batch.csv")}
    no_t = {(r["repo"], r["n"]): r for r in load("llm-fi-notests.csv")}
    pre = {(r["repo"], r["n"]): r for r in load("fi-test-precheck.csv")}
    gate = load("fi-full-gate.csv")
    plants, ctrl = [], []
    for key, r in with_t.items():
        env = r["repo"] in ENV_SUBJECTS or (r["repo"] == "abis-mapping" and r["n"] in ("3", "4"))
        if r["kind"] == "control":
            ctrl.append(r)
            continue
        if env and key in no_t:
            r = {**no_t[key], "tests": "unavailable"}
        p = pre.get(key, {})
        r["testmode"] = ("valid" if p.get("planted_test_at_plant") == "pass" else "breaks") if (r["tests"] == "on" and not env) else "none"
        plants.append(r)
    acc = defaultdict(int)
    for g in gate:
        if g["verdict"] == "accept":
            acc[(g["kind"], g["drafter"])] += 1
    passes = lambda rs, col: sum(str(r.get(col, "")).startswith("draft_passes") for r in rs)
    rows = [r"\begin{tabular}{@{}lrrrrrr@{}}", r"\toprule",
            r" & & & \multicolumn{2}{c}{Draft stage} & & Full gate \\ \cmidrule(lr){4-5}",
            r"Kind & Plants & Det. & Tmpl. & Qwen & Oracle & accepts \\", r"\midrule"]
    tot = defaultdict(int)
    for kind in ("unused", "helper", "constant"):
        rs = [r for r in plants if r["kind"] == kind]
        orc = [r for r in rs if r.get("oracle") not in ("", "n/a")]
        a = acc[(kind, "template")] + acc[(kind, "qwen")] + acc[(kind, "oracle")]
        rows.append(f"{kind} & {len(rs)} & {sum(r['detected'] == 'True' for r in rs)} & {passes(rs, 'template')} & {passes(rs, QWEN)} & "
                    f"{passes(orc, 'oracle')}/{len(orc)} & {a} \\\\")
        for k, v in (("p", len(rs)), ("d", sum(r['detected'] == 'True' for r in rs)), ("t", passes(rs, "template")),
                     ("q", passes(rs, QWEN)), ("o", passes(orc, "oracle")), ("on", len(orc)), ("a", a)):
            tot[k] += v
    rows += [r"\midrule", f"Total & {tot['p']} & {tot['d']} & {tot['t']} & {tot['q']} & {tot['o']}/{tot['on']} & {tot['a']} \\\\",
             r"\bottomrule", r"\end{tabular}"]
    (GEN / "fi.tex").write_text("\n".join(rows) + "\n", encoding="utf-8")
    n = {"nPlants": tot["p"], "nDetected": tot["d"], "nControls": len(ctrl),
         "nSilentControls": sum(r["template"] == "silent" for r in ctrl),
         "nCtrlFlagged": sum("FALSE" in r["template"] for r in ctrl),
         "nFiRepos": len({r["repo"] for r in plants}),
         "nTemplatePass": tot["t"], "nQwenPass": tot["q"], "nOraclePass": tot["o"], "nOracleRun": tot["on"],
         "nTestValid": sum(r["testmode"] == "valid" for r in plants), "nTestBreaks": sum(r["testmode"] == "breaks" for r in plants),
         "nTestNone": sum(r["testmode"] == "none" for r in plants),
         "nGateRun": len(gate), "nGateAccept": sum(g["verdict"] == "accept" for g in gate),
         "nGateAcceptTested": sum(g["verdict"] == "accept" and g["tests"] != "none" for g in gate),
         "nGateRunTested": sum(g["tests"] != "none" for g in gate),
         "nGateStopGzero": sum(g["stopped_at"] == "G0" for g in gate),
         "nGateStopGthree": sum(g["stopped_at"] == "G3" for g in gate),
         "nGateStopGtwo": sum(g["stopped_at"] == "G2" for g in gate),
         "nGateStopOther": sum(g["verdict"] != "accept" and g["stopped_at"] not in ("G0", "G2", "G3") for g in gate)}
    for d in ("template", "qwen", "oracle"):
        n[f"nGateAccept{d.capitalize()}"] = sum(g["verdict"] == "accept" and g["drafter"] == d for g in gate)
        n[f"nGateRun{d.capitalize()}"] = sum(g["drafter"] == d for g in gate)

    base = {r["repo"]: r for r in load("real-baseline.csv")}
    fix = load("real-fix.csv")
    repos = sorted({r["repo"] for r in fix}, key=lambda x: x.lower())
    rt = [r"\begin{tabular}{@{}lrrrr@{}}", r"\toprule",
          r"Repository & Fixable & Tests passing & Left out & Accepted \\", r"\midrule"]
    usable = 0
    for repo in repos:
        b = base.get(repo, {})
        m = re.search(r"(\d+) passed", b.get("summary", ""))
        ok = b.get("g3_at_head") == "pass"
        usable += ok
        rs = [r for r in fix if r["repo"] == repo]
        left = int(b.get("failed_at_head") or 0) + int(b.get("broken_files") or 0) + int(b.get("pre_ignored") or 0) + int(b.get("hung") or 0)
        rt.append(f"{tex(repo)} & {len(rs)} & {f'{int(m.group(1)):,}' if (m and ok) else 'n/a'} & {left if ok else '--'} & "
                  f"{sum(r['outcome'] in ('dry_run', 'applied') for r in rs)}/{len(rs)} \\\\")
    rt += [r"\midrule", f"Total ({len(repos)}) & {len(fix)} & & & {sum(r['outcome'] in ('dry_run', 'applied') for r in fix)}/{len(fix)} \\\\",
           r"\bottomrule", r"\end{tabular}"]
    (GEN / "real.tex").write_text("\n".join(rt) + "\n", encoding="utf-8")
    n.update({"nRealFix": len(fix), "nRealAccepted": sum(r["outcome"] in ("dry_run", "applied") for r in fix),
              "nRealTestsOn": sum(r["tests"] == "on" for r in fix), "nRealRepos": len(repos), "nRealUsableSuites": usable})
    return n


def main():
    GEN.mkdir(parents=True, exist_ok=True)
    rows = field_rows()
    ok = [(k, r) for k, r in rows if r["status"] == "ok"]
    lines = [r"\begin{tabular}{@{}lrrrrrr@{}}", r"\toprule",
             r"Repository & Commits & Written & Certified & Viol. & Fix. & Time (s) \\", r"\midrule"]
    for k, r in ok:
        name = tex(k.split("/")[-1])
        lines.append(f"{name} & {i(r['commits']):,} & {i(r['written_rules']):,} & {i(r['certified_rules'])} & "
                     f"{i(r['violations'])} & {i(r['enforceable'])} & {i(r['seconds']):,} \\\\")
    lines += [r"\midrule",
              f"Total ({len(ok)}) & {sum(i(r['commits']) for _, r in ok):,} & {sum(i(r['written_rules']) for _, r in ok):,} & "
              f"{sum(i(r['certified_rules']) for _, r in ok)} & {sum(i(r['violations']) for _, r in ok)} & "
              f"{sum(i(r['enforceable']) for _, r in ok)} & \\\\", r"\bottomrule", r"\end{tabular}"]
    (GEN / "field.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
    failed = [tex(k.split("/")[-1]) for k, r in rows if r["status"] != "ok"]
    failed_list = ", ".join(failed) or "none"

    fi = fi_rows()
    fl = [r"\begin{tabular}{@{}lccccc@{}}", r"\toprule",
          r"Repository & Detected & Ctrl. silent & Template & Oracle & Ctrl. flagged \\", r"\midrule"]
    tot = defaultdict(int)
    fi_skipped = []
    for repo, rs in sorted(fi.items()):
        good = [r for r in rs if r["status"] == "ok"]
        if not good:
            if rs[0]["status"] == "plant_failed":
                fi_skipped.append(tex(repo))  # no forbidden rule that the harness can plant against
            continue
        plants = [r for r in good if r["kind"] != "control"]
        ctrl = [r for r in good if r["kind"] == "control"]
        det = sum(r["detected"] == "True" for r in plants)
        silent = sum(r["template"] == "silent" for r in ctrl)
        tp = sum(r["template"].startswith("draft_passes") for r in plants)
        oc = [r for r in plants if r["oracle"] not in ("", "n/a")]
        op = sum(r["oracle"].startswith("draft_passes") for r in oc)
        false = sum("FALSE" in (r["template"] + r["oracle"]) for r in ctrl)
        for key, v in (("repos", 1), ("plants", len(plants)), ("det", det), ("ctrl", len(ctrl)), ("silent", silent),
                       ("tp", tp), ("oc", len(oc)), ("op", op), ("false", false)):
            tot[key] += v
        fl.append(f"{tex(repo)} & {det}/{len(plants)} & {silent}/{len(ctrl)} & {tp}/{len(plants)} & {op}/{len(oc)} & {false} \\\\")
    fl += [r"\midrule",
           f"Total ({tot['repos']}) & {tot['det']}/{tot['plants']} & {tot['silent']}/{tot['ctrl']} & {tot['tp']}/{tot['plants']} & "
           f"{tot['op']}/{tot['oc']} & {tot['false']} \\\\", r"\bottomrule", r"\end{tabular}"]
    (GEN / "fi.tex").write_text("\n".join(fl) + "\n", encoding="utf-8")

    n = {
        "nRepos": len(rows), "nOk": len(ok),
        "nCommits": f"{sum(i(r['commits']) for _, r in ok):,}",
        "nWritten": f"{sum(i(r['written_rules']) for _, r in ok):,}",
        "nCertified": sum(i(r["certified_rules"]) for _, r in ok),
        "nCertRepos": sum(i(r["certified_rules"]) > 0 for _, r in ok),
        "nVerified": sum(r["verified"] == "True" for _, r in ok),
        "nViol": sum(i(r["violations"]) for _, r in ok),
        "nViolRepos": sum(i(r["violations"]) > 0 for _, r in ok),
        "nEnf": sum(i(r["enforceable"]) for _, r in ok),
        "nApplied": sum(i(r["applied"]) for _, r in ok),
        "nSilentRepos": sum(i(r["violations"]) == 0 for _, r in ok),
        "nFiRepos": tot["repos"], "nPlants": tot["plants"], "nDetected": tot["det"], "nControls": tot["ctrl"],
        "nSilentControls": tot["silent"], "nTemplatePass": tot["tp"], "nOracleRun": tot["oc"], "nOraclePass": tot["op"],
        "nCtrlFlagged": tot["false"], "failedList": failed_list, "fiSkipped": ", ".join(fi_skipped) or "none",
    }
    n.update(llm_tables())
    (GEN / "numbers.tex").write_text("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in n.items()), encoding="utf-8")
    md = ["# Experiment summary (generated)", "", *(f"- {k}: {v}" for k, v in n.items()), "",
          "| repo | status | commits | written | certified | verified | violations | enforceable | applied | seconds | note |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    md += [f"| {k} | {r['status']} | {r['commits']} | {r['written_rules']} | {r['certified_rules']} | {r['verified']} | "
           f"{r['violations']} | {r['enforceable']} | {r['applied']} | {r['seconds']} | {r['note']} |" for k, r in rows]
    (HERE / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(f"{k}={v}" for k, v in n.items()))


if __name__ == "__main__":
    main()
