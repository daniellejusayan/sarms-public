"""One way to run a test command, used by the draft stage (G3 on the draft copy), G0 (the author's tests) and G3.

    from sarms.verify.runner import run_command
    res = run_command('set "PYTHONPATH=src" && "C:\\Python 3\\python.exe" -m pytest -q', cwd=tree, timeout=1800)
    res = run_command("python -m pytest -q", cwd=tree, timeout=600, extra_args=["tests/test_ui.py"])

Semantics, identical at every stage:
  - a command given as text runs through the platform shell (cmd.exe on Windows, /bin/sh elsewhere), so quoted
    paths with spaces, environment setup (`set "X=1" &&` / `X=1 cmd`) and chaining (`a && b`) behave as they do
    in a terminal; a command given as a list runs without a shell;
  - `extra_args` (e.g. the author's test files for G0) are quoted for that shell and appended;
  - the working directory is the candidate tree; the environment is the caller's, plus `env` overrides;
  - on timeout the whole process tree is killed (the shell's children included), so a hung suite cannot keep the
    pipes open and stall the gate; the result is then a failure with exit None.
Returns {"command", "exit", "pass", "seconds", "tail"}.
"""
from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time


def environment_fingerprint() -> str:
    """What decides how a test command behaves besides the command and the tree: interpreter and search paths.
    Two runs with the same command, tree id and fingerprint are the same trial."""
    import hashlib
    import json
    import sys
    keys = ("PATH", "PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME")
    return hashlib.sha256(json.dumps([sys.version, os.name] + [os.environ.get(k, "") for k in keys]).encode()).hexdigest()[:16]


def _quote(args):
    return subprocess.list2cmdline(list(args)) if os.name == "nt" else shlex.join(list(args))


def _kill_tree(p: subprocess.Popen):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            p.kill()


def run_command(cmd, cwd, timeout, extra_args=None, env=None, tail=3000) -> dict:
    if isinstance(cmd, str):
        full = cmd + (" " + _quote(extra_args) if extra_args else "")
        shell = True
    else:
        full = [*cmd, *(extra_args or [])]
        shell = False
    environ = {**os.environ, **(env or {})}
    t0 = time.time()
    p = subprocess.Popen(full, cwd=cwd, shell=shell, env=environ, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", start_new_session=(os.name != "nt"))
    try:
        out, _ = p.communicate(timeout=timeout)
        code = p.returncode
    except subprocess.TimeoutExpired:
        _kill_tree(p)
        out, _ = p.communicate()
        out = (out or "") + f"\n[stopped: exceeded the {timeout}s limit]"
        code = None
    return {"command": cmd if isinstance(cmd, str) and not extra_args else (full if isinstance(full, str) else _quote(full)),
            "exit": code, "pass": code == 0, "seconds": round(time.time() - t0, 1), "tail": (out or "")[-tail:],
            "environment": environment_fingerprint()}
