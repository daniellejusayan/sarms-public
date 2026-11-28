# Commands for Steps 1 and 2 (from the repository root)

```bash
# Step 1a — screen candidates (criteria: docs/repo-selection.md)
uv run python tools/reduce_longlist.py data/Step1_usable_repos_230.csv   # the team's sheet -> data/longlist.txt + longlist_decisions.csv
uv run python tools/rawscan.py data/longlist.txt          # fast: contracts at the root, no clone
uv run python tools/adrscan.py data/longlist.txt          # fast: common ADR folders
uv run python tools/screen.py data/longlist.txt           # full screening -> data/candidates.csv
tools/check_tests.sh OWNER/REPO '<install cmd>' '<test cmd>'   # criterion tests -> data/tests.csv

# Steps 1b + 1c in one go (any OS; skips stages whose output exists; timings in data/REPO/timings.csv)
uv run python tools/run_step1.py OWNER/REPO --every 1                              # every commit
uv run python tools/run_step1.py OWNER/REPO --every 1 --since 2023-06-01           # large history: window
uv run python tools/run_step1.py OWNER/REPO --config apps/backend/pyproject.toml --src apps/backend   # monorepo
uv run python tools/run_step1.py OWNER/REPO --skip-proxy                            # ADR track: 1b + record only
uv run python -m sarms.mining.adr_history data/raw/REPO "$BRANCH" data/REPO OWNER/REPO   # ADR track: dates, titles, structural flag
uv run python -m sarms.graph.extract data/raw/REPO [--sha SHA]                      # the import graph of one commit -> data/REPO/graph/<sha>/
uv run python tools/render_graph.py data/REPO/graph/<sha12> reports/figures/NAME   # draw it (Graphviz)
uv run python tools/draw_sample.py OWNER/REPO [OWNER/REPO ...]                      # the seeded labelling samples (commit them)

# Step 1b — mine the first-parent history (REPO = name without owner, clone in data/raw/REPO)
BRANCH=$(git -C data/raw/REPO symbolic-ref --short refs/remotes/origin/HEAD | cut -d/ -f2)
uv run python -m sarms.mining.first_parent data/raw/REPO "$BRANCH" data/REPO/commits.parquet

# Step 1c — freeze the record, replay it, write the baseline
uv run python -m sarms.rules.record_history data/raw/REPO "$BRANCH" data/REPO/record [--since YYYY-MM-DD]
uv run python -m sarms.replay.proxy_lint data/raw/REPO "$BRANCH" data/REPO                    # sampled
uv run python -m sarms.replay.proxy_lint data/raw/REPO "$BRANCH" data/REPO --every 1 --match=  # every commit
uv run python -m sarms.replay.baseline data/REPO OWNER/REPO                                     # -> reports/awareness-gap-baseline.md

# Step 2 — validate the specification before tagging
uv run python tools/validate_spec.py      # prints the protocol hash for the P1 pack
```

Measured on usethis (1,957 first-parent commits): first_parent 1 s Â· record_history 60 s Â·
proxy_lint 2 min sampled, 5 min every commit Â· baseline 2 s. The screening script needs a
clone per repository (partial, blob-less); `screen.py` makes it under `data/raw/`.

## Product workflow — one repository

```bash
# 1. rule compiler: the team's contracts -> the rule bundle (schema-checked)
uv run sarms compile data/raw/usethis-python --out data/usethis-python/rms/rules --repo usethis

# 2. the Differ on one commit (plain-language summary + .rms/differ/<sha>/differ.{json,sarif})
uv run sarms check data/raw/usethis-python --rules data/usethis-python/rms/rules --out data/usethis-python/rms
uv run sarms check data/raw/usethis-python --sha HEAD --rules data/usethis-python/rms/rules --out data/usethis-python/rms

# 2b. the Differ over the whole history (equal trees are not re-checked)
uv run sarms replay data/raw/usethis-python main data/usethis-python/rms --rules data/usethis-python/rms/rules

# 3. the ledger (DuckDB, docs/spec/ledger.sql) from the Differ output, or from the Step 1c replay
uv run sarms ledger data/usethis-python/rms --repo usethis-python/usethis --record data/usethis-python/record/contracts.csv
uv run sarms ledger data/usethis-python/rms --repo usethis-python/usethis --from-replay data/usethis-python

# the "done when" of steps 1–3 in one command: reproduce the replay's 16 edges / 28 episodes / 92 commits / 156 days
uv run python tools/check_against_replay.py usethis-python/usethis

# 4. one drafted fix, tried in a copy (<repo>.draft), never committed
ollama serve & ollama pull qwen2.5-coder:7b
uv run sarms draft data/raw/usethis-python --rules data/usethis-python/rms/rules --rms data/usethis-python/rms --pick direct
uv run sarms draft data/raw/usethis-python --rules data/usethis-python/rms/rules --rms data/usethis-python/rms --template
```

