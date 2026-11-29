# SARMS: Self-Adaptive Repository Management System

SARMS keeps code faithful to its intended architecture after every push. After a push lands, it checks the change
against the team's dependency rules and against rules it certifies from the project's own history, lets a language
model (or a rule-based template) draft a conforming fix, and accepts the fix only if a deterministic nine-check gate
(G0–G8), including the project's own tests, passes. Every accepted fix is one separate, revertible commit; the
developer's push is never blocked or edited.

The loop is **MVE-K**, a variant of MAPE-K: **Monitor** (mining, the Differ), **Verify** (certifying rules, gating
drafts), **Execute** (the kernel), over shared **Knowledge** (a DuckDB ledger of the history and every decision).

**Team:** Danielle Jerick M. Jusayan, Eaindray Liu, Kanthi Phoosorn, Withuwit Ninphan ·
**Course:** 1305394 Seminar in Software Engineering, Mae Fah Luang University, 1/2569 ·
**Advisor:** Dr. Nacha Chondamrongkul

## Try it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) (it also installs the right Python for you)
and [git](https://git-scm.com/). Install uv with one command:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"   # Windows
```
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh                                   # macOS / Linux
```

Then:

```bash
git clone https://github.com/daniellejusayan/sarms-public.git sarms && cd sarms
uv sync                              # first time only: downloads Python and about 260 MB of packages
uv run python reproduce.py demo
```

Got the code as a ZIP download instead (for example from an anonymised review copy)? Skip the `git clone` line:
unzip, open a terminal in the unzipped folder, and run the other two commands. Nothing here needs the Git history.

**How long it takes.** The first `uv sync` depends on your connection: well under a minute on a fast one, several
minutes on a slow one. After that, `demo` takes about 15 seconds and `check` a few seconds.

The demo builds a tiny project with one rule ("the UI must not import the database layer"), pushes a change that
breaks it, and runs SARMS. You see every step and, at the end:

```
  violations found               1
  outcome                        applied
  fix commit (author)            3afbfd8 sensolens-sarms: sarms: app.ui must not import app.db (...)
  developer's branch touched?    no
  gate (decision record)         accept  [G0:pass G1:pass G2:pass ... G8:pass]
  DEMO PASSED: the violation was detected, fixed, verified and committed separately
```

## Reproduce the paper's results

`reproduce.py` prints its results on screen and writes a Markdown report to `results/`.

| Command | Time | Needs | What it shows |
| --- | --- | --- | --- |
| `uv run python reproduce.py check` | seconds | nothing (offline) | Rebuilds every table and number in the paper from the raw results in `experiments/` and compares them with the paper: RQ1–RQ4. |
| `uv run python reproduce.py demo` | about 15 s | nothing (offline) | The whole loop on a tiny repository (above). |
| `uv run python reproduce.py subject usethis-python` | about 30 s | network | Re-runs one field-run subject at the exact commit the paper analysed and compares its row. Try `sqlfluff` (about 2 min) for one with violations and certified rules. |
| `uv run python reproduce.py field --only-ok` | about 5 h, plus cloning | network, several GB of disk | Re-runs all 29 completed subjects of the field run (RQ1) and compares each with the paper. Drop `--only-ok` to retry the 9 that failed too. |

Times are from our Windows laptop; yours will differ with your machine and connection. `uv run pytest -q` (SARMS's own
111 tests) takes about 3 minutes. The optional study test that needs PyTorch is skipped unless you run
`uv sync --group hgnn` (an extra 500 MB).

Expected output of `check` (shortened):

```
  RQ1 runs completed unattended                               29        29   MATCH
  RQ1 violations at head                                     128       128   MATCH
  RQ2 planted violations detected                            106       106   MATCH
  RQ2 fixes accepted by the gate                              50        50   MATCH
  RQ3 certified rules / written share / contradicted   224 / 51% / 2 (0.9%)   MATCH
  RQ4 deletions: test passed / static pass, 95% lower bound      59/59, 0.94   MATCH
  ALL NUMBERS MATCH THE PAPER
```

All 38 field-run subjects are pinned to the exact commit the paper analysed in
[`experiments/subjects.csv`](experiments/subjects.csv), so a re-run analyses the same code even though the projects
keep changing. The longer experiments (fault injection, the 7B model on real violations, the rule benchmark) are
described step by step in [`experiments/README.md`](experiments/README.md).

### Which version of the code?

| Git tag | What it is | Use it to |
| --- | --- | --- |
| `paper-measured` | The exact code that produced the paper's numbers, including the four gate defects the paper reports (F3). It is meant for re-creating the numbers, not for daily use: its gate cannot run a quoted test command, records G4 as passed without a mutation tool, and a second run on the same project can fail in the gate. | Reproduce the paper's tables exactly. |
| `paper-repaired` | The same system with those defects repaired, each with a reproducing test (the paper's Threats section reports its numbers: 6 more correct fixes accepted, none lost, gate median 11.8 → 6.7 s). | Use SARMS, or check the repair claim. |

**Use the latest version on `main` (`paper-repaired` or later) for everything except re-creating the paper's exact numbers.**

## Use SARMS on your own repository

**Full guide: [`docs/USAGE.md`](docs/USAGE.md)** (install, writing rules, running, reading results, keeping or
undoing a fix, running after every push, troubleshooting). The short version:

```bash
uv run sarms run https://github.com/OWNER/REPO.git --template --dry-run                        # look, change nothing
uv run sarms run https://github.com/OWNER/REPO.git --tests "python -m pytest -q" --template    # land verified fixes on sarms/fixes
uv run sarms status --out data/REPO/rms                                                        # what the loop knows and did
```

Rules come from the repository's [import-linter](https://import-linter.readthedocs.io/) contracts; where there are
none, SARMS proposes rules from the history and enforces only those that pass the six axioms (A1–A6, see the paper
and [`docs/learned-rules.md`](docs/learned-rules.md)). Without `--tests`, no fix is accepted. `--template` uses the
rule-based fixer; without it, drafts come from a language model, by default `qwen2.5-coder:7b` through a local
[Ollama](https://ollama.com/), or any OpenAI-compatible service via `--model` and `--base-url`. Fixes stay on the
local branch `sarms/fixes` unless you add `--push`; undo one with `git revert` and SARMS demotes the rule.

Every stage on its own: [`docs/runbook-commands.md`](docs/runbook-commands.md).

## Environment used for the paper

- Windows 11, Python 3.13 (installed by uv; any Python ≥ 3.11 works), git 2.51.
- Language model for RQ1/RQ2 drafts: `qwen2.5-coder:latest` (7B) through Ollama, model ID `dae161e27b0e`, temperature 0.
  Only the optional experiment scripts use it; `reproduce.py` does not.
- No author names or e-mails are stored in clear: only salted hashes (see [`docs/ethics.md`](docs/ethics.md)). SARMS
  creates a random `.salt` on first use; `reproduce.py` sets a public salt instead. A salt changes only pseudonyms,
  never a count.

## Repository layout

```
reproduce.py          one entry point to reproduce the paper and run the demo
experiments/          the paper's experiment scripts, every raw result (CSV, logs), pinned subjects, expected numbers
src/sarms/mining      first-parent history, import graph per sampled commit
src/sarms/ledger      the spatio-temporal hypergraph ledger (DuckDB)
src/sarms/rules       rule compiler, learner, six-axiom certification, independent certificate checker
src/sarms/differ      the four edge labels (CONFIRMED, ADDITIONAL, INVERTED, MISSING) and drift indicators
src/sarms/synthesize  one model call or the template -> a draft tried in a scratch copy
src/sarms/verify      the gate G0-G8 and the signed decision record
src/sarms/kernel      lands an accepted fix as one bot commit on sarms/fixes; reads human reverts
tests/                unit, scenario and end-to-end tests (uv run pytest -q)
docs/                 specification (docs/spec), ethics, runbook, rule learning
reports/              study reports used by the paper (axiom study for RQ3, Track C behaviour study)
data/samples/         small pseudonymised samples of derived data
```

## License and citation

MIT (see [`LICENSE`](LICENSE)). To cite SARMS, use [`CITATION.cff`](CITATION.cff) (GitHub shows a "Cite this
repository" button).
