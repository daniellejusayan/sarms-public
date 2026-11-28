"""A readable results summary at the end of every pytest run: what each group of tests checks, what passed or
failed, and what the safer-fixes tests show. Add `--results-file PATH` to also save the summary as Markdown."""
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

# Tests never write a .salt into the repository: they use a fixed test salt unless a test sets its own.
os.environ.setdefault("RMS_SALT", "sarms-test-salt")

# What each reproducing test shows when it passes: the defect it guards against, in plain words.
FINDINGS = {
    "test_saved_patch_recreates_the_candidate_including_new_files":
        "The saved patch alone rebuilds the exact candidate that was tested (same Git tree), new files included.",
    "test_gate_applies_the_saved_patch_in_lf_and_crlf_repositories":
        "The gate applies the saved patch in both LF and CRLF repositories (it used to fail on Windows line endings).",
    "test_patch_round_trip_for_added_modified_deleted_renamed_and_binary_files":
        "Added, modified, deleted, renamed and binary files all survive the patch round trip.",
    "test_g0_accepts_a_behaviour_preserving_move_of_the_authors_code":
        "G0 accepts a fix that moves the author's code to another file (it used to refuse it as 'code dropped').",
    "test_g0_refuses_a_patch_that_drops_the_authors_code":
        "G0 still refuses a fix that deletes the author's code (the safety check was not weakened).",
    "test_g2_cycle_semantics":
        "G2 counts a cycle as new only when an edge the fix added is on a cycle (all five cases).",
    "test_gate_g2_passes_a_deletion_that_splits_a_cycle":
        "G2 passes a deletion that splits an import cycle (it used to report it as a new cycle).",
    "test_draft_stage_and_gate_run_test_commands_the_same_way":
        "The draft step and the gate run test commands through one shared runner.",
    "test_gate_g3_runs_shell_style_commands":
        "G3 runs shell-style test commands (the gate used to crash with FileNotFoundError).",
    "test_gate_reuses_the_draft_run_only_for_the_identical_trial":
        "G3 reuses an earlier test run only when command, tree and environment are identical.",
    "test_kernel_lands_exactly_the_tree_the_gate_verified":
        "The kernel refuses to commit anything other than the exact tree the gate verified.",
    "test_differ_cache_reuses_only_identical_inputs":
        "The Differ cache is reused only for identical inputs; any change to code or rules recomputes.",
    "test_g8_finds_a_src_layout_package_without_help_from_the_caller":
        "G8 finds src/-layout packages by itself (correct fixes used to be refused for SolarWindPy and usethis).",
    "test_g4_not_evaluated_is_never_recorded_as_passed":
        "A missing mutation tool is recorded as 'not_evaluated', never as a G4 pass.",
}

SCENARIO_TEXT = {
    "clean": "clean push -> nothing drafted, nothing committed",
    "unused": "unused forbidden import -> fixed, one revertible bot commit",
    "used": "forbidden import that is used -> escalated, nothing lands",
    "two": "two violations in one push -> two fixes, each revertible",
    "split": "deletion that splits a cycle -> accepted",
}

_results = []  # (file, test name, base name, outcome, seconds, short reason)
_start = time.time()


def pytest_addoption(parser):
    parser.addoption("--results-file", default=None, help="also write the results summary to this Markdown file")


def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        reason = ""
        if report.outcome == "failed":
            reason = str(getattr(report.longrepr, "reprcrash", None) and report.longrepr.reprcrash.message or report.longrepr)
        elif report.outcome == "skipped" and isinstance(report.longrepr, tuple):
            reason = report.longrepr[2]
        file, _, name = report.nodeid.partition("::")
        _results.append((file, name, name.split("[")[0], report.outcome, report.duration, reason.splitlines()[0][:150] if reason else ""))


def _area(file):
    """First line of the test file's docstring: what that group of tests checks."""
    try:
        text = Path(file).read_text(encoding="utf-8")
        doc = text.split('"""')[1].strip().splitlines()[0] if text.lstrip().startswith('"""') else ""
    except (OSError, IndexError):
        doc = ""
    doc = doc.rstrip(".").split(":")[0]
    return doc if len(doc) <= 80 else doc[:77] + "..."


def _scenario(name):
    if not name.startswith("test_simulated_push["):
        return None
    try:
        seed = int(name.split("[")[1].rstrip("]"))
        sys.path.insert(0, str(Path(__file__).parent))
        from test_simulation import scenario
        kind, eol, extra, author = scenario(seed)
        return f"seed {seed:2}: {SCENARIO_TEXT.get(kind, kind)} ({'LF' if eol else 'CRLF/auto'} repo, {len(extra)} extra modules, {author})"
    except Exception:
        return None


def _lines():
    icon = {"passed": "PASS", "failed": "FAIL", "skipped": "SKIP"}
    out = []
    total = defaultdict(int)
    for r in _results:
        total[r[3]] += 1
    out.append(f"SARMS test results: {total['passed']} passed, {total['failed']} failed, {total['skipped']} skipped "
               f"in {time.time() - _start:.0f} s")
    out.append("")
    out.append("By area:")
    groups = defaultdict(list)
    for r in _results:
        groups[r[0]].append(r)
    for file, rs in groups.items():
        p = sum(r[3] == "passed" for r in rs)
        mark = "PASS" if p == len([r for r in rs if r[3] != "skipped"]) else "FAIL"
        out.append(f"  [{mark}] {Path(file).name:32} {p:3}/{len(rs):<3} {_area(file)}")

    fixes = [r for r in _results if r[2] in FINDINGS]
    if fixes:
        out.append("")
        out.append("What the safer-fixes tests show (each one guards a defect found in the old code):")
        seen = set()
        for r in fixes:
            if r[2] in seen:
                continue
            seen.add(r[2])
            rs = [x for x in fixes if x[2] == r[2]]
            ok = all(x[3] == "passed" for x in rs)
            runs = f" ({len(rs)} variants)" if len(rs) > 1 else ""
            out.append(f"  [{'PASS' if ok else 'FAIL'}] {FINDINGS[r[2]]}{runs}")

    sims = [(r, _scenario(r[1])) for r in _results if r[1].startswith("test_simulated_push[")]
    if sims:
        out.append("")
        out.append("Whole-loop simulations (repository built from a fixed seed, kernel really commits):")
        for r, text in sims:
            out.append(f"  [{icon.get(r[3], r[3])}] {text or r[1]}  {r[4]:.1f} s")

    bad = [r for r in _results if r[3] != "passed"]
    if bad:
        out.append("")
        out.append("Not passed:")
        for r in bad:
            out.append(f"  [{icon.get(r[3], r[3])}] {r[0]}::{r[1]}")
            if r[5]:
                out.append(f"         {r[5]}")

    slow = sorted(_results, key=lambda r: -r[4])[:5]
    out.append("")
    out.append("Slowest tests: " + ", ".join(f"{r[1]} {r[4]:.1f} s" for r in slow))
    return out


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if not _results:
        return
    lines = _lines()
    terminalreporter.section("SARMS results summary")
    for line in lines:
        terminalreporter.write_line(line)
    path = config.getoption("--results-file")
    if path:
        Path(path).write_text("```\n" + "\n".join(lines) + "\n```\n", encoding="utf-8")
        terminalreporter.write_line(f"\nSummary saved to {Path(path).resolve()}")