The draft step's `--tests` command runs inside the copy, so the copy needs the subject's test
dependencies installed in the current environment (for usethis: `uv pip install -e data/raw/usethis-python.draft[test]`
once; it is heavy). Without `--tests` the draft is judged on G1 only (violation gone, none new).

## Fault injection (docs/spec/fault-injection.md, setup + measurement halves)

```bash
# plant 8 pushes (2 unused, 2 helper, 2 constant, 2 clean controls), one branch each from the current head
uv run python tools/fault_injection.py data/raw/usethis-python --rules data/usethis-python/rms/rules --out data/usethis-python/rms/fi --per-kind 2

# detect every plant and draft a fix with each model; one table -> data/usethis-python/rms/fi/results-<run>.md
uv run python tools/eval_drafts.py data/usethis-python/rms/fi/plants.json --models template oracle            # no model needed
uv run python tools/eval_drafts.py data/usethis-python/rms/fi/plants.json --models ollama:qwen2.5-coder:latest gemini:gemini-2.5-flash
# add the planted tests (G3): needs the subject's test deps in the interpreter named here
uv run python tools/eval_drafts.py data/usethis-python/rms/fi/plants.json --models ollama:qwen2.5-coder:latest \
    --tests ".usethis-venv\Scripts\python -m pytest tests/sarms_fi -q -p no:cacheprovider -o addopts=''"
```

`oracle` is the ideal reply built from the plant record (unused and helper kinds): it proves the
harness accepts a correct fix; it is not a model. Sandbox result on usethis, 28 Oct: detection 8/8,
oracle 4/4, template 2/6 (the two unused imports; the rest correctly escalated), controls silent.
Clean up with `git -C data/raw/usethis-python worktree remove --force data/raw/usethis-python.fi` and
`git -C data/raw/usethis-python branch -D $(git -C data/raw/usethis-python branch --list 'sarms/fi-*')`.

## Learned (soft) rules and the hidden-contract benchmark

```bash
# learn candidate rules from the import history alone (never reads the import-linter record)
uv run sarms learn data/raw/usethis-python --out data/usethis-python/rms/learn --every 25
# adopt: stability + one more evidence kind, names may veto; optional model judge; -> .rms/rules-soft
uv run sarms adopt data/raw/usethis-python --learn data/usethis-python/rms/learn --out data/usethis-python/rms/rules-soft [--judge --model qwen2.5-coder:latest]
# the Differ checks soft rules itself (direct imports only); harm-free adoption = 0 broken at HEAD
uv run sarms check data/raw/usethis-python --rules data/usethis-python/rms/rules-soft --out data/usethis-python/rms/soft-run
# the fault-injection table under the soft rules, to compare with the hard ones
uv run python tools/eval_drafts.py data/usethis-python/rms/fi/plants.json --models template oracle --rules data/usethis-python/rms/rules-soft --rms data/usethis-python/rms/soft-run

# DEFINITIVE rules: only candidates passing all nine strict gates (sarms.rules.viability), severity medium
uv run sarms adopt data/raw/usethis-python --learn data/usethis-python/rms/learn --out data/usethis-python/rms/rules-definitive --strict
uv run sarms adopt data/raw/usethis-python --learn data/usethis-python/rms/learn --out data/usethis-python/rms/rules-definitive --strict --demote="usethis.core -> usethis.runner"   # after a developer revert
uv run sarms check data/raw/usethis-python --rules data/usethis-python/rms/rules-definitive --out data/usethis-python/rms/definitive-run    # 0 broken at HEAD, by construction
uv run python tools/fault_injection.py data/raw/usethis-python --rules data/usethis-python/rms/rules-definitive --out data/usethis-python/rms/fi-definitive --run-id def
uv run python tools/eval_drafts.py data/usethis-python/rms/fi-definitive/plants.json --models template oracle --rules data/usethis-python/rms/rules-definitive --run-id def
# viability of every learned rule on its own merits (loose tiers + strict gates), all repositories
uv run python tools/rule_viability.py --all --review 40        # -> reports/rule-viability.md, data/samples/viable_rules_unwritten.csv

# benchmark: hide the team's contracts, learn, grade (full history, and only history before the first contract)
uv run python tools/eval_learned_rules.py usethis-python/usethis
uv run python tools/eval_learned_rules.py usethis-python/usethis --pre-contract        # -> reports/learned-rules.md
```

