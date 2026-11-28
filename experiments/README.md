# Experiments behind the paper

Everything here runs from the repository root. The raw results of the paper are already in this folder, so
`uv run python reproduce.py check` can rebuild every table without re-running anything. The steps below re-create
those raw results from scratch. Use the `paper-measured` tag to get the paper's numbers exactly.

## What each file is

| Paper | Script | Writes | Notes |
| --- | --- | --- | --- |
| RQ1 field run | `reproduce.py field` (repository root) | `results/field-rerun.csv` | Same loop as the paper (`sarms run --template`), each subject at its pinned commit from `subjects.csv`. The paper's own rows are `product-batch*.csv` (two workers ran in parallel; the best row per subject counts). |
| RQ1 real violations, test baseline | `real_baseline.py` | `real-baseline.csv` | Installs each subject's declared test dependencies in a venv outside the clone, runs its suite at the pinned commit, records tests that already fail. |
| RQ1 real violations, 7B model | `real_fix_batch.py` | `real-fix.csv`, `real-fix/*-run.json` | `sarms run --dry-run` with `qwen2.5-coder` through Ollama; G3 uses the suite only where its exact command passed at head. |
| RQ2 plants, deterministic drafters | `fi_batch.py` | `fi-batch.csv` | Plants 8 pushes per subject with written contracts (2 unused, 2 helper, 2 constant, 2 controls) and judges them with the template and the oracle. Needs the field run first (it reads `data/<subject>/rms/rules-active`). |
| RQ2 plants, 7B model | `llm_fi_batch.py --model ollama:qwen2.5-coder:latest` | `llm-fi-batch.csv` | Re-judges every plant with the model, the template and the oracle, with the planted tests. |
| RQ2 test precheck | `fi_test_precheck.py` | `fi-test-precheck.csv` | Does each planted test pass on the planted commit? If not, it cannot judge a fix. |
| RQ2 full gate | `fi_full_gate.py` | `fi-full-gate.csv` | Every draft that passed the draft stage through G0–G8. |
| RQ2 whole suite on accepted fixes | `fi_project_suite.py` | `fi-project-suite.csv` | Runs each project's entire suite on each accepted fix (checkov, ggshield, kedro, wemake). |
| RQ4 evidence | `dst_evidence.py` | `dst-evidence.md` | How often a draft that passes the static checks also passes the test, by kind of fix. |
| Tables and numbers | `make_tables.py` | `generated/*.tex`, `summary.md` | Pure standard library. `expected/` holds the files the paper was compiled with. |
| Inspect by hand | `make_report.py` | `report.html` | One page with every plant, every draft, every gate verdict and patch. |
| Repaired gate (Threats) | `tools/bench_gate.py`, then `bench-safer-fixes/combine.py` | `bench-safer-fixes/*/bench.csv` | 104 plant × drafter cases, each run with reuse off and on; compared with `fi-full-gate.csv` (the measured gate). Needs the `paper-repaired` version. |

`subjects.csv` pins all 38 field-run subjects to the exact commit the paper analysed (`commit`), with the paper's
outcome (`paper_status`), the commit count and the sampling step. For the 29 completed runs the commit is the one
recorded in the results; for the 9 failed runs it is the commit of the clone used.

The logs are the original outputs, with two cosmetic edits for publication: the authors' home folder is shown as `~`,
and the folder of the separate paper repository as `<paper-repo>`. No number was changed.

## Re-running everything, in order

1. `uv run python reproduce.py field` (4–8 hours). Clones every subject into `data/raw/` at its pinned commit and
   runs the loop; compare with `product-batch*.csv`.
2. `uv run --no-sync python experiments/real_baseline.py <subjects with fixable violations> --out experiments/real-baseline.csv`
3. `uv run --no-sync python experiments/real_fix_batch.py <same subjects>` (needs Ollama with `qwen2.5-coder:latest`).
4. `uv run --no-sync python experiments/fi_batch.py --out experiments/fi-batch.csv`
5. `uv run --no-sync python experiments/llm_fi_batch.py --model ollama:qwen2.5-coder:latest --out experiments/llm-fi-batch.csv`
6. `uv run --no-sync python experiments/fi_test_precheck.py experiments/llm-fi-batch.csv --out experiments/fi-test-precheck.csv`
7. `uv run --no-sync python experiments/fi_full_gate.py --out experiments/fi-full-gate.csv`
8. `uv run --no-sync python experiments/fi_project_suite.py kedro wemake-python-styleguide ggshield`
9. `uv run --no-sync python experiments/dst_evidence.py > experiments/dst-evidence.md`
10. `python experiments/make_tables.py`, then `uv run python reproduce.py check`.

Model drafts at temperature 0 are close to, but not guaranteed to be, identical across machines and Ollama versions;
the template, the oracle, the Differ, certification and the gate are deterministic.

## RQ3 (are the rules right?) and the behaviour study

The rule numbers in RQ3 come from [`reports/axiom-study.md`](../reports/axiom-study.md) (29 repositories with written
contracts; rules learned with the contracts hidden, then compared) and the history replay from
[`reports/track-c.md`](../reports/track-c.md). To recompute them, run the hidden-contract benchmark per repository and
then the study:

```bash
uv run python tools/eval_learned_rules.py OWNER/REPO        # per benchmark repository -> data/<repo>/rms/learn
uv run python tools/axiom_study.py                          # -> reports/axiom-study.md
uv run python tools/track_c.py                              # -> reports/track-c.md
```

The benchmark repositories are listed in `reports/axiom-study.md` (the field-run subjects with contracts, plus
openedx/openedx-platform, TencentBlueKing/blueking-paas and truenas/middleware). Their learner outputs were not kept
and these runs were not pinned to commits, so a re-run analyses today's histories and can differ slightly from the
report. `reproduce.py check` compares the paper with the shipped report.
