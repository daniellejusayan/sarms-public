# Safer fixes, faster SARMS: results

The repairs between the tags `paper-measured` and `paper-repaired`. Tests: `uv run python -m pytest -q` → **107 passed, 1 skipped**. Before this work: 79 passed, 1 skipped, and the
16 new reproducing tests failed or could not run.

## Phase 1: reproducing tests and baseline

`tests/test_safer_fixes.py` has one test per reported failure. On the unmodified code, 9 failed for the reported reason:

| Test | Failure on the old code |
|---|---|
| saved patch recreates the candidate, LF repo | `patch failed: app/ui.py:1` (Windows line endings in the patch) |
| saved patch recreates the candidate, CRLF repo | the recreated tree lacks `app/ui_support.py` (new file missing) |
| gate applies the saved patch, LF repo | G0 `patch does not apply` |
| G0 accepts a behaviour-preserving move | G0 `diff_hunks_kept: 9/11` |
| G2: a deletion that splits a cycle | G2 reports "new cycles" |
| G3 runs shell-style commands | **the gate crashed** with `FileNotFoundError` (worse than refusing) |
| G4 not evaluated is never recorded as passed | G4 recorded `pass: true` with no mutation tool |
| G2 cycle semantics, shared runner | the new interfaces did not exist |

Two passed, as they should: the CRLF repo, where the old patch happened to apply, and the guard test "G0 refuses a patch that drops the author's code".

The runtime baseline is the "off" mode of the benchmark below.

## What changed

| Phase | Change | Files |
|---|---|---|
| 2 | The patch is `git diff --cached --binary` through a throw-away index, so created files are included with their contents. It is stored as bytes, applied with `git apply --index` (line endings follow the repository's rules), and checked: the saved patch alone must recreate the drafted candidate (same Git tree id) on a clean copy. The draft step's own edits keep each file's line ending; new files follow Git's rules. The kernel refuses to land a commit whose tree differs from the one the gate verified. | `src/sarms/verify/candidate.py` (new), `synthesize/draft.py`, `verify/gate.py`, `kernel/apply.py` |
| 3 | G0: every line the author added must still exist in the author's files *or a file the fix touched*; every top-level function or class the author added must still be defined; the author's tests must pass. A move passes; dropping the code fails. | `verify/gate.py` |
| 4 | G2: a cycle is new exactly when an edge the fix **added** lies on a cycle afterwards. A deletion that splits a cycle passes. An added edge inside an existing cycle, or one that merges two cycles, is rejected. All five cases are tested. | `verify/gate.py` (`new_cycles`) |
| 5 | One test runner for the draft step, G0 and G3: platform shell for text commands, correct quoting of extra arguments, and a process-tree kill on timeout. G3 reuses the draft step's passing run only when the command, candidate tree id and environment fingerprint are identical. | `src/sarms/verify/runner.py` (new), `draft.py`, `gate.py` |
| 6 | The Differ cache is keyed by commit, analysed tree, every rule file, the source setting, and the checker code and versions; any change recomputes. Per-stage timings are added to the decision record, outside the signature. | `src/sarms/differ/cache.py` (new), `gate.py`, `draft.py` |
| 7 | Every gate line has `status`: pass, fail, not_evaluated or not_reached. A missing mutation tool is `not_evaluated`, never `pass`. It blocks only the classes in `g4_required_for` (default: none, stated in the record). The schema and spec are updated, and records are validated against the schema in a test. | `gate.py`, `docs/spec/gate.md`, `docs/spec/decision-record.schema.json` |
| 8 | Deterministic simulation testing: 12 fixed seeds through the whole loop with the kernel applying. Scenarios: clean control, deletable violation, non-deletable violation, two violations in one push, split cycle; LF and CRLF repositories. Checks: commits on `sarms/fixes`, bot author, parent, decision record, each fix revertible, developer checkout untouched. | `tests/test_simulation.py` (new) |

### Defects found beyond the reported ones

All are fixed, each with a test.

1. **The draft step wrote edited files with platform line endings.** On Windows that produced CRLF even in LF-only repositories, so the copy that was tested differed byte for byte from what would be committed.
2. **The gate crashed on shell-style test commands** instead of refusing them.
3. **The kernel and the gate applied patches in text mode**, with the same line-ending problem as the saved patch.
4. **With two violations in one push, the second fix replaced the first** on `sarms/fixes`, because `branch -f` was used each time. Found by the simulation. Fixes now chain, each drafted and gated on top of the previous one, and each reverts on its own. G0 still judges the developer's change.
5. **Two decision records on the same commit overwrote each other.** Records are now `decisions/<sha>-<draft>.json`.
6. **G8 relied on the caller's `PYTHONPATH`.** For `src/`-layout packages, import-linter could not find the package, so correct fixes were refused (SolarWindPy, usethis). G8 now uses the Differ's own source roots.
7. **The decision-record schema** already rejected `seconds` and `stopped_at`, which every record carried.

## Benchmark (`tools/bench_gate.py`)

The fault-injection plants whose planted test can judge a fix, drafted by the template and the oracle with the planted test as G3, and every passing draft through the full gate. Each case ran twice, in alternating order, so neither mode gets a warmer disk cache:
- **off:** no Differ cache, no G3 reuse;
- **on:** reuse only where the inputs are provably unchanged.

104 plant × drafter cases.

| | off | on |
|---|---|---|
| identical outcomes | — | **104 of 104** |
| gate seconds, median (cases that reached the gate) | 11.8 | **6.7** |
| gate seconds, 90th percentile | 23.7 | **19.2** |
| draft + gate seconds, 90th percentile | 32.6 | **24.8** |
| total seconds, all cases | 1,370 | **1,171** |
| G3 runs reused (tree id matched) | 0 | 42 of 52 |

Old gate (unmodified code, same plants and drafters) against the new gate:

| Old | New | Cases | Why |
|---|---|---|---|
| accept | accept | 36 | |
| stop G0 | **accept** | 4 | sqlfluff deletions (line endings) |
| stop G2 | **accept** | 2 | werkzeug split cycle |
| stop G0 | stop G2 | 10 | helper moves now pass G0; G2 refuses the new top-level module no rule covers (see open decisions) |
| accept | refused | **0** | no correct fix lost |

Raw data: [`experiments/bench-safer-fixes/`](../experiments/bench-safer-fixes/) (`bench.csv` per run; the per-run decision records are not included). `combine.py` there reproduces these tables, and `reproduce.py check` compares them with the paper.

## Not done, and open decisions

- **Mined history is reused but never refreshed.** `sarms run` mines once and skips mining whenever a ledger exists (`product.py`), so later pushes are never added to the history the certificates rest on. Safe reuse needs incremental mining of the commits after `meta["last"]`. Not implemented here.
- **Certification is recomputed on every run.** It could be cached under a key over the ledger, the written rules and the checker hash. Not measured or implemented.
- **G4 in CI.** No CI runs G4 yet, and no unverified workflow was added. Until G4 runs somewhere, it is recorded as `not_evaluated`. Decide whether any class (e.g. `move_to_layer`) should list G4 in `g4_required_for`.
- **Policy decision for G2:** should a fix be allowed to create a new top-level module that no rule covers? Today G2 refuses it as drift. That is why the oracle's helper moves still stop, now correctly at G2 rather than at G0.
- **Flaky tests:** `docs/spec/gate.md` describes a flakiness registry and re-runs for G3. It is not implemented; one flaky test still makes G3 refuse a correct fix.

