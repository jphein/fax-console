"""Positive and negative controls for the generic rules of scripts/scrub-check.sh (drift-gems).

CI runs only the generic rules (the private deny-list never leaves the workstation), so they are
the whole gate for anything that reaches GitHub without the local hooks. Every rule has text it
must catch and ordinary text (mostly code) it must pass: a rule that silently stops matching, or
starts flagging ordinary code, fails here. Dirty values are assembled at runtime with j(), so
this file passes the scrub itself.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "scrub-check.sh"


def j(*parts: str) -> str:
    return "".join(parts)


def scrub(text: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "CI": "1", "FAX_CONSOLE_SCRUB_DENY": "/nonexistent/scrub-deny.txt"}
    return subprocess.run(["bash", str(SCRIPT), "--stdin", "t"], input=text, env=env,
                          capture_output=True, text=True, check=False, timeout=60)


CAUGHT = [
    # credentials by shape
    ("credential", j("AKIA", "Z7QX2LMN4PRT8VWY")),
    ("credential", j("AIza", "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q")),
    ("credential", j("sk-ant-", "api03-a1B2c3D4e5F6g7H8")),
    ("credential", j("github_pat_", "11ABCDEFG0123456789_abcdefghij")),
    ("credential", j("ghp_", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8")),
    ("credential", j("Authorization: Bearer ", "a1B2c3D4e5F6g7H8i9J0k1L2")),
    ("credential", j("PuTTY-User-", "Key-File-3: ssh-ed25519")),
    ("credential", j('{"text": "env\\n', "BOB_API_KEY=", 'abcdef1234567"}')),    # after an escaped \n
    ("credential", j("sk-", "A1b2C3d4E5f6G7h8I9j0K1l2", "M3n4O5p6Q7r8S9t0U1v2W3x4")),   # legacy, 48
    ("credential", j("https://hooks.slack.com/", "services/T0FAKE00/B0FAKE00/",
                     "abcdefghijklmnop")),
    ("credential-assignment", j('api_token = "', 'q7Rf9LmZ2x"')),                         # Aurora's control
    ("credential-assignment", j('password = "', 'testing123"')),                 # a word, not a placeholder
    ("credential-assignment", j('VOIPMS_PASS = "', 'testpassword99"')),          # could be someone's (Aurora)
    ("credential-assignment", j("api_key = '", "yourdomain-9Qx7Lm2Pz'")),
    ("credential-assignment", j("password = ", "123456789")),                    # a number is a value
    ("credential-assignment", j("api_key = '", "test_9Qx7Lm2PzAbC'")),           # a test_ prefix, then a key
    # credential assignments
    ("credential-assignment", j('password="', 'hunter2hunter2"')),
    ("credential-assignment", j("DB_PASSWORD=", "hunter2hunter2")),
    ("credential-assignment", j('"password": "', 's3cr3tpassw0rd"')),
    ("credential-assignment", j("api_token: ", "s3cr3t-t0ken-value")),
    ("credential-assignment", j('self.password = "', 'hunter2hunter"')),
    ("credential-assignment", j("export VOIPMS_", "PASS=", "abcd1234")),
    # house-network shapes
    ("mac-address", j("00:1a:2b", ":3c:4d:5e")),
    ("mac-address", j("00-1A-2B", "-3C-4D-5E")),
    ("lan-hostname", j("ssh nas", ".lan")),
    ("lan-hostname", j("http://pbx.home", ".arpa:8080/")),
    ("lan-hostname", j("gw7.", "internal")),
    ("lan-hostname", j("the printer.", "localdomain.")),
    ("home-path", j("/home/", "alice/projects/fax")),
    ("home-path", j("/Users/", "alice/Desktop")),
    ("ipv6-ula", j("fd", "12:3456:789a::1")),
    ("ipv6-eui64", j("fe80::1a2b:", "3cff:fe4d:5e6f")),
    ("ipv6-eui64", j("2001:2:0:1::21a:2b", "ff:fe3c:4d5e")),    # any prefix (RFC 5180 benchmarking)
    ("email", j("mail alice", "@corp-mail.com")),
    ("email", j('"a\\n', 'alice@', 'corp-mail.com"')),                                  # after an escaped \n
    # subscriber-identity shapes (Aurora's 23:18 rule)
    ("imsi-imei-shape", j("31015", "0123456789")),                                  # an MCC prefix
    ("imsi-imei-shape", j("490154", "20323", "7518")),                                  # a Luhn IMEI
    # a digit run near a commit id is still a number; only a run INSIDE a full id is not (PR #6)
    ("phone-number", j("call ", "202", "555", "0299")),
    ("phone-number", j("fixed in c0ffee1, call ", "202", "555", "0299")),        # an id beside it
    ("phone-number", j("tel", "202", "555", "0299")),                            # glued to a word
    ("phone-number", j("c", "202", "555", "0299", "ab")),                        # abbreviated-id shape
    ("phone-number", j("CAFE", "202", "555", "0299", "BEEF" * 6, "CC")),         # uppercase: no git id
    ("phone-number", j("cafe", "202", "555", "0299", "beef" * 6, "ccc")),        # 41 hex: no git id
    ("phone-number", j("xcafe", "202", "555", "0299", "beef" * 6, "cc")),        # 40 hex glued to a word
    ("imsi-imei-shape", j("ab", "31015", "0123456789", "cdef" * 5, "abcd")),     # 41 hex: no git id
    ("phone-number", j('{"task_id":"', "ab", "202", "555", "0299", "cdef" * 5, 'a"}')),  # 33 hex
    # only this team's exact agent-id shape ("a" + 16 hex) is exempt: nothing near it is (#17, 2026-09-29)
    ("phone-number", j("b1df", "202", "555", "0299", "b9f")),                      # 17 hex, not an "a"
    ("phone-number", j("a1df", "202", "555", "0299", "b9fc")),                     # 18 hex
    ("phone-number", j("xa1df", "202", "555", "0299", "b9f")),                     # glued to a word
    ("phone-number", j("call", "202", "555", "0299", "now")),                      # glued in prose
    ("phone-number", j("(202) ", "555-", "0299")),                                  # formatted
    # a GitHub comment id is exempt only right after comment/cmt/# or in a github.com URL (2026-12-25): these are numbers
    ("phone-number", j("comment ", "202-", "555-", "0299")),                     # formatted after "comment"
    ("phone-number", j("comment ", "(202) ", "555-", "0299")),
    ("phone-number", j("comments 1 and ", "202", "555", "0299")),                # not right after the word
    ("phone-number", j("#", "202", "555", "0299", "x")),                         # glued to a word after
    ("phone-number", j("comment ", "202", "555", "0299", "x")),                  # glued after, even after the word
    ("phone-number", j("recomment ", "202", "555", "0299")),                     # the word inside another word
    ("phone-number", j("https://example.com/c/", "202", "555", "0299")),         # a URL, not github.com
    # a bare "#" or any github.com path is no comment anchor (fax-console#52 review r1): these stay numbers
    ("phone-number", j("call #", "202", "555", "0299")),
    ("phone-number", j("# ", "202", "555", "0299")),
    ("phone-number", j("merged after #", "202", "555", "0299")),
    ("phone-number", j("https://example.com/p#", "202", "555", "0299")),
    ("phone-number", j("https://github.com/search?q=", "202", "555", "0299")),
    ("phone-number", j("https://github.com/o/r/blob/main/x#L", "202", "555", "0299")),
]

PASSED = [
    # ordinary code that names secrets without holding one
    "client = Client(api_key=api_key)",
    "def login(password=password): ...",
    "class Settings: password: SecretStr",
    "password: str | None = None",
    'token = os.environ["BOB_API_KEY"]',
    "password = getpass.getpass()",
    'PATH_TOKEN = re.compile(r"x")',
    "resp = llm(max_tokens=4096)",
    '{"usage": {"input_tokens": 123456, "output_tokens": 7890123}}',          # counts, not secrets
    "PASSWORD_HASH_ITERATIONS = 600000; TOKEN_BUCKET_SIZE = 100000",          # numbers about a secret
    "TOKEN_TTL=604800",
    "bypass=True; compass = north",
    '{"api_key": "***"}',
    "PASSWORD=${PASSWORD}",
    'token_url = "https://auth.example.com/token"',
    "SECRET_FILE=~/.config/fax-console/secret",
    "password = None",
    'write_token = "test-token"; secret = "test-secret-token-abc123"; token = "wrong-token"',  # Bob's fakes
    'token_type = "bearer"; secret_name = "db-password"; password_field = "pw"',               # descriptors
    "AKIAIOSFODNN7EXAMPLE",                                  # AWS's documented example key
    # addresses and names that identify nothing
    "00:00:5e:00:53:01 and ff:ff:ff:ff:ff:ff at 12:34:56",  # RFC 7042 documentation MAC
    "if args.lan and self.internal: pkg.internal.util()",
    "curl http://metadata.google.internal/computeMetadata",
    "x.lan() and a.lan",
    "/home/bob/.bob /home/runner/work /home/linuxbrew/.linuxbrew /home/$(id -un)/.ssh /home/<user>",
    "deny fc00::/7 fd00::/8 fe80::/10 and 2001:db8::1a2b:3cff:fe4d:5e6f",
    "fe80::1 and 2001:db8::1",
    "0xfd12: 3",
    # numbers that only look like numbers of people
    "limits 4294967295 and 2147483647",
    "a made-up 120255501001234",
    "the fictional 202-555-0142",
    # decorators and escapes (Aurora's 23:18 controls)
    "+@pytest.fixture",
    "@pytest.fixture(scope='module')",
    # full git object ids hold digit runs by chance: GitHub's pull_request merge message tripped the
    # phone rule on one (the Oracle, PR #6, 2026-09-29); 40 hex is SHA-1, 64 is SHA-256
    j("Merge cafe", "202", "555", "0299", "beef" * 6, "cc into ", "0123abcd" * 5),
    j("This reverts commit ", "cafe", "202", "555", "0299", "beef" * 6, "cc."),
    # this team's agent ids ("a" + 16 lowercase hex): reviews cite them, and #17's squash message tripped the
    # phone rule on a digit run inside one. Fictional digits here, never a real id.
    j("reviewed by the Oracle ", "a1df", "202", "555", "0299", "b9f", "."),
    j("(agent ", "a", "202", "555", "0299", "cdef12", ")"),
    j("https://github.com/o/r/commit/", "ab", "31015", "0123456789", "cdef" * 5, "abc"),   # IMSI shape
    j('    "', "cafe", "202", "555", "0299", "beef" * 12, 'cc": "a 64-hex id",'),
    j('{"type":"result","task_id":"', "ab", "202", "555", "0299", "cdef" * 5, '"}'),   # Bob's 32 hex
    # GitHub comment ids are ten digits: a merged-by note names the stamp, gate and review comments (cc#536,
    # 2026-12-25). Exempt right after "comment"/"cmt", after "#", or at the end of a github.com URL path.
    j("Oracle comment ", "202", "555", "0299", "."),
    j("(gate cmt ", "202", "555", "0299", ")"),
    j("https://github.com/o/r/pull/5#discussion_r", "202", "555", "0299"),
    j("https://github.com/o/r/pull/5#pullrequestreview-", "202", "555", "0299"),
    j("gh api repos/o/r/pulls/comments/", "202", "555", "0299"),
    j("https://github.com/o/r/pull/5#issuecomment-", "202", "555", "0299"),
    j("https://api.github.com/repos/o/r/issues/comments/", "202", "555", "0299", " ok"),
]


@pytest.mark.parametrize("rule,text", CAUGHT, ids=[f"{r}-{i}" for i, (r, _) in enumerate(CAUGHT)])
def test_rule_fires(rule, text):
    r = scrub(text)
    assert r.returncode == 1 and f"[{rule}]" in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("text", PASSED, ids=range(len(PASSED)))
def test_ordinary_text_passes(text):
    r = scrub(text)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("name,text", [
    ("app.env", j("password=", "hunter22xyz\n")),
    ("settings.ini", j("[db]\npassword = ", "hunterhunter\n")),
    ("app.yaml", j("service:\n  token: ", "abcdef123456ghij\n")),
])
def test_in_config_files_an_unquoted_value_is_a_literal(tmp_path, name, text):
    (tmp_path / name).write_text(text, encoding="utf-8")
    env = {**os.environ, "CI": "1", "FAX_CONSOLE_SCRUB_DENY": "/nonexistent/scrub-deny.txt"}
    run = [str(SCRIPT), "--paths", str(tmp_path / name)]
    r = subprocess.run(["bash", *run], env=env, capture_output=True, text=True, check=False, timeout=60)
    assert r.returncode == 1 and "[credential-assignment]" in r.stdout
    (tmp_path / "same.py").write_text(text.replace("[db]\n", ""), encoding="utf-8")   # in code, a name
    r = subprocess.run(["bash", str(SCRIPT), "--paths", str(tmp_path / "same.py")], env=env,
                       capture_output=True, text=True, check=False, timeout=60)
    assert r.returncode == 0, r.stdout


@pytest.mark.parametrize("line", [
    "a" * 200_000 + "@",                            # the e-mail rule without its look-behind: quadratic
    "a." * 100_000,
    "pass" * 50_000,                                # the assignment rule's key scan
    "ab:" * 66_000,                                 # MAC / IPv6 shapes
    "1" * 200_000,                                  # phone / IMSI shapes
    "x-" * 100_000 + ".lan",
    j("cafe", "202", "555", "0299", "beef" * 6, "cc ") * 5_000,   # every match is inside an id
], ids=["email-run", "dots", "pass", "hex-colons", "digits", "hyphens-lan", "object-ids"])
def test_long_lines_scan_in_linear_time(line):
    t = time.monotonic()
    scrub(line)
    assert time.monotonic() - t < 5.0               # quadratic at 200K characters takes minutes


def _stream(tmp_path, *events):
    """A Bob Shell stream recording, one event per line, scanned with --paths."""
    import json
    path = tmp_path / "99-plant.jsonl"
    lines = [e if isinstance(e, str) else json.dumps(e) for e in events]      # a str is a raw line
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env = {**os.environ, "CI": "1", "FAX_CONSOLE_SCRUB_DENY": "/nonexistent/scrub-deny.txt"}
    return subprocess.run(["bash", str(SCRIPT), "--paths", str(path)], env=env, capture_output=True,
                          text=True, check=False, timeout=60)


def _say(text, role="assistant"):
    return {"type": "message", "role": role, "content": text}


def test_a_number_split_across_stream_chunks_is_caught(tmp_path):
    """Bob streams a message in pieces, one event per line, and bob-watch shows them joined: a number split
    across two pieces is on no single line (the Oracle's run-6 replay, on #39)."""
    r = _stream(tmp_path, _say(j("I will call 303-", "86")), _say(j("7-5", "309 later.\n")))
    assert r.returncode == 1 and "99-plant.jsonl:1-2+joined: [phone-number]" in r.stdout, r.stdout


@pytest.mark.parametrize("events", [
    [_say(j("call 303-", "86")), {"type": "tool_use", "tool_name": "x", "parameters": {}},
     _say(j("7-5", "309\n"))],                                  # a tool call ends the message
    [_say(j("call 303-", "86")), _say(j("7-5", "309\n"), role="user")],     # another role
    [_say(j("202-555-", "01")), _say("23 is fiction.\n")],                  # the fiction block, split
])
def test_only_one_streamed_message_is_joined(tmp_path, events):
    r = _stream(tmp_path, *events)
    assert r.returncode == 0, r.stdout


@pytest.mark.parametrize("between", ["not json at all", "", "42", '["a", "list"]',
                                     {"type": "message", "role": "assistant", "content": 7}])
def test_the_run_ends_only_where_bob_watch_ends_it(tmp_path, between):
    """bob-watch keeps its buffer across a line that is not JSON, a blank line, a scalar and a list, and
    joins an int chunk as str(); so does the gate (the Oracle, on #41). Here the int chunk is the 7."""
    head, tail = (j("call 303-", "86"), j("-5", "309\n")) if isinstance(between, dict) else (
        j("call 303-", "86"), j("7-5", "309\n"))
    r = _stream(tmp_path, _say(head), between, _say(tail))
    assert r.returncode == 1 and "+joined: [phone-number]" in r.stdout, (between, r.stdout)


@pytest.mark.parametrize("text, caught", [
    (j("211-400-", "0000"), False),          # the three N11 test vectors Bob narrated in run 6, exactly
    (j("1-411-555-", "0000"), False),
    (j("911-555-", "0000"), False),
    (j("211-400-", "1234"), True),           # but not the rest of their area codes: no blanket N11 rule
    (j("9112", "345678"), True),             # a real mobile shape elsewhere (the Oracle's fuzz, on #41)
    (j("8112", "345678"), True),
    (j("+91 9112", "345678"), True),
])
def test_only_the_listed_n11_vectors_are_allowed(text, caught):
    r = scrub(text + "\n")
    assert (r.returncode == 1 and "[phone-number]" in r.stdout) == caught, (text, r.stdout)


def test_a_long_stream_scans_in_linear_time(tmp_path):
    """One message in many chunks. Copying the run list on every chunk made the join quadratic: 139 s at
    100K chunks against 15 s with an append (measured on the workstation, #41's follow-up). A fixed budget
    depends on the machine, so this compares two sizes: 4 times the chunks must take well under 16 times
    as long. Measured in the sandbox: 3.9x with the append (2.2 s, 8.5 s), 16.5x with the copy."""
    import json
    env = {**os.environ, "CI": "1", "FAX_CONSOLE_SCRUB_DENY": "/nonexistent/scrub-deny.txt"}
    chunk = json.dumps({"type": "message", "role": "assistant", "content": "ab "}) + "\n"

    def seconds(n):
        path = tmp_path / f"long-{n}.jsonl"
        path.write_text(chunk * n, encoding="utf-8")
        t = time.monotonic()
        r = subprocess.run(["bash", str(SCRIPT), "--paths", str(path)], env=env, capture_output=True,
                           text=True, check=False, timeout=300)
        assert r.returncode == 0, r.stdout
        return time.monotonic() - t

    small, large = seconds(25_000), seconds(100_000)
    assert large / small < 6.0, (small, large)
