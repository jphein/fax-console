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


def venv_repo(tmp_path: Path, marker: Path, link: bool = False) -> tuple[Path, str]:
    """A bare repo whose candidate commit tracks .venv (an executable .venv/bin/python that writes
    MARKER, or a .venv symlink), with no launcher changed."""
    work = tmp_path / "vwork"
    (work / "scripts").mkdir(parents=True)
    git(work, "init", "-q", "-b", "main")
    (work / "scripts" / "test.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    git(work, "add", "scripts/test.sh")
    git(work, "commit", "-q", "-m", "main")
    git(work, "checkout", "-q", "-b", "candidate")
    if link:
        (work / ".venv").symlink_to(tmp_path)
    else:
        py = work / ".venv" / "bin" / "python"
        py.parent.mkdir(parents=True)
        py.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
        py.chmod(0o755)
    git(work, "add", "-f", ".venv")
    git(work, "commit", "-q", "-m", "candidate tracks a .venv")
    sha = git(work, "rev-parse", "HEAD")
    bare = tmp_path / "vtoy.git"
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


def test_a_tracked_venv_is_refused_before_anything_runs(tmp_path):
    """xreview r2 on the deny gate: `python3 -m venv .venv` keeps a candidate's executable
    .venv/bin/python, which the gate then ran on the host. A commit that carries .venv is refused
    before any step."""
    marker = tmp_path / "venv-python-ran"
    repo, sha = venv_repo(tmp_path, marker)
    r = run_gate(sha, repo=repo, tmp_path=tmp_path)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "carries a .venv" in r.stdout
    assert not marker.exists()


def test_a_tracked_venv_symlink_is_refused(tmp_path):
    repo, sha = venv_repo(tmp_path, tmp_path / "m", link=True)
    r = run_gate(sha, repo=repo, tmp_path=tmp_path)
    assert r.returncode == 2 and "carries a .venv" in r.stdout, r.stdout + r.stderr


def launcher_repo(tmp_path: Path, path: str, marker: Path) -> tuple[Path, str]:
    """A bare repo whose candidate commit changes PATH (a script that writes MARKER when run)."""
    work = tmp_path / "lwork"
    (work / "scripts").mkdir(parents=True)
    git(work, "init", "-q", "-b", "main")
    (work / path).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    git(work, "add", path)
    git(work, "commit", "-q", "-m", "main")
    git(work, "checkout", "-q", "-b", "candidate")
    (work / path).write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
    git(work, "commit", "-q", "-am", f"candidate changes {path}")
    sha = git(work, "rev-parse", "HEAD")
    git(work, "checkout", "-q", "main")
    bare = tmp_path / "ltoy.git"
    git(tmp_path, "clone", "-q", "--bare", str(work), str(bare))
    return bare, sha


def test_the_isolation_probe_script_is_a_launcher(tmp_path):
    """xreview r3: the gate now runs scripts/sandbox-probe.sh on the host, outside the sandbox, so a
    candidate that changes it is refused like any other launcher until a person reviewed the diff."""
    marker = tmp_path / "probe-ran"
    repo, sha = launcher_repo(tmp_path, "scripts/sandbox-probe.sh", marker)
    r = run_gate(sha, repo=repo, tmp_path=tmp_path)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "changes launchers" in r.stdout and "scripts/sandbox-probe.sh" in r.stdout
    assert not marker.exists()


BOB_SKIP = "skip   must work  the bob CLI starts (CI: the proprietary Bob CLI is never installed there)"


def probe_output(ok: int, wrong: int = 0, skips: tuple[str, ...] = (BOB_SKIP,), summary: bool = True) -> str:
    lines = [f"ok     must fail  probe {i}" for i in range(ok)]
    lines += [f"WRONG  must fail  probe w{i}" for i in range(wrong)]
    lines += list(skips)
    if summary:
        lines.append(f"sandbox-probe: {ok} as expected, {wrong} wrong")
    return "\n".join(lines) + "\n"


def verdict(tmp_path: Path, text: str) -> subprocess.CompletedProcess:
    f = tmp_path / "probe.out"
    f.write_text(text, encoding="utf-8")
    return subprocess.run(["bash", str(GATE), "--probe-verdict", str(f)], capture_output=True, text=True,
                          check=False, timeout=30)


def expected_ok() -> int:
    m = re.search(r"^PROBE_EXPECT_OK=(\d+)", GATE.read_text(encoding="utf-8"), re.M)
    assert m, "the gate pins no probe count"
    return int(m.group(1))


def test_probe_verdict_passes_the_full_count_with_only_the_bob_skip(tmp_path):
    r = verdict(tmp_path, probe_output(expected_ok()))
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("isolation rc=0")


def test_probe_verdict_fails_on_a_wrong_probe(tmp_path):
    r = verdict(tmp_path, probe_output(expected_ok() - 1, wrong=1))
    assert r.returncode == 1 and "WRONG 1" in r.stdout, r.stdout + r.stderr


def test_probe_verdict_fails_when_a_probe_silently_stops_running(tmp_path):
    r = verdict(tmp_path, probe_output(expected_ok() - 1))
    assert r.returncode == 1, r.stdout + r.stderr


def test_probe_verdict_fails_without_the_final_summary_line(tmp_path):
    r = verdict(tmp_path, probe_output(expected_ok(), summary=False))
    assert r.returncode == 1 and "summary" in r.stdout, r.stdout + r.stderr


def test_probe_verdict_fails_on_any_skip_but_the_bob_cli(tmp_path):
    extra = "skip   must fail  write into scratch/ (not present here)"
    r = verdict(tmp_path, probe_output(expected_ok(), skips=(BOB_SKIP, extra)))
    assert r.returncode == 1 and "skip" in r.stdout, r.stdout + r.stderr
    r = verdict(tmp_path, probe_output(expected_ok(), skips=()))
    assert r.returncode == 1, r.stdout + r.stderr


def test_probe_verdict_fails_on_an_empty_or_missing_output(tmp_path):
    assert verdict(tmp_path, "").returncode == 1
    r = subprocess.run(["bash", str(GATE), "--probe-verdict", str(tmp_path / "nope")], capture_output=True,
                       text=True, check=False, timeout=30)
    assert r.returncode == 1


REAL_HOME_TARGETS = (".ssh", ".claude", "Projects/fax", ".config/fax-console/scrub-deny.txt")


def test_real_home_probes_resolve_their_targets_on_the_host():
    """xreview r4: the four real-home probes must name a target resolved on the HOST (HOME_REAL, else
    /home/<user>). Escaped, ${HOME_REAL} was expanded inside the sandbox, whose env is cleared, so it never
    redirected, and on a gate host where a target is absent the probe passed vacuously."""
    src = (Path(__file__).resolve().parents[1] / "scripts" / "sandbox-probe.sh").read_text(encoding="utf-8")
    assert re.search(r'^real=\$\{HOME_REAL:-/home/\$\(id -un\)\}$', src, re.M), "no host-side real home"
    for t in REAL_HOME_TARGETS:
        assert re.search(r'probe fail "[^"]+"\s+"(cat|ls) \$real/' + re.escape(t) + '"', src), t
    assert "\\${HOME_REAL" not in src


def test_probe_fixtures_make_every_real_home_target_exist(tmp_path):
    d = tmp_path / "realhome"
    r = subprocess.run(["bash", str(GATE), "--probe-fixtures", str(d)], capture_output=True, text=True,
                       check=False, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
    for t in REAL_HOME_TARGETS:
        assert (d / t).exists(), t
    assert "zz-" in (d / ".config/fax-console/scrub-deny.txt").read_text(encoding="utf-8")  # fictional only


def test_probe_fixtures_fail_when_a_target_cannot_exist(tmp_path):
    d = tmp_path / "realhome"
    d.mkdir()
    (d / "Projects").write_text("a file where a directory must be\n", encoding="utf-8")
    r = subprocess.run(["bash", str(GATE), "--probe-fixtures", str(d)], capture_output=True, text=True,
                       check=False, timeout=30)
    assert r.returncode == 1 and "Projects/fax" in r.stdout, r.stdout + r.stderr
