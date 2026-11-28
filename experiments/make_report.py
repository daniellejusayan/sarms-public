"""One local HTML page to inspect every result by hand: experiments/report.html.

Run from the repository root (draft folders are relative to it):

    uv run --no-sync python experiments/make_report.py

For every planted violation: whether its planted test can judge a fix (precheck), each drafter's verdict, and per
attempt the model's stated strategy, the problems the gates found, G1 (violation gone / new violations), G3 (the exact
test command, exit code, output tail) and the patch itself, plus commands to replay it in a scratch worktree.
For every repo with real violations: the test-suite baseline and links to the full pytest logs.
"""
from __future__ import annotations

import csv
import html
import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SARMS = Path.cwd().resolve()
DRAFTERS = [("qwen2.5-coder 7B", "ollama:qwen2.5-coder:latest"), ("template", "template"), ("oracle", "oracle")]
ENV_SUBJECTS = {"faststream", "gt4py", "kopf", "MSS", "nilearn"}
GATE_NAME = {"ollama:qwen2.5-coder:latest": "qwen", "template": "template", "oracle": "oracle"}
e = html.escape


def load(name):
    p = HERE / name
    return list(csv.DictReader(open(p, encoding="utf-8"))) if p.exists() else []


def verdict_badge(v):
    if not v or v == "n/a":
        return '<span class="b na">n/a</span>'
    ok = v.startswith("draft_passes")
    return f'<span class="b {"ok" if ok else "bad"}">{e("pass" if ok else "rejected")}</span> <small>{e(v)}</small>'


def attempt_html(d, a, draft_dir, repo, n, sha):
    parts = [f"<h5>attempt {e(str(a.get('n')))} &middot; {'passed' if a.get('pass') else 'rejected'}</h5>"]
    if a.get("reason"):
        parts.append(f"<p><b>drafter's strategy:</b> {e(str(a['reason']))}</p>")
    if a.get("files"):
        parts.append(f"<p><b>files changed:</b> {e(', '.join(a['files']))}</p>")
    if a.get("problems"):
        parts.append("<p><b>why the gates rejected it:</b></p><ul>" + "".join(f"<li>{e(str(p))}</li>" for p in a["problems"]) + "</ul>")
    g1 = a.get("g1")
    if g1:
        parts.append(f"<p><b>G1 (architecture check):</b> violation gone = {g1.get('violation_gone')}, "
                     f"new violations = {e(str(g1.get('new_violations')))}, "
                     f"violations before/after = {g1.get('violations_before')}/{g1.get('violations_after')}</p>")
    g3 = a.get("g3")
    if g3:
        parts.append(f"<p><b>G3 (tests):</b> {'pass' if g3.get('pass') else 'FAIL'} &middot; exit {g3.get('exit')} &middot; {g3.get('seconds')} s</p>"
                     f"<pre class='cmd'>{e(g3.get('command', ''))}</pre><pre>{e(g3.get('tail', '')[-4000:])}</pre>")
    patch = draft_dir / f"patch{a.get('n')}.diff"
    if patch.exists():
        parts.append(f"<details><summary>patch {e(str(a.get('n')))}</summary><pre class='diff'>{e(patch.read_text(encoding='utf-8', errors='replace')[:12000])}</pre></details>")
        if g3:
            wt = f"..\\check-{repo}-{n}"
            parts.append("<details><summary>replay this attempt yourself (PowerShell)</summary><pre class='cmd'>"
                         + e(f"cd C:\\Projects\\sarms\\data\\raw\\{repo}\n"
                             f"git worktree add --detach {wt} {sha}\n"
                             f"cd {wt}\n"
                             f"git apply \"{patch.resolve()}\"\n"
                             f"cmd /c '{g3.get('command', '')}'\n"
                             f"# clean up afterwards:\n"
                             f"cd C:\\Projects\\sarms\\data\\raw\\{repo}; git worktree remove --force {wt}")
                         + "</pre></details>")
    reply = draft_dir / f"reply{a.get('n')}.txt"
    if reply.exists():
        parts.append(f"<details><summary>model reply {e(str(a.get('n')))}</summary><pre>{e(reply.read_text(encoding='utf-8', errors='replace')[:8000])}</pre></details>")
    return "<div class='att'>" + "".join(parts) + "</div>"


