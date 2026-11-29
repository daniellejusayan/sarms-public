# Using SARMS on your own project

This guide takes you from nothing to SARMS checking and fixing your own Python repository. Commands are shown for
PowerShell (Windows) and bash (macOS/Linux); everything is run from the folder where you cloned SARMS.

## 1. Install (once)

1. Install [git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/getting-started/installation/)
   (Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`;
   macOS/Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`).
2. Clone and set up SARMS:

   ```bash
   git clone https://github.com/daniellejusayan/sarms-public.git sarms
   cd sarms
   uv sync                              # first time: Python plus about 260 MB of packages
   uv run python reproduce.py demo        # optional: see the whole loop on a tiny example first
   ```

   Got the code as a ZIP file instead (for example from an anonymous review link)? Unzip it, open a terminal in the
   unzipped folder, and run the same commands from `uv sync` on. Nothing needs Git except step 6.

3. Nothing to do for privacy: author names are never stored in clear. The ledger stores a salted hash, and on the
   first run SARMS creates a random secret in a file named `.salt` in the SARMS folder (git-ignored). **Keep that
   file**: it keeps the pseudonyms stable between runs, and the gate also uses it to sign its decisions, so the
   kernel lands only a decision nobody altered. To share pseudonyms across machines or with your team, use the same
   secret everywhere: copy the file, or set `RMS_SALT` (PowerShell `$env:RMS_SALT = "..."`, bash
   `export RMS_SALT=...`). The older study tools in `tools/` (for example `tools/run_step1.py`) require it.

## 2. Tell SARMS your architecture rules

