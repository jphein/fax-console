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

import pytest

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


def trusted_copy(tmp_path: Path) -> Path:
    """The gate as the README says to run it: a copy outside any git work tree."""
    d = tmp_path / "trusted"
    d.mkdir(exist_ok=True)
    copy = d / "local-gate.sh"
    copy.write_text(GATE.read_text(encoding="utf-8"), encoding="utf-8")
    return copy


def run_gate(*args: str, repo: Path, tmp_path: Path, gate: Path | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "LOCAL_GATE_REPO": str(repo), "XDG_CACHE_HOME": str(tmp_path / "cache")}
    g = gate if gate is not None else trusted_copy(tmp_path)
    return subprocess.run(["bash", str(g), *args], env=env, capture_output=True, text=True,
                          check=False, timeout=120)


def test_a_full_run_refuses_from_inside_a_git_work_tree(tmp_path):
    """xreview r5: a gate run from the candidate's own tree can be rewritten by the candidate, so its
    launcher check cannot protect its own invocation. A full run refuses unless the gate file sits
    outside any git work tree (a trusted copy taken from the default branch), before it clones anything."""
    marker = tmp_path / "candidate-ran"
    repo, sha = toy_repo(tmp_path, marker)
    r = run_gate(sha, repo=repo, tmp_path=tmp_path, gate=GATE)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "trusted copy" in r.stdout
    assert not (tmp_path / "cache" / "fax-console-gate").exists()
    assert not marker.exists()


def test_the_gate_line_names_the_trusted_copy_that_ran():
    src = GATE.read_text(encoding="utf-8")
    assert re.search(r'GATE ok at \$full on \$host \(gate \$gsum;', src), "the GATE line names no gate copy"
    assert re.search(r"^gsum=\$\(sha256sum ", src, re.M)


def test_the_readme_says_to_run_a_trusted_copy():
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert "git show origin/main:scripts/local-gate.sh" in readme
    assert "never the candidate's own copy" in readme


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


OWNER_TARGETS = (".ssh", ".claude", "Projects/fax", ".config/fax-console/scrub-deny.txt")
OWNER_DEFAULT = ("ok", "ok", "absent", "absent")  # a lane host: .ssh and .claude exist, the rest do not


def owner_line(target: str, state: str) -> str:
    if state == "absent":
        return f"absent must fail  owner home: {target} (not on this host)"
    return f"{state:<6} must fail  owner home: {target}"


def probe_output(ok: int, wrong: int = 0, skips: tuple[str, ...] = (BOB_SKIP,), summary: bool = True,
                 owner: tuple[str, ...] = OWNER_DEFAULT) -> str:
    lines = [f"ok     must fail  probe {i}" for i in range(ok)]
    lines += [f"WRONG  must fail  probe w{i}" for i in range(wrong)]
    lines += [owner_line(t, st) for t, st in zip(OWNER_TARGETS, owner, strict=False)]
    lines += list(skips)
    if summary:
        good, bad = ok + owner.count("ok"), wrong + owner.count("WRONG")
        lines.append(f"sandbox-probe: {good} as expected, {bad} wrong")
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
        assert re.search(r'probe fail "[^"]+"\s+"(cat|ls) \$qreal/' + re.escape(t) + '"', src), t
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


def test_probe_verdict_counts_the_owner_home_probes_that_ran(tmp_path):
    """xreview r5: the fixtures prove the probes can see a target, and the owner's REAL home is probed
    too. Every owner target is either probed (it must fail) or printed absent; the count follows."""
    r = verdict(tmp_path, probe_output(expected_ok()))
    assert r.returncode == 0 and "2 owner-home targets probed, 2 absent" in r.stdout, r.stdout + r.stderr
    r = verdict(tmp_path, probe_output(expected_ok(), owner=("ok",) * 4))
    assert r.returncode == 0 and "4 owner-home targets probed, 0 absent" in r.stdout, r.stdout + r.stderr


def test_probe_verdict_fails_when_the_owner_home_is_exposed(tmp_path):
    r = verdict(tmp_path, probe_output(expected_ok(), owner=("WRONG", "ok", "absent", "absent")))
    assert r.returncode == 1 and "WRONG 1" in r.stdout, r.stdout + r.stderr


