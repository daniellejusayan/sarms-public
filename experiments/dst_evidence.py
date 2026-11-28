"""Groundwork for Dempster-Shafer (DST) verification of fixes: how much does each kind of gate evidence actually tell us?

For every recorded draft attempt (fault injection with qwen2.5-coder, template and oracle; real violations with qwen)
we know which checks it reached and passed. Where the planted test could judge a fix, the test result is the
reference: of the attempts that passed the STATIC checks (FIND/REPLACE applied, imports resolve, G1: target violation
gone and none new), how many then passed the test? That conditional frequency is the empirical basis for the mass a DST
verifier may put on "fix correct" given static evidence alone, instead of a number chosen by hand.

Run from the repository root:

    uv run --no-sync python experiments/dst_evidence.py > experiments/dst-evidence.md
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from pathlib import Path

from sarms.rules.belief import combine_all, belief

HERE = Path(__file__).resolve().parent
DRAFTERS = {"ollama:qwen2.5-coder:latest": "qwen", "template": "template", "oracle": "oracle"}
ENV_SUBJECTS = {"faststream", "gt4py", "kopf", "MSS", "nilearn"}


def wilson_low(k, n, z=1.96):
    if n == 0:
        return 0.0
    p = k / n
    d = 1 + z * z / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d


def stage(a):
    """How far an attempt got: no_edit / edit_failed / unresolved / g1_fail / static_pass."""
    probs = " ".join(map(str, a.get("problems") or []))
    if "no FIND/REPLACE" in probs:
        return "no_edit"
    if "FIND text not found" in probs or "file does not exist" in probs or "refused" in probs:
        return "edit_failed"
    if "unresolved import" in probs or "does not exist in this repository" in probs or "does not define" in probs or "syntax error" in probs:
        return "unresolved"
    g1 = a.get("g1")
    if g1 is None:
        return "edit_failed" if probs else "other"
    return "static_pass" if g1.get("pass") else "g1_fail"


def attempts():
    pre = {(r["repo"], r["n"]): r for r in csv.DictReader(open(HERE / "fi-test-precheck.csv", encoding="utf-8"))}
    for r in csv.DictReader(open(HERE / "llm-fi-batch.csv", encoding="utf-8")):
        key = (r["repo"], r["n"])
        if r["kind"] == "control":
            continue
        env = r["repo"] in ENV_SUBJECTS or (r["repo"] == "abis-mapping" and r["n"] in ("3", "4"))
        usable = r["tests"] == "on" and not env and key in pre
        for col, label in DRAFTERS.items():
            d = r.get(col + "_dir")
            if not d or not Path(d, "result.json").exists():
                continue
            for a in json.loads(Path(d, "result.json").read_text())["attempts"]:
                yield {"set": "planted", "drafter": label, "kind": r["kind"], "usable_tests": usable, "a": a}
    for f in (HERE / "logs" / "real-fix").glob("*.txt"):
        for m in re.finditer(r"verdict: .*?-> (\S+)", f.read_text(encoding="utf-8", errors="replace")):
            p = Path(m.group(1))
            if (p / "result.json").exists():
                for a in json.loads((p / "result.json").read_text())["attempts"]:
                    yield {"set": "real", "drafter": "qwen", "kind": "real", "usable_tests": "g3" in a, "a": a}


def main():
    rows = list(attempts())
    print("# DST groundwork: what each kind of gate evidence is worth\n")
    print(f"{len(rows)} recorded draft attempts (planted: qwen2.5-coder 7B, template, oracle; real: qwen2.5-coder 7B).\n")
    print("## Where attempts stop\n")
    print("| set | drafter | attempts | no edit | edit failed | unresolved/syntax | G1 fails | static checks pass |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for s in ("planted", "real"):
        for d in ("qwen", "template", "oracle"):
            rs = [x for x in rows if x["set"] == s and x["drafter"] == d]
            if not rs:
                continue
            c = Counter(stage(x["a"]) for x in rs)
            print(f"| {s} | {d} | {len(rs)} | {c['no_edit']} | {c['edit_failed']} | {c['unresolved']} | {c['g1_fail']} | {c['static_pass']} |")

    print("\n## Static evidence vs the test (attempts that passed the static checks and whose planted test could run)\n")
    print("| drafter | kind | static pass, test ran | test passed | P(test pass given static pass) | 95% lower bound |")
    print("| --- | --- | --- | --- | --- | --- |")
    calib = {}
    for d in ("qwen", "template", "oracle", "all"):
        for kind in ("unused", "helper", "constant", "all"):
            rs = [x for x in rows if x["set"] == "planted" and (d == "all" or x["drafter"] == d) and (kind == "all" or x["kind"] == kind)
                  and x["usable_tests"] and stage(x["a"]) == "static_pass" and "g3" in x["a"]]
            if not rs:
                continue
            k = sum(bool(x["a"]["g3"].get("pass")) for x in rs)
            lo = wilson_low(k, len(rs))
            calib[(d, kind)] = (k, len(rs), lo)
            print(f"| {d} | {kind} | {len(rs)} | {k} | {k / len(rs):.2f} | {lo:.2f} |")
    real_g3 = [x for x in rows if x["set"] == "real" and "g3" in x["a"]]
    print(f"\nReal violations: {len(real_g3)} attempt(s) passed the static checks and reached the project's own suite; "
          f"{sum(bool(x['a']['g3'].get('pass')) for x in real_g3)} passed it.\n")

    k, n, lo = calib.get(("all", "all"), (0, 0, 0.0))
    print("## What a DST verifier would conclude\n")
    print("Frame {fix correct, fix wrong}. Masses are the 95% Wilson lower bounds measured above (conservative), the rest "
          "is ignorance (Theta); combination is Dempster's rule from sarms.rules.belief; accept when Bel(correct) >= 0.80 "
          "and conflict < 0.60, as for rules.\n")
    print(f"Pooled over all kinds the static lower bound is {lo:.2f}, but pooling hides the point: static evidence is "
          "near-certain for a deletion and weak for a structural move, so the mass must depend on the kind of fix.\n")
    m_tests = {"correct": 0.90, "theta": 0.10}
    m_tests_fail = {"wrong": 0.95, "theta": 0.05}
    print("| fix kind | m(correct) from static (measured) | evidence | Bel(correct) | Pl(correct) | conflict | decision |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for kind, label in (("unused", "delete an unused import"), ("helper", "move shared code")):
        lo_k = calib.get(("all", kind), (0, 0, 0.0))[2]
        m_static = {"correct": round(lo_k, 3), "theta": round(1 - lo_k, 3)}
        for name, ms in (("static checks only", [m_static]), ("static + test passes", [m_static, m_tests]),
                         ("static + test fails", [m_static, m_tests_fail])):
            m, kk = combine_all(ms)
            b = belief(m)
            dec = "accept" if b["bel"] >= 0.80 and kk < 0.60 else ("reject" if b["pl"] < 0.50 else "escalate")
            print(f"| {label} | {m_static['correct']} | {name} | {b['bel']} | {b['pl']} | {kk:.3f} | {dec} |")
    print("\nThe test mass (0.90 pass, 0.95 fail) is a placeholder to be calibrated the same way once accepted fixes have been "
          "reviewed by maintainers (Future Work); the static mass is measured.")


if __name__ == "__main__":
    main()