SARMS reads the dependency contracts of [import-linter](https://import-linter.readthedocs.io/) from your repository
(`.importlinter`, `setup.cfg` or `pyproject.toml`). Three contract types are enforced: **forbidden**,
**independence** and **layers**; other types are kept and reported as "not evaluable". A minimal `.importlinter` in
the root of your project:

```ini
[importlinter]
root_package = myapp

[importlinter:contract:ui-db]
name = UI must not import the database layer
type = forbidden
source_modules = myapp.ui
forbidden_modules = myapp.db

[importlinter:contract:layers]
name = Layers
type = layers
layers =
    myapp.ui
    myapp.service
    myapp.db
```

**No contracts?** SARMS still works: it learns candidate rules from your history and enforces only those that pass
all six axioms (A1–A6). That needs a history of at least three years and components of at least three modules; on a
small or young project nothing is certified, and SARMS stays silent rather than guess.

## 3. First run: look, change nothing

```bash
uv run sarms run https://github.com/OWNER/REPO.git --template --dry-run
```

You can also pass a local folder instead of a URL (`uv run sarms run C:\code\myapp ...`). A URL is cloned to
`data/raw/REPO`; a local folder is used in place.

What happens, and what you see on screen:

1. **Mine** (first run only, minutes for large histories): the import graph every 25th commit and the change history
   are stored in a ledger. Use `--every 50` to sample less, or `--since 2024-01-01` to mine only recent history.
2. **Certify**: written rules are compiled; learned rules are certified and independently re-checked.
3. **Differ**: every dependency at your current commit is labelled CONFIRMED, ADDITIONAL (a forbidden import),
   INVERTED (a lower layer importing a higher one) or MISSING.
4. **Draft and gate** for each fixable violation (with `--dry-run`, nothing is committed).
5. A summary table: violations found, fixes applied, cases recorded for a person.

## 4. Let it fix: drafts, the gate, and your tests

A fix is only accepted when your tests pass (gate line G3), so give SARMS your test command:

```bash
uv run sarms run https://github.com/OWNER/REPO.git --tests "python -m pytest -q" --template
```

- `--template` uses the rule-based fixer: it deletes a forbidden import that nothing uses. No model needed.
- Without `--template`, drafts come from a **language model**. By default SARMS asks a local
  [Ollama](https://ollama.com/) model `qwen2.5-coder:7b` at `http://localhost:11434/v1`:
  ```bash
  ollama pull qwen2.5-coder:7b
  uv run sarms run https://github.com/OWNER/REPO.git --tests "python -m pytest -q"
  ```
  Any OpenAI-compatible service works through `--model` and `--base-url`, or the environment variables
  `SARMS_LLM_MODEL`, `SARMS_LLM_BASE_URL` and `SARMS_LLM_API_KEY` (for example Gemini, OpenAI, OpenRouter, Groq).
  The model only drafts; whatever it writes is accepted only if every gate line passes.
- The test command runs inside a scratch copy of your repository, so your project's test dependencies must be
  installed in the Python that runs the command. If your project has its own virtual environment, point at its
  Python: `--tests "C:\code\myapp\.venv\Scripts\python -m pytest -q"` (this needs the `paper-repaired` version or
  later; see the README).
- **Without `--tests`, no fix is ever accepted** (G3 refuses), by design.

## 5. Read the results

Everything SARMS knows and did is under `data/REPO/rms/`:

| Path | What it is |
| --- | --- |
| `run.json` | Summary of the last run: rules, violations, and the outcome of every fix attempt |
| `differ/<commit>/differ.json` | Every labelled dependency at that commit |
| `drafts/<commit>-<n>/` | The prompt, the model's reply, the patch, and the draft-stage checks |
| `decisions/<commit>*.json` | The signed gate record: each line G0–G8 with pass/fail and its evidence |
| `rules-active/*.yaml` | The rules in force (written and certified) |
| `rules-certified/certificates.json` | The per-commit evidence behind every learned rule |
| `sthg/ledger.duckdb` | The ledger: history, structure over time, and every decision |

A one-screen summary at any time:

```bash
uv run sarms status --out data/REPO/rms
```

## 6. Review, keep or undo a fix

Accepted fixes land as separate commits by the author `sensolens-sarms` on the branch **`sarms/fixes`** of the
repository (the clone in `data/raw/REPO` for a URL, or your own folder for a local path). Your `main` branch is never
changed.

```bash
git -C data/raw/REPO log --oneline main..sarms/fixes      # what SARMS changed
git -C data/raw/REPO show sarms/fixes                      # the last fix in full
```

- **Keep it:** merge `sarms/fixes` like any other branch, or open a pull request from it. `--push` pushes the branch
  to your remote (you need write access).
- **Undo it:** `git revert <fix commit>`. On the next run SARMS reads the revert, **demotes** the rule (it keeps
  reporting the violation but never drafts that fix again), and records why.

## 7. Run it after every push

SARMS is meant to run after each push to the default branch. On a server or in CI, run the same command against
the checkout, for example:

```bash
uv run sarms run . --tests "python -m pytest -q" --template --dry-run
```

Start with `--dry-run` and read the decision records; drop it when you are happy for SARMS to land fixes on
`sarms/fixes`. The ledger in `data/` must persist between runs (it is how SARMS knows the history and its own past
actions).

## 8. Housekeeping and help

| Command | What it does |
| --- | --- |
| `uv run sarms clean https://github.com/OWNER/REPO.git --yes` | Deletes SARMS's clone and data for that repository (never the remote) |
| `uv run sarms mine REPO` / `uv run sarms certify-ledger REPO` | Run the first two stages on their own |
| `uv run sarms --help`, `uv run sarms run --help` | All options |
| `uv run pytest -q` | SARMS's own test suite, with a plain-language summary at the end |

**Common problems**

- *"No salt"* (only from the study tools in `tools/`): set `RMS_SALT` (step 1.3).
- *"cannot reach http://localhost:11434"*: start Ollama (`ollama serve`) or use `--template`.
- *Every fix stops at G3*: no `--tests`, or the test command fails on your unmodified code; run it yourself first.
- *A run takes long*: the first run mines the whole history; later runs reuse the ledger. Use `--every 50` or
  `--since` on very large histories.
- *Windows "filename too long" when cloning*: `git config --global core.longpaths true`.

What SARMS guarantees, and what it only measures, is explained in the paper and in
[`learned-rules.md`](learned-rules.md); the gate lines are specified in [`spec/gate.md`](spec/gate.md).