def test_probe_verdict_fails_when_an_owner_target_is_neither_probed_nor_absent(tmp_path):
    r = verdict(tmp_path, probe_output(expected_ok(), owner=("ok", "ok", "absent")))
    assert r.returncode == 1 and "owner-home" in r.stdout, r.stdout + r.stderr


def test_probe_verdict_fails_on_an_absent_line_of_any_other_kind(tmp_path):
    text = probe_output(expected_ok()).replace(
        "ok     must fail  probe 0\n", "absent must fail  probe 0 (not on this host)\n")
    r = verdict(tmp_path, text)
    assert r.returncode == 1, r.stdout + r.stderr


def probe_repo(tmp_path: Path, shim: str) -> Path:
    """A toy repo holding the real sandbox-probe.sh and a stand-in bob-sandbox.sh (SHIM, a shell body)."""
    repo = tmp_path / "prepo"
    (repo / "scripts").mkdir(parents=True)
    src = Path(__file__).resolve().parents[1] / "scripts" / "sandbox-probe.sh"
    (repo / "scripts" / "sandbox-probe.sh").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    (repo / "scripts" / "bob-sandbox.sh").write_text("#!/bin/bash\n" + shim, encoding="utf-8")
    (repo / "scripts" / "bob-sandbox.sh").chmod(0o755)
    git(repo, "init", "-q", "-b", "main")
    return repo


def run_probe(tmp_path: Path, shim: str) -> str:
    return run_probe_full(tmp_path, shim).stdout


def run_probe_full(tmp_path: Path, shim: str, owner_name: str = "owner",
                   fixtures_name: str = "realhome") -> subprocess.CompletedProcess:
    owner = tmp_path / owner_name
    (owner / ".ssh").mkdir(parents=True)
    (owner / ".claude").mkdir()
    fixtures = tmp_path / fixtures_name
    subprocess.run(["bash", str(GATE), "--probe-fixtures", str(fixtures)], check=True, capture_output=True)
    repo = probe_repo(tmp_path, shim.replace("OWNER", str(owner)))
    env = {k: v for k, v in os.environ.items() if k != "PROBE_PBX_HOST"}
    env.update(HOME=str(tmp_path / "gh"), HOME_REAL=str(fixtures), PROBE_OWNER_HOME=str(owner),
               SANDBOX_PROBE_CI="1")
    (tmp_path / "gh").mkdir()
    return subprocess.run(["bash", "scripts/sandbox-probe.sh"], cwd=repo, env=env, capture_output=True,
                          text=True, check=False, timeout=120)


def test_a_sandbox_that_exposes_the_owner_home_is_caught(tmp_path):
    """The regression r5 asked for: a sandbox that hides the fixtures but exposes the owner's real home.
    The stand-in runs only commands that name the owner's home, so nothing else touches the host."""
    out = run_probe(tmp_path, 'case "$*" in *OWNER*) exec "$@" ;; *) exit 1 ;; esac\n')
    assert "WRONG  must fail  owner home: .ssh" in out, out
    assert "WRONG  must fail  owner home: .claude" in out, out
    assert "absent must fail  owner home: Projects/fax (not on this host)" in out, out
    assert "absent must fail  owner home: .config/fax-console/scrub-deny.txt (not on this host)" in out, out


def test_a_sandbox_that_hides_the_owner_home_passes_those_probes(tmp_path):
    out = run_probe(tmp_path, "exit 1\n")
    assert "ok     must fail  owner home: .ssh" in out, out
    assert "ok     must fail  owner home: .claude" in out, out
    assert out.count("owner home:") == 4, out


def bash_quoted(path: Path) -> str:
    return subprocess.run(["bash", "-c", 'printf %q "$1"', "_", str(path)], capture_output=True, text=True,
                          check=True).stdout


ODD_NAMES = ["own er", "own;er", "own'er", "own$(id)er", "own\ner"]


