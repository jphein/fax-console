#!/usr/bin/env bash
# local-gate.sh SHA — the merge gate for this repository, run on one of the maintainer's own Linux hosts.
# Run a trusted copy taken from the default branch, outside any git work tree (README); a full run refuses otherwise.
#
# GitHub Actions is off for the maintainer's repositories (2026-12-15), so the checks the retired
# .github/workflows/ci.yml ran on every push run here instead, from a FRESH clone at the named commit
# (never the working tree, which can hold untracked or ignored files the commit does not):
#   scrub            scripts/scrub-check.sh             nothing identifying in the tree
#   scrub-history    scripts/scrub-check.sh --history   nothing identifying in any commit, message, name, identity or tag
#   legacy-baseline  legacy/ unchanged since the baseline-2026-09-28 tag
#   isolation        scripts/sandbox-probe.sh            every isolation probe against the REAL bob-sandbox.sh and
#                                                         this host's bubblewrap (ci.yml's "sandbox" job), BEFORE
#                                                         any candidate test runs: a failure stops the gate there
#   tests            scripts/test.sh -rs                 pytest + ruff INSIDE the OS sandbox (scripts/bob-sandbox.sh)
# The tests never run unsandboxed here: a test suite executes whatever it contains, and this host is not a
# disposable runner. test.sh is the only path, exactly as on the workstation.
#
# The isolation step passes only when the probe script reaches its final summary line with exactly
# PROBE_EXPECT_OK probes as expected, no WRONG, and no skip but the declared Bob-CLI one (the gate never installs
# Bob), as the CI job asserted. Bump PROBE_EXPECT_OK when a probe is added; `--probe-verdict FILE` prints the
# verdict for a saved probe output (the tests drive it). Targets absent on this host make some probes vacuous
# (the PBX ssh block, the LAN and global-IPv6 ranges, the private deny-list): the probe script says which.
#
# The candidate's own scripts set up that sandbox, so a candidate that changes them could run anything on this
# host before the sandbox exists. The gate therefore refuses (exit 2), before running any script of the candidate,
# when the commit changes a LAUNCHER relative to the default branch: scripts/local-gate.sh, scripts/test.sh,
# scripts/bob-sandbox.sh, scripts/scrub-check.sh, scripts/bob_lock_check.py, scripts/sandbox-probe.sh (git
# compares them; none is run).
# A person reads that diff, then reruns with --launchers-reviewed; the GATE line names the changed launchers.
# Host-side Python always runs with -I (AGENTS.md), so no module in the caller's directory or the clone is imported.
#
# Fails closed, before any check runs, when the host cannot run the checks as CI did:
#   - pdftotext is missing while a PDF is in the history (CI installed poppler-utils for the scrub's PDF text scan);
#   - node is missing (the static-page test runs app.js under node; CI required it, so the gate does too);
#   - bubblewrap, `sudo -n systemd-run` or python3's venv module is missing (bob-sandbox.sh needs all three);
#   - tmux is missing (CI installed it for bob-run.sh's tmux-mode tests);
#   - ssh-agent is missing (the isolation step starts one, so the "agent is reachable" probe has a real agent).
# A skip of the node test or of a tmux test also fails the gate (CI required them; a skip would read as green).
#
# The sandbox binds Bob's npm package from $HOME. The gate never installs Bob: it runs test.sh with HOME set to a
# directory of its own that holds an empty placeholder at that path (bound, never run; CI did the same).
#
# Prints one line per step, then `GATE ok at <sha> on <host> …` or `GATE FAIL at <sha> on <host> …`.
# Exit 0 only when every step passed · 1 a step failed · 2 the host cannot run the gate, or launchers changed
# without --launchers-reviewed · 64 usage.
#
# Not covered (ci.yml had it): the Python 3.10/3.12/3.14 matrix (this runs the host's python3; the GATE line
# names its version).
set -u
PROBE_EXPECT_OK=56   # ci.yml's EXPECT_OK: every probe but the declared Bob-CLI skip and the owner-home block
OWNER_TARGETS=(.ssh .claude Projects/fax .config/fax-console/scrub-deny.txt)   # the owner-home block, each exactly once
BOB_SKIP='the bob CLI starts'
probe_verdict() {  # probe_verdict FILE: one `isolation rc=N :: …` line; 0 only for the exact expected result
  # The owner's real home (xreview r5): each of its 4 targets is probed (must fail) or printed absent, never
  # anything else, so the expected count is PROBE_EXPECT_OK plus the targets probed on this host.
  local f=$1 ok wrong skips nskip why="" oprobed oabsent aother want t n
  [ -s "$f" ] || { echo "isolation rc=1 :: no probe output"; return 1; }
  ok=$(grep -c '^ok ' "$f")
  wrong=$(grep -c '^WRONG' "$f")
  skips=$(grep '^skip' "$f")
  nskip=$(printf '%s' "$skips" | grep -c .)
  oprobed=$(grep -cE '^(ok|WRONG) +must fail  owner home: ' "$f")
  oabsent=$(grep -cE '^absent must fail  owner home: .* \(not on this host\)$' "$f")
  aother=$(grep '^absent' "$f" | grep -cvE '^absent must fail  owner home: .* \(not on this host\)$')
  want=$((PROBE_EXPECT_OK + oprobed))
  [ $((oprobed + oabsent)) -eq "${#OWNER_TARGETS[@]}" ] \
    || why="$why; $((oprobed + oabsent)) owner-home lines, not ${#OWNER_TARGETS[@]}"
  for t in "${OWNER_TARGETS[@]}"; do   # by name: a repeated or substituted target must not make up the count (xreview r6)
    n=$(grep -cxF -e "ok     must fail  owner home: $t" -e "WRONG  must fail  owner home: $t" \
          -e "absent must fail  owner home: $t (not on this host)" "$f")
    [ "$n" -eq 1 ] || why="$why; $n owner-home lines for $t, not 1"
  done
  [ "$aother" -eq 0 ] || why="$why; an absent line that is not an owner-home target"
  [ "$wrong" -eq 0 ] || why="$why; a probe came out WRONG"
  [ "$ok" -eq "$want" ] || why="$why; $ok as expected, not $want"
  { [ "$nskip" -eq 1 ] && printf '%s' "$skips" | grep -q "$BOB_SKIP"; } \
    || why="$why; only the Bob-CLI skip may skip, got $nskip skip(s)"
  grep -qx "sandbox-probe: $ok as expected, $wrong wrong" "$f" \
    || why="$why; no final summary line (the probe script did not reach its end)"
  if [ -z "$why" ]; then
    echo "isolation rc=0 :: $ok of $want probes as expected ($oprobed owner-home targets probed, $oabsent absent), WRONG 0, the Bob-CLI skip only"
    return 0
  fi
  echo "isolation rc=1 :: $ok of $want as expected, WRONG $wrong, skips $nskip${why}"
  return 1
}
probe_fixtures() {  # probe_fixtures DIR: harmless targets for the real-home probes, made and then checked
  # The four "must fail" real-home probes read $HOME_REAL/{.ssh,.claude,Projects/fax,<the deny-list>}. On a lane host
  # some of those do not exist at all, so a probe would pass vacuously (xreview r4); the gate makes its own, all
  # fictional, as ci.yml did, and refuses to run the probes unless every one exists outside the sandbox.
  local d=$1 t miss=""
  mkdir -p "$d/.ssh" "$d/.claude" "$d/Projects/fax" "$d/.config/fax-console" 2>/dev/null
  [ -e "$d/.ssh/placeholder" ] || : > "$d/.ssh/placeholder" 2>/dev/null
  [ -e "$d/.config/fax-console/scrub-deny.txt" ] \
    || printf 'zz-gate-placeholder-zz\n' > "$d/.config/fax-console/scrub-deny.txt" 2>/dev/null   # never a real value
  for t in .ssh .claude Projects/fax .config/fax-console/scrub-deny.txt; do
    { [ "$t" = .config/fax-console/scrub-deny.txt ] && [ -f "$d/$t" ]; } || { [ "$t" != .config/fax-console/scrub-deny.txt ] && [ -d "$d/$t" ]; } \
      || miss="$miss $t"
  done
  if [ -n "$miss" ]; then echo "isolation rc=1 :: probe targets missing outside the sandbox:$miss"; return 1; fi
  return 0
}
if [ "${1:-}" = --probe-fixtures ]; then
  [ $# -eq 2 ] || { echo "usage: local-gate.sh --probe-fixtures DIR" >&2; exit 64; }
  probe_fixtures "$2" && echo "probe fixtures ok in $2"; exit $?
fi
if [ "${1:-}" = --probe-verdict ]; then
  [ $# -eq 2 ] || { echo "usage: local-gate.sh --probe-verdict FILE" >&2; exit 64; }
  probe_verdict "$2"; exit $?
fi
# THE PRIVATE RULES (flow row 82803da2): the private deny-list holds short identifiers, so it travels only
# as the plain file, placed from the vault on the hosts that gate, never hashed (the rule is in the
# scrub-check.sh header). Where the list is absent the scrub steps run the generic rules only, and the GATE
# line says so: the private rules are then a separate run of scripts/scrub-check.sh and --history on a host
# that holds the list. --require-deny makes that impossible to miss.
#   local-gate.sh --deny-status        one line: whether the private rules run on this host (a count only)
#   local-gate.sh --require-deny SHA   refuse (exit 2) before anything else when this host has no list
# The preflight below and the two scrub steps (which run inside the clone) must read the SAME file, so an
# override must be absolute: a relative one would be counted here, in the caller's directory, and then looked
# for in the clone. The path is exported, so scrub-check.sh reads exactly the file counted here.
deny_path=${FAX_CONSOLE_SCRUB_DENY:-$HOME/.config/fax-console/scrub-deny.txt}
case $deny_path in
  /*) ;;
  *) echo "usage: FAX_CONSOLE_SCRUB_DENY must be an absolute path (the scrub steps run in the clone, not here)" >&2; exit 64 ;;
esac
export FAX_CONSOLE_SCRUB_DENY=$deny_path
deny_rules=0
[ -f "$deny_path" ] && deny_rules=$(grep -c -v -E '^[[:space:]]*(#|$)' "$deny_path" 2>/dev/null)
[[ "$deny_rules" =~ ^[0-9]+$ ]] || deny_rules=0
if [ "$deny_rules" -gt 0 ]; then
  deny_status="private rules: $deny_rules run on this host"
else
  deny_status="private rules: NOT run on this host (no deny-list): run the scrub on the host that holds it"
fi
if [ "${1:-}" = --deny-status ]; then echo "$deny_status"; exit 0; fi
require=(); reviewed=0
while :; do
  case "${1:-}" in
    --require-deny) require=(--require-deny); shift ;;
    --launchers-reviewed) reviewed=1; shift ;;
    *) break ;;
  esac
done
sha=${1:-}
case $sha in
  [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]*) ;;
  *) echo "usage: local-gate.sh [--require-deny] [--launchers-reviewed] SHA   (7 to 40 lowercase hex: the commit to gate) | local-gate.sh --deny-status" >&2; exit 64 ;;
esac
[ "${#sha}" -le 40 ] && [ -z "${sha//[0-9a-f]/}" ] || { echo "usage: local-gate.sh SHA (lowercase hex)" >&2; exit 64; }
if [ "${#require[@]}" -gt 0 ] && [ "$deny_rules" -eq 0 ]; then
  echo "GATE FAIL at $sha on a gate host: --require-deny and this host has no private deny-list ($deny_status)"
  exit 2
fi
src=${LOCAL_GATE_REPO:-https://github.com/jphein/fax-console.git}
# The GATE line is posted on a public PR as evidence, so it never names the machine (a house host name is
# exactly what the scrub forbids; 2026-12-18). Which host ran it belongs in the poster's own log.
host="a gate host"
# A gate inside a git work tree may be the candidate's own copy, which the candidate can rewrite: its launcher
# check would then guard nothing, its own invocation least of all (xreview r5). A full run comes only from a trusted
# copy outside any work tree, taken from the default branch (README); the GATE line names that copy by hash.
self=${BASH_SOURCE[0]:-}
[ -f "$self" ] || { echo "GATE FAIL at $sha on $host: run the gate from a file (a trusted copy), not from stdin" >&2; exit 2; }
self=$(readlink -f "$self")
if env -u GIT_DIR -u GIT_WORK_TREE git -C "$(dirname "$self")" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "GATE FAIL at $sha on $host: this gate sits inside a git work tree ($self); run a trusted copy taken from the default branch, outside any work tree (README)"
  exit 2
fi
gsum=$(sha256sum "$self" | cut -c1-12)
missing=()
command -v node >/dev/null || missing+=("node")
command -v bwrap >/dev/null || missing+=("bwrap")
sudo -n systemd-run --version >/dev/null 2>&1 || missing+=("sudo -n systemd-run")
command -v tmux >/dev/null || missing+=("tmux")
command -v ssh-agent >/dev/null || missing+=("ssh-agent")
python3 -I -c 'import venv, ensurepip' 2>/dev/null || missing+=("the venv and ensurepip modules")
base=${XDG_CACHE_HOME:-$HOME/.cache}/fax-console-gate
mkdir -p "$base" && work=$(mktemp -d "$base/run.XXXXXX") || { echo "GATE FAIL at $sha on $host: no work dir under $base" >&2; exit 2; }
trap 'chmod -R u+w "$work" 2>/dev/null; rm -rf "$work"' EXIT
# The clone sits alone in its own directory, away from the gate's HOME ($work/home): bob-sandbox.sh binds paths
# under $HOME at the same place, so a HOME next to the clone would show up beside it inside the sandbox and the
# "see the directory above the repo" probe would read a sibling (the first lane-host run, c6d22d6). A marker beside the clone makes
# that probe real on the host, as ci.yml's ../.sandbox-probe-sibling did.
mkdir -p "$work/tree" && : > "$work/tree/.sandbox-probe-sibling"
repo=$work/tree/repo
git clone -q "$src" "$repo" || { echo "GATE FAIL at $sha on $host: clone of $src failed"; exit 2; }
cd "$repo" || exit 2
git -c advice.detachedHead=false checkout -q "$sha" 2>/dev/null || { echo "GATE FAIL at $sha on $host: no such commit in $src"; exit 2; }
full=$(git rev-parse HEAD)
# The gate builds .venv itself, and `python3 -m venv` keeps what is already there, so a tracked .venv (a file, a dir
# or a symlink) would hand the host a candidate's own interpreter. Refuse before any step runs.
if [ -n "$(git ls-files -- .venv)" ] || [ -e .venv ] || [ -L .venv ]; then
  echo "GATE FAIL at $full on $host: the commit carries a .venv (the gate builds its own); remove it from the branch"; exit 2
fi
launchers=(scripts/local-gate.sh scripts/test.sh scripts/bob-sandbox.sh scripts/scrub-check.sh scripts/bob_lock_check.py
           scripts/sandbox-probe.sh)
defb=$(git symbolic-ref -q --short refs/remotes/origin/HEAD) || { echo "GATE FAIL at $full on $host: no default branch to compare the launchers with"; exit 2; }
changed=$(git diff --name-only "$defb" HEAD -- "${launchers[@]}" | tr '\n' ' ')
changed=${changed% }
if [ -n "$changed" ] && [ "$reviewed" -eq 0 ]; then
  echo "GATE FAIL at $full on $host: the commit changes launchers the gate would run outside the sandbox ($changed vs $defb); read that diff, then rerun with --launchers-reviewed"
  exit 2
fi
lnote=""; [ -z "$changed" ] || lnote="; launchers changed and reviewed by hand: $changed"
pdfs=$(git log --format= --name-only HEAD -- '*.pdf' '*.PDF' | grep -c .)
[ "$pdfs" -eq 0 ] || command -v pdftotext >/dev/null || missing+=("pdftotext ($pdfs PDF paths in history)")
if [ "${#missing[@]}" -gt 0 ]; then
  echo "GATE FAIL at $full on $host: this host cannot run the gate as CI did; missing: $(IFS=,; echo "${missing[*]}")"
  exit 2
fi
pyv=$(python3 -I -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')
rc=0
step() {  # step NAME CMD... : one line, the step's last two lines of output
  local name=$1 out r; shift
  out=$("$@" 2>&1); r=$?
  [ "$r" -eq 0 ] || rc=1
  printf '%s rc=%s :: %s\n' "$name" "$r" "$(printf '%s\n' "$out" | tail -n 2 | tr '\n' ' ' | cut -c1-240)"
  LAST_OUT=$out
}
step scrub bash scripts/scrub-check.sh "${require[@]}"
step scrub-history bash scripts/scrub-check.sh --history "${require[@]}"
step legacy-baseline git diff --exit-code baseline-2026-09-28 -- legacy/
# The repo's own venv (test.sh runs .venv/bin/python inside the sandbox), with the dev tools CI installed.
if ! { python3 -I -m venv .venv && .venv/bin/python -I -m pip install -q --disable-pip-version-check pytest "ruff==0.16.9"; } >"$work/venv.log" 2>&1; then
  echo "venv rc=1 :: $(tail -n 2 "$work/venv.log" | tr '\n' ' ' | cut -c1-240)"
  echo "GATE FAIL at $full on $host: the test venv could not be built"
  exit 2
fi
gh=$work/home
mkdir -p "$gh/.npm-global/lib/node_modules/bobshell/dist" && : > "$gh/.npm-global/lib/node_modules/bobshell/dist/bob.js"
# isolation: every probe against the real sandbox on this host, before any candidate test runs. Same fixtures as
# ci.yml's "sandbox" job where they live in the gate's own HOME (a global CLI dir for the "other global CLIs"
# probe; a real ssh-agent for the "agent is reachable" probe); nothing is created in the real home.
mkdir -p "$gh/.npm-global/lib/node_modules/@bitwarden"
if ! probe_fixtures "$work/realhome"; then
  echo "GATE FAIL at $full on $host (python $pyv)$lnote: the isolation probes have no real targets, so no candidate test ran"
  exit 1
fi
probe_out=$work/probe.out
(
  eval "$(ssh-agent -s)" >/dev/null 2>&1
  if [ -S "${SSH_AUTH_SOCK:-}" ]; then
    env -u PROBE_PBX_HOST -u PROBE_OWNER_HOME HOME="$gh" HOME_REAL="$work/realhome" SANDBOX_PROBE_CI=1 timeout 600 bash scripts/sandbox-probe.sh >"$probe_out" 2>&1
    r=$?
  else
    echo "WRONG  ssh-agent did not start: the agent probe would pass vacuously" >"$probe_out"; r=1
  fi
  [ -z "${SSH_AGENT_PID:-}" ] || kill "$SSH_AGENT_PID" 2>/dev/null
  exit "$r"
)
prc=$?
v=$(probe_verdict "$probe_out"); vrc=$?
echo "$v; probe script exit $prc"
if [ "$vrc" -ne 0 ] || [ "$prc" -ne 0 ]; then
  grep '^WRONG' "$probe_out" | head -n 5 | cut -c1-200
  echo "GATE FAIL at $full on $host (python $pyv)$lnote: the isolation probes failed, so no candidate test ran"
  exit 1
fi
step tests env HOME="$gh" bash scripts/test.sh -rs
if printf '%s\n' "$LAST_OUT" | grep -q 'SKIPPED.*node runs app.js'; then
  echo "tests-node rc=1 :: the static-page test was skipped (node not visible inside the sandbox); CI required it"
  rc=1
fi
if printf '%s\n' "$LAST_OUT" | grep -q 'SKIPPED.*needs tmux'; then
  echo "tests-tmux rc=1 :: a tmux-mode test was skipped (tmux not visible inside the sandbox); CI required it"
  rc=1
fi
if [ "$rc" -eq 0 ]; then
  echo "GATE ok at $full on $host (gate $gsum; python $pyv; pdftotext for $pdfs PDF paths): scrub, scrub-history, legacy-baseline, isolation, tests; $deny_status$lnote"
else
  echo "GATE FAIL at $full on $host (gate $gsum; python $pyv; $deny_status)$lnote"
fi
exit "$rc"