## Behavioural signals (CodeScene-style hotspots and change coupling, 29 Oct)

```bash
# hotspots (revisions x lines), change coupling between components, erosion pressure = coupling across a rule
uv run python tools/hotspots.py data/raw/usethis-python --learn data/usethis-python/rms/learn --rules data/usethis-python/rms/rules data/usethis-python/rms/rules-definitive --replay data/usethis-python/rms/differ --months 24 --out data/usethis-python/rms/hotspots
# -> components.csv (erosion_heat per component), coupling.csv (pairs with class import/hidden/forbidden and trend), heatmap.json
```
Bulk commits (more than 5 components) count as revisions but not as coupling; without that filter usethis's three 1.0
migration commits make every pair look coupled.

```bash
# do behaviour (co-change, authorship, churn) make better adoption criteria? training vs held-out repositories
uv run python tools/behavioural_evidence.py --all        # -> reports/behavioural-evidence.md (answer so far: no, they stay warnings)
```

## Proof-carrying rules: the six-axiom specification (4 Nov)

```bash
# adopt only rules that satisfy A1-A6 (direction in every commit, never crossed, never reachable, substantial,
# consistent set, absent now) and write a certificate per rule
uv run sarms adopt data\raw\usethis --learn data\usethis\rms\learn --out data\usethis\rms\rules-certified --certified
# independent re-check of the certificates (separate code path; exit 1 on any failure)
uv run sarms verify-rules --learn data\usethis\rms\learn --rules data\usethis\rms\rules-certified
# certificates for an existing rule folder, e.g. the definitive set
uv run sarms certify --learn data\usethis\rms\learn --rules data\usethis\rms\rules-definitive
# the axioms over every benchmark repository, written rules opened only afterwards -> reports/axiom-study.md
uv run python tools\axiom_study.py
# simulation-style test: 40 seeded random histories, generator -> certified rules -> verify (tests/test_certify.py)
uv run pytest -q tests\test_certify.py
```

## Track C: change-stream rules, hypergraph memory, belief functions (5 Nov; docs/track-c.md)

```bash
uv sync --group hgnn                                       # torch (CPU is enough) for the encoder
uv run python tools/track_c.py usethis sqlfluff ggshield     # 70/30 production replay -> data/<repo>/rms/track-c/, reports/track-c.md
uv run pytest -q tests/test_track_c.py
```

## The product (7 Nov; docs/product.md)

```bash
uv run sarms mine data/raw/usethis-python --out data/usethis-python/rms --every 25        # mining -> ledger
uv run sarms certify-ledger data/raw/usethis-python --out data/usethis-python/rms         # certificates -> verified rules (+ independent check)
uv run sarms run data/raw/usethis-python --out data/usethis-python/rms --tests "python -m pytest -q"                 # apply accepted fixes
uv run sarms run data/raw/usethis-python --out data/usethis-python/rms --tests "python -m pytest -q" --dry-run       # demo only: verify and record, do not apply
uv run sarms status --out data/usethis-python/rms
```
