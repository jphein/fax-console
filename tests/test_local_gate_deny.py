"""scripts/local-gate.sh and the private deny-list (flow row 82803da2).

The private deny-list holds short identifiers, so it travels only as the plain file, placed from the
vault on the hosts that gate (see the rule in the scrub-check.sh header), never as hashes. A gate host
without it runs the generic rules only, and the GATE line must
say so, not just a stderr note: the private rules are then a separate scrub run on the host that
holds the list. --require-deny makes a host without the list refuse before anything else runs.
No clone happens in these tests: --deny-status answers from the list alone, and the
--require-deny refusal comes before the clone.
"""

from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path

GATE = Path(__file__).resolve().parents[1] / "scripts" / "local-gate.sh"
SCRUB = Path(__file__).resolve().parents[1] / "scripts" / "scrub-check.sh"


def gate(*args: str, deny: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "FAX_CONSOLE_SCRUB_DENY": deny, "LOCAL_GATE_REPO": "/nonexistent/fax-console.git"}
    return subprocess.run(["bash", str(GATE), *args], env=env, capture_output=True, text=True,
                          check=False, timeout=60)


def test_status_absent_list(tmp_path):
    r = gate("--deny-status", deny=str(tmp_path / "none.txt"))
    assert r.returncode == 0
    assert r.stdout.strip() == ("private rules: NOT run on this host (no deny-list): "
                                "run the scrub on the host that holds it")


def test_status_list_with_only_comments_counts_as_absent(tmp_path):
    p = tmp_path / "deny.txt"
    p.write_text("# a comment\n\n   \n", encoding="utf-8")
    r = gate("--deny-status", deny=str(p))
    assert r.stdout.strip().startswith("private rules: NOT run on this host")


def test_status_present_list_counts_rules_never_prints_them(tmp_path):
    p = tmp_path / "deny.txt"
    p.write_text("# c\nzzqq-needle-one\n\nzzqq-needle-two\n", encoding="utf-8")
    r = gate("--deny-status", deny=str(p))
    assert r.returncode == 0
    assert r.stdout.strip() == "private rules: 2 run on this host"
    assert "zzqq" not in r.stdout + r.stderr


def test_require_deny_refuses_before_the_clone(tmp_path):
    r = gate("--require-deny", "a83bcb8", deny=str(tmp_path / "none.txt"))
    assert r.returncode == 2
    assert "GATE FAIL at a83bcb8" in r.stdout
    assert "private deny-list" in r.stdout
    assert "clone" not in r.stdout + r.stderr


def test_usage_still_refuses_a_bad_sha(tmp_path):
    assert gate("--require-deny", "XYZ", deny=str(tmp_path / "none.txt")).returncode == 64
    assert gate("nothex!", deny=str(tmp_path / "none.txt")).returncode == 64


def test_scrub_header_states_the_hashing_rule():
    head = SCRUB.read_text(encoding="utf-8").split("set -euo pipefail", 1)[0]
    assert "at least 20 characters" not in head  # length and classes are not entropy (review round 1)
    assert "generated at random with at least" in head and "128 bits of entropy" in head
    assert "Length and character classes never qualify" in head
    assert "Structured identifiers" in head
    # 2026-12-20: the owner placed the plain list on the gate hosts from the vault; hashes stay ruled out
    assert "stays on the one host" not in head
    assert "placed from the vault" in head and "never as hashes" in head


def test_relative_deny_override_is_refused(tmp_path, monkeypatch):
    # counted here but looked for in the clone: a relative override would report rules that never ran
    (tmp_path / "deny.txt").write_text("zzqq-needle\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for args in (("--deny-status",), ("--require-deny", "a83bcb8"), ("a83bcb8",)):
        r = gate(*args, deny="deny.txt")
        assert r.returncode == 64, (args, r.stdout, r.stderr)
        assert "must be an absolute path" in r.stderr
        assert "private rules: 1" not in r.stdout
        assert "zzqq" not in r.stdout + r.stderr


def test_absolute_deny_override_is_exported_to_the_scrub_steps():
    src = GATE.read_text(encoding="utf-8")
    assert "export FAX_CONSOLE_SCRUB_DENY=$deny_path" in src
    assert src.index("export FAX_CONSOLE_SCRUB_DENY") < src.index('cd "$repo"')


def test_gate_lines_never_name_the_machine(tmp_path):
    # the GATE line is posted on a public PR as evidence: a house host name in it is a leak (2026-12-18)
    r = gate("--require-deny", "a83bcb8", deny=str(tmp_path / "none.txt"))
    host = socket.gethostname()
    assert host and host not in r.stdout + r.stderr
    assert "on a gate host" in r.stdout
