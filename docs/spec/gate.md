# Gate G0–G8 (spec v0, draft for D)

A checklist run by tools; no LLM. Lines run in this order, static lines first, and the first
failing line stops the run: nothing is applied, the deviation is still reported, and the
failure is counted as a verifier rejection. Each line names the evidence
the decision record must carry; a line without evidence is a fail. Thresholds live in
`.rms/policy.yaml` (owned by the architects through CODEOWNERS).

**Point 7 (21 Oct 2026): no human after the push.** The verdict `accept` means the kernel
applies the correction itself, as a follow-up commit of its own on the same branch, with the
decision record attached. No one is asked to accept, edit or re-visit anything; the author is
notified. Two lines make acting without asking safe and are never relaxed by policy: G0 (the
developer's change is kept) and G7 (one commit undoes the system's). Humans meet the system's
work afterwards, in `docs/architecture/log.md` and in the post-hoc audit
(evaluation-protocol.md); the audit can switch a correction class off in `policy.yaml`, which
is the only human control in the loop.

| Line | Passes when | Evidence field | Tool | Stage |
| --- | --- | --- | --- | --- |
| G0 | the author's functional change is kept: every added line is still present in the author's files or in a file the fix touched (a correct move of the author's code, also into a new module, is kept; dropping it is not), every top-level function and class the author added is still defined, no test file is touched, and the author's added tests pass | diff_lines_kept, missing_lines, author_definitions, definitions_missing, searched_files, author_tests | diff against the author's diff; AST of the author's files; the shared test runner | static |
| G1 | the Differ on the candidate shows strictly fewer violations and none new | differ_before, differ_after | import-linter, grimp, the Differ | static |
| G2 | no new cycle (an edge the fix added that lies on a cycle after the fix; a deletion can split a cycle but never create one), no hub fan-in growth, no new unassigned module | new_cycles (edge and cycle), new_unassigned, hub_growth | networkx; PyExamine as second opinion | static |
| G5 | no protected path touched; files and lines changed under the class cap | paths_touched, blast_radius | path filter, diff stats | static |
| G6 | the draft names the rule or ADR it serves and that rule is the one violated | rule_id | lookup in .rms/rules/ | static |
| G7 | one commit that git revert undoes cleanly | revert_dry_run | git | static |
| G3 | full suite green on the gate's own re-applied candidate | pytest_run_id, candidate_tree (or reused_draft_run) | the shared test runner (sarms.verify.runner) | trial |
| G4 | mutation score on the moved code not below the policy floor; recorded as `not_evaluated` when no mutation tool can run | mutmut_after, required | mutmut, diff-scoped | trial |
| G8 | contracts compile and pass in a clean CI run | ci_run_id | import-linter in a fresh job | trial |

The table is in execution order (all static lines, then the trials); the record still lists
G0 to G8 in numeric order.

## Line status, candidate identity and reuse (gate 0.2)

- Every line carries `status`: `pass`, `fail`, `not_evaluated` (the line could not run) or `not_reached` (an earlier
  line stopped the run). `pass` is `true` only for `pass`; a not-evaluated line is never recorded as passed.
- **G4 decision.** A not-evaluated G4 blocks the correction classes listed in `g4_required_for` (or every class when
  `g4_required: true`). Default: no class, because mutation testing cannot run on every platform (it never ran on the
  Windows evaluation machine). The record always states that G4 was not evaluated and whether the policy required it.
- **The candidate is data.** The patch is `git diff --cached --binary` taken through a throw-away index, so files the
  draft created are included with their contents; it is stored as bytes and applied with `git apply --index`, so line
  endings follow the repository's own rules (LF-only and CRLF checkouts alike). The draft step proves the saved patch
  alone recreates its candidate (same Git tree id) before handing it over; the gate records the tree id of its own
  re-applied candidate (`candidate_tree`), and the kernel refuses to land a commit whose tree differs from it.
- **One test runner.** The draft step, G0 and G3 run test commands through `sarms.verify.runner`: text commands go
  through the platform shell (quoted paths, environment setup, chaining), the working directory is the candidate, and
  a timeout kills the whole process tree.
- **Reuse only when provably unchanged.** G3 reuses the draft step's passing run only when the command, the candidate
  tree id and the environment fingerprint are identical (`g3_reuse_draft_run`, default true; the record says so). The
  Differ's results are reused only under a key covering the commit, the analysed tree, every rule file, the source
  setting and the checker code and versions (`sarms.differ.cache`; `SARMS_DIFFER_CACHE=0` disables it).
- **Timings.** `timings` in the record gives seconds per stage (outside the signature, like `seconds`).
- **One record per draft.** Records are `decisions/<sha>-<draft>.json`, so two violations judged on the same commit no
  longer overwrite each other's record.

## Decisions to write into .rms/policy.yaml this week

| Setting | Draft value | Why |
| --- | --- | --- |
| G4 mutation floor | not below the score at the author's commit, and at least 0.60 | the moved code must stay at least as well tested as it was |
| G4 when it cannot run | `not_evaluated`; blocks only the classes in `g4_required_for` (default: none) | mutation testing is unavailable on some platforms; the record must say so instead of claiming a pass |
| G5 protected paths | `.github/**`, `.rms/policy.yaml`, `CODEOWNERS`, the contract files (except for class record_amendment) | the system may not edit its own fence |
| G5 class caps | move_to_layer ≤ 10 files / 300 lines; route_through_port ≤ 15 / 500; record_amendment ≤ 3 / 120 | a conforming version should be a small, auditable change |
| G3 flaky tests | a test in the flakiness registry is re-run up to 2 times and is not G3 evidence on its own | same sha passing and failing is noise, not evidence |
| Apply | every correction class applies autonomously (`classes.<name>.enabled: true`); the audit may set a class to `false`, after which that class escalates instead of applying | point 7: no human in the post-push path; the audit is the only switch |
| Relocation (G1) | any new ADDITIONAL or INVERTED edge fails, even if the total falls | reduce, never relocate (kedro, Nov 2024: an exception moved from `parallel_runner` to `task`) |