def plant_section():
    with_tests = {(r["repo"], r["n"]): r for r in load("llm-fi-batch.csv")}
    no_tests = {(r["repo"], r["n"]): r for r in load("llm-fi-notests.csv")}
    pre = {(r["repo"], r["n"]): r for r in load("fi-test-precheck.csv")}
    gate = {(g["repo"], g["n"], g["drafter"]): g for g in load("fi-full-gate.csv")}
    suite = {(s["repo"], s["n"], s["drafter"]): s for s in load("fi-project-suite.csv")}
    out, counts = [], {k: [0, 0] for _, k in DRAFTERS}
    for key, r in with_tests.items():
        if r["kind"] == "control":
            continue
        repo, n = key
        env = repo in ENV_SUBJECTS or (repo == "abis-mapping" and n in ("3", "4"))
        if env and key in no_tests:
            r, tests = no_tests[key], "unavailable (environment)"
        elif r["tests"] != "on":
            tests = "unavailable (cannot install)"
        else:
            p = pre.get(key, {})
            tests = "on" if p.get("planted_test_at_plant") == "pass" else "on (plant breaks the code)"
        why = pre.get(key, {}).get("why", "")
        cells = []
        for _, col in DRAFTERS:
            v = r.get(col, "")
            if v and v != "n/a":
                counts[col][1] += 1
                counts[col][0] += v.startswith("draft_passes")
            cells.append(f"<td>{verdict_badge(v)}</td>")
        body = [f"<p><b>edge:</b> <code>{e(r['edge'])}</code> &middot; <b>rule kind:</b> {e(r['rule_kind'])} &middot; "
                f"<b>planted commit:</b> <code>{e(r['sha'])}</code> &middot; <b>detected:</b> {e(r['detected'])}</p>",
                f"<p><b>planted test on the planted commit (before any fix):</b> {e(pre.get(key, {}).get('planted_test_at_plant', 'not run'))} "
                f"<small>{e(why)}</small></p>"]
        for label, col in DRAFTERS:
            dd = r.get(col + "_dir")
            if not dd or not (SARMS / dd / "result.json").exists():
                continue
            d = json.loads((SARMS / dd / "result.json").read_text(encoding="utf-8"))
            body.append(f"<h4>{e(label)}: {e(d.get('verdict', ''))} after {d.get('tries')} tries, {d.get('seconds')} s</h4>")
            s = suite.get((repo, n, GATE_NAME.get(col, "")))
            if s:
                ok = s["suite_with_fix"] == "pass"
                body.append(f"<p><b>project's entire suite on the fix:</b> <span class='b {'ok' if ok else 'bad'}'>{e(s['suite_with_fix'])}</span> "
                            f"<small>{e(s['summary'])}"
                            + (f" · without the fix: {e(s['suite_at_plant_without_fix'])}" if s.get("suite_at_plant_without_fix") else "")
                            + f" · <a href='logs/fi-project-suite/{e(repo)}-{e(n)}-{e(GATE_NAME.get(col, ''))}.txt'>log</a></small></p>")
            g = gate.get((repo, n, GATE_NAME.get(col, "")))
            if g:
                lines = " ".join(f"G{i}={'✓' if g.get(f'G{i}') == 'True' else ('✗' if g.get(f'G{i}') == 'False' else '·')}" for i in range(9))
                rec = SARMS / g["decision"] if g.get("decision") else None
                body.append(f"<p><b>full gate G0–G8:</b> <span class='b {'ok' if g['verdict'] == 'accept' else 'bad'}'>{e(g['verdict'])}</span> "
                            f"{e(('stopped at ' + g['stopped_at']) if g.get('stopped_at') else '')} <small>{e(lines)} · tests: {e(g['tests'])}</small></p>"
                            + (f"<p><small>{e(g['why'])}</small></p>" if g.get("why") and g["why"] != '""' else "")
                            + (f"<details><summary>signed decision record</summary><pre>{e(rec.read_text(encoding='utf-8')[:8000])}</pre></details>"
                               if rec and rec.exists() else ""))
            body += [attempt_html(d, a, SARMS / dd, repo, n, d.get("sha", r["sha"])) for a in d.get("attempts", [])]
        out.append(f"<tr class='row' data-q='{e(repo.lower())} {e(r['kind'])} {e(tests)}'><td>{e(repo)}#{e(n)}</td><td>{e(r['kind'])}</td>"
                   f"<td>{e(tests)}</td>{''.join(cells)}</tr>"
                   f"<tr class='det'><td colspan='6'><details><summary>details</summary>{''.join(body)}</details></td></tr>")
    summary = " &middot; ".join(f"{e(l)}: <b>{counts[c][0]}</b>/{counts[c][1]} drafted plants pass" for l, c in DRAFTERS)
    return summary, "".join(out)


