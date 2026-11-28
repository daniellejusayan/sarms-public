"""Merge the full benchmark with the G8 rerun and compare with the old gate's outcomes on the same plants."""
import csv
import statistics as st
from collections import Counter
from pathlib import Path

B = Path(__file__).parent
full = [r for r in csv.DictReader(open(B / "full" / "bench.csv", encoding="utf-8"))]
rerun = [r for r in csv.DictReader(open(B / "g8-rerun" / "bench.csv", encoding="utf-8"))]
redo = {r["repo"] for r in rerun}
rows = [r for r in full if r["repo"] not in redo] + rerun

pair = {}
for r in rows:
    pair.setdefault((r["repo"], r["n"], r["drafter"]), {})[r["mode"]] = r
same = sum((v["on"]["verdict"], v["on"]["stopped_at"]) == (v["off"]["verdict"], v["off"]["stopped_at"]) for v in pair.values())


def q(mode, col, gated_only=False):
    xs = sorted(float(r[col]) for r in rows if r["mode"] == mode and (not gated_only or float(r["gate_s"]) > 0))
    return st.median(xs), xs[int(0.9 * (len(xs) - 1))], sum(xs)


print(f"cases: {len(pair)}; identical outcomes off/on: {same}")
for col, gated in (("gate_s", True), ("total_s", False)):
    (om, o9, os_), (nm, n9, ns) = q("off", col, gated), q("on", col, gated)
    print(f"{col}{' (gated cases)' if gated else ''}: off median {om:.1f} p90 {o9:.1f} sum {os_:.0f} | on median {nm:.1f} p90 {n9:.1f} sum {ns:.0f}")
on = [r for r in rows if r["mode"] == "on"]
print("accepted (on):", sum(r["verdict"] == "accept" for r in on), "| outcomes:", Counter((r["kind"], r["drafter"], r["stopped_at"] or "accept") for r in on))

# old gate on the same plants and drafters (paper repo, experiments/fi-full-gate.csv, unmodified code)
old = {}
for r in csv.DictReader(open(B.parent / "fi-full-gate.csv", encoding="utf-8")):
    old[(r["repo"], r["n"], r["drafter"])] = r
cmp = Counter()
for (repo, n, drafter), v in pair.items():
    new = v["on"]
    o = old.get((repo, n, drafter))
    o_out = "accept" if o and o["verdict"] == "accept" else (f"stop {o['stopped_at']}" if o else "not drafted / not gated")
    n_out = "accept" if new["verdict"] == "accept" else f"stop {new['stopped_at']}"
    cmp[(new["kind"], o_out, n_out)] += 1
print("old -> new:")
for k, c in sorted(cmp.items()):
    print(f"  {c:3}  {k[0]:8}  old: {k[1]:24} new: {k[2]}")
