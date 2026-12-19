"""scripts/local-gate.sh: what it runs on the host before the sandbox exists.

The gate host is not disposable, so the candidate's own launcher scripts (the ones that build the
sandbox) are never run when the commit changes them, unless a person reviewed that diff and said so
with --launchers-reviewed. Host-side Python always runs with -I (AGENTS.md). tmux is required, and a
tmux-mode test that skipped fails the gate, as CI required it.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

GATE = Path(__file__).resolve().parents[1] / "scripts" / "local-gate.sh"


def git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


def toy_repo(tmp_path: Path, marker: Path) -> tuple[Path, str]:
    """A bare repo whose main has a harmless test.sh, and a branch commit whose test.sh writes MARKER."""
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    git(work, "init", "-q", "-b", "main")
    (work / "scripts" / "test.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    git(work, "add", "scripts/test.sh")
    git(work, "commit", "-q", "-m", "main")
    git(work, "checkout", "-q", "-b", "candidate")
    (work / "scripts" / "test.sh").write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
    git(work, "commit", "-q", "-am", "candidate changes a launcher")
    sha = git(work, "rev-parse", "HEAD")
    git(work, "checkout", "-q", "main")
    bare = tmp_path / "toy.git"
    git(tmp_path, "clone", "-q", "--bare", str(work), str(bare))
    return bare, sha


def run_gate(*args: str, repo: Path, tmp_path: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "LOCAL_GATE_REPO": str(repo), "XDG_CACHE_HOME": str(tmp_path / "cache")}
    return subprocess.run(["bash", str(GATE), *args], env=env, capture_output=True, text=True,
                          check=False, timeout=120)


def test_changed_launcher_refuses_before_running_any_candidate_script(tmp_path):
    marker = tmp_path / "candidate-ran"
    repo, sha = toy_repo(tmp_path, marker)
    r = run_gate(sha, repo=repo, tmp_path=tmp_path)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "changes launchers" in r.stdout
    assert "scripts/test.sh" in r.stdout
    assert "--launchers-reviewed" in r.stdout
    assert not marker.exists()


def test_launchers_reviewed_is_a_flag_before_the_sha(tmp_path):
    repo, _ = toy_repo(tmp_path, tmp_path / "m")
    assert run_gate("--launchers-reviewed", "nothex!", repo=repo, tmp_path=tmp_path).returncode == 64


def test_every_host_side_python_runs_isolated():
    body = "\n".join(line for line in GATE.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("#"))
    calls = re.findall(r"(?:python3|\.venv/bin/python)\s+(\S+)", body)
    assert calls, "no python call found: the check would be blind"
    assert all(flag == "-I" for flag in calls), calls


def test_tmux_is_required_and_its_skip_fails_the_gate():
    src = GATE.read_text(encoding="utf-8")
    assert 'command -v tmux >/dev/null || missing+=("tmux")' in src
    assert "SKIPPED.*needs tmux" in src
    tests = (Path(__file__).resolve().parent / "test_bob_run.py").read_text(encoding="utf-8")
    assert 'reason="needs tmux"' in tests  # the reason the gate greps for is the one the tests give