def baseline_section():
    rows = load("real-baseline.csv")
    out = []
    for r in rows:
        logdir = HERE / "logs" / "baseline" / r["repo"]
        links = " ".join(f"<a href='logs/baseline/{e(r['repo'])}/{e(p.name)}'>{e(p.stem)}</a>"
                         for p in sorted(logdir.glob("*.txt"))) if logdir.exists() else "<small>no logs (older run)</small>"
        g3 = r.get("g3_at_head", "")
        usable = "yes" if g3 == "pass" else "no"
        out.append(f"<tr><td>{e(r['repo'])}</td><td>{e(r['install'])}</td><td>{e(r['baseline'])}</td>"
                   f"<td>{e(r.get('failed_at_head', ''))}</td><td>{e(r.get('hung', ''))}</td><td>{e(r.get('broken_files', ''))}</td>"
                   f"<td>{e(r.get('pre_ignored', ''))}</td><td><span class='b {'ok' if usable == 'yes' else 'bad'}'>{usable}</span></td>"
                   f"<td><small>{e(r.get('summary', ''))}</small><br><small>{e(r.get('detail', ''))}</small></td><td>{links}</td></tr>")
    return "".join(out)


def real_section():
    import re
    rows = load("real-fix.csv")
    out = []
    for r in rows:
        logf = HERE / "logs" / "real-fix" / f"{r['repo']}.txt"
        dd = None
        if logf.exists() and r["edge"]:
            m = re.search(r"\[draft\] " + re.escape(r["edge"]) + r" .*?verdict: .*?-> (\S+)", logf.read_text(encoding="utf-8", errors="replace"), re.S)
            dd = SARMS / m.group(1) if m else None
        body = []
        if dd and (dd / "result.json").exists():
            d = json.loads((dd / "result.json").read_text(encoding="utf-8"))
            body.append(f"<h4>qwen2.5-coder 7B: {e(d.get('verdict', ''))} after {d.get('tries')} tries, {d.get('seconds')} s</h4>")
            body += [attempt_html(d, a, dd, r["repo"], "real", d.get("sha", "")) for a in d.get("attempts", [])]
        dec = r.get("decision")
        if dec and (SARMS / dec).exists():
            body.append(f"<details><summary>gate decision (G0-G8)</summary><pre>{e((SARMS / dec).read_text(encoding='utf-8', errors='replace')[:8000])}</pre></details>")
        ok = r["outcome"] in ("dry_run", "applied")
        out.append(f"<tr class='row' data-q='{e(r['repo'].lower())}'><td>{e(r['repo'])}</td><td><code>{e(r['edge'])}</code></td><td>{e(r['tests'])}</td>"
                   f"<td><span class='b {'ok' if ok else 'bad'}'>{'accepted (not applied: dry run)' if ok else 'no accepted fix'}</span> <small>{e(r['why'])}</small></td>"
                   f"<td><a href='logs/real-fix/{e(r['repo'])}.txt'>full log</a></td></tr>"
                   f"<tr class='det'><td colspan='5'><details><summary>details</summary>{''.join(body) or '<p>no draft folder found</p>'}</details></td></tr>")
    n_ok = sum(r["outcome"] in ("dry_run", "applied") for r in rows)
    return f"{n_ok} of {len(rows)} real violations got a fix that passed every gate", "".join(out)