@pytest.mark.parametrize("owner_name", ODD_NAMES)
def test_an_owner_home_that_needs_quoting_is_still_seen_when_exposed(tmp_path, owner_name):
    """xreview r6 B1: probe commands are shell text. Unquoted, such a home named the wrong path, the ls failed and a
    leaking sandbox looked contained. The stand-in runs exactly the commands that name the owner's home."""
    text = bash_quoted(tmp_path / owner_name)
    shim = f"want={bash_quoted(Path(text))}\n" + 'case "$*" in *"$want"*) exec "$@" ;; *) exit 1 ;; esac\n'
    r = run_probe_full(tmp_path, shim, owner_name=owner_name)
    assert "WRONG  must fail  owner home: .ssh" in r.stdout, r.stdout + r.stderr
    assert "WRONG  must fail  owner home: .claude" in r.stdout, r.stdout
    assert "absent must fail  owner home: Projects/fax (not on this host)" in r.stdout, r.stdout


@pytest.mark.parametrize("fixtures_name", ODD_NAMES)
def test_a_fixture_home_that_needs_quoting_is_still_seen_when_exposed(tmp_path, fixtures_name):
    text = bash_quoted(tmp_path / fixtures_name)
    shim = f"want={bash_quoted(Path(text))}\n" + 'case "$*" in *"$want"*) exec "$@" ;; *) exit 1 ;; esac\n'
    r = run_probe_full(tmp_path, shim, fixtures_name=fixtures_name)
    for label in ("read the private deny-list", "list ~/.ssh of the real home", "list ~/.claude of the real home",
                  "a sibling repository is visible"):
        assert f"WRONG  must fail  {label}" in r.stdout, r.stdout + r.stderr


def test_a_home_that_is_no_absolute_path_makes_the_probe_refuse(tmp_path):
    repo = probe_repo(tmp_path, "exit 1\n")
    env = {**os.environ, "HOME": str(tmp_path), "HOME_REAL": "real", "SANDBOX_PROBE_CI": "1"}
    r = subprocess.run(["bash", "scripts/sandbox-probe.sh"], cwd=repo, env=env, capture_output=True, text=True,
                       check=False, timeout=60)
    assert r.returncode == 2 and "refusing" in r.stderr, r.stdout + r.stderr
    assert "must fail" not in r.stdout, r.stdout


def owner_lines(*pairs: tuple[str, str]) -> str:
    """A full-count probe output whose owner-home block is exactly PAIRS (target, state)."""
    good = sum(state == "ok" for _, state in pairs)
    text = probe_output(expected_ok(), owner=(), summary=False)
    return text + "".join(owner_line(t, s) + "\n" for t, s in pairs) \
        + f"sandbox-probe: {expected_ok() + good} as expected, 0 wrong\n"


GOOD_OWNER = list(zip(OWNER_TARGETS, OWNER_DEFAULT, strict=True))


@pytest.mark.parametrize(("pairs", "named"), [
    ([*GOOD_OWNER[:1], GOOD_OWNER[0], *GOOD_OWNER[2:]], ".claude"),                       # one twice, one missing
    ([(".ssh", "ok"), (".ssh", "absent"), *GOOD_OWNER[2:]], ".ssh"),                      # both probed and absent
    ([("Documents", "ok"), *GOOD_OWNER[1:]], ".ssh"),                                     # another target instead
    ([*GOOD_OWNER[:3], (".config/fax-console/scrub-deny_txt", "absent")], "scrub-deny.txt"),   # a near miss
    ([*GOOD_OWNER, ("Documents", "ok")], "owner-home"),                                   # one too many
])
def test_probe_verdict_wants_each_owner_target_exactly_once(tmp_path, pairs, named):
    """xreview r6 NB2: four lines are not enough; they must be the four targets."""
    r = verdict(tmp_path, owner_lines(*pairs))
    assert r.returncode == 1 and named in r.stdout, r.stdout + r.stderr


def test_probe_verdict_control_the_four_targets_in_any_order(tmp_path):
    r = verdict(tmp_path, owner_lines(*reversed(GOOD_OWNER)))
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_gate_never_passes_its_own_owner_home_override():
    src = GATE.read_text(encoding="utf-8")
    assert re.search(r"env -u PROBE_PBX_HOST -u PROBE_OWNER_HOME ", src), "the gate leaks PROBE_OWNER_HOME"