def main():
    summary, plants = plant_section()
    real_summary, real_rows = real_section()
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SARMS test results</title><style>
:root{{--bg:#fbfbfa;--fg:#1d1d1b;--mute:#6b6b66;--line:#e3e2dd;--card:#fff;--ok:#1f7a4d;--okbg:#e3f3ea;--bad:#a3341f;--badbg:#f8e5e0;--code:#f3f2ee}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161615;--fg:#ecebe6;--mute:#9a9992;--line:#33322f;--card:#1e1e1c;--ok:#6fcf9b;--okbg:#173525;--bad:#f09a85;--badbg:#3b1f18;--code:#252522}}}}
body{{background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif;margin:0;padding:24px 16px;max-width:1200px;margin-inline:auto}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:17px;margin:32px 0 8px}} h4{{margin:16px 0 4px}} h5{{margin:8px 0 4px;color:var(--mute)}}
p.lead{{color:var(--mute);margin:0 0 16px}} table{{border-collapse:collapse;width:100%;background:var(--card)}}
th,td{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}} th{{font-weight:600;font-size:12px;color:var(--mute)}}
tr.det td{{border-bottom:2px solid var(--line);padding-top:0}} .wrap{{overflow-x:auto}}
.b{{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600}} .ok{{background:var(--okbg);color:var(--ok)}}
.bad{{background:var(--badbg);color:var(--bad)}} .na{{color:var(--mute)}} small{{color:var(--mute)}}
pre{{background:var(--code);padding:8px;overflow-x:auto;font-size:12px;white-space:pre-wrap;word-break:break-word;max-height:420px}}
pre.cmd{{border-left:3px solid var(--mute)}} .att{{border-left:2px solid var(--line);padding-left:12px;margin:8px 0}}
input{{padding:6px 10px;width:min(360px,100%);border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg)}}
code{{background:var(--code);padding:0 4px;border-radius:3px}} a{{color:inherit}}
</style></head><body>
<h1>SARMS test results</h1>
<p class="lead">Generated {time.strftime('%Y-%m-%d %H:%M')}. Rerun <code>make_report.py</code> to refresh. Every row opens to the raw evidence.</p>

<h2>Repo test suites (baseline for the real violations)</h2>
<p class="lead">A repo's tests can judge a fix only if the exact G3 command passes on the unmodified code (last column but one).
Tests that already fail, hang or cannot be imported at HEAD are left out; the lists are in each repo's <code>left-out</code> log.</p>
<div class="wrap"><table><tr><th>repo</th><th>install</th><th>suite at HEAD</th><th>failing tests left out</th><th>hung classes</th>
<th>unimportable files</th><th>files left out up front</th><th>usable for G3</th><th>pytest summary</th><th>full logs</th></tr>{baseline_section()}</table></div>

<h2>Real violations (sarms run --dry-run, qwen2.5-coder 7B)</h2>
<p class="lead">{real_summary}. Dry run: an accepted fix is recorded, never committed. Repos still running appear when the report is regenerated.</p>
<div class="wrap"><table><tr><th>repo</th><th>violation</th><th>tests</th><th>outcome</th><th>log</th></tr>{real_rows}</table></div>

<h2>Planted violations (fault injection)</h2>
<p class="lead">{summary}. "plant breaks the code" = the planted import causes a circular import, so the test fails until the fix is right.
"unavailable (environment)" = the planted test cannot pass even before any fix, so the plant was judged without tests.</p>
<input id="q" placeholder="filter: repo, kind (unused/helper/constant), unavailable..." oninput="f(this.value)">
<div class="wrap"><table><tr><th>plant</th><th>kind</th><th>tests</th>{''.join(f'<th>{e(l)}</th>' for l, _ in DRAFTERS)}</tr>{plants}</table></div>
<script>function f(q){{q=q.toLowerCase();document.querySelectorAll('tr.row').forEach(r=>{{const s=!q||r.dataset.q.includes(q)||r.textContent.toLowerCase().includes(q);r.style.display=s?'':'none';r.nextElementSibling.style.display=s?'':'none'}})}}</script>
</body></html>"""
    (HERE / "report.html").write_text(page, encoding="utf-8")
    print(f"wrote {HERE / 'report.html'}")


if __name__ == "__main__":
    main()
