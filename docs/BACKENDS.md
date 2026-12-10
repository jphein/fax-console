# fax-console — outside backends

Tiered backlog of every outside source or service this project talks to (rule: every project with outside sources keeps this file).
Status: live · planned · idea. Account/plan: what it needs. Caveats: rights/terms. Token: the credential the call needs (name the vault item or the kind, never a value). Token-less by: a route that needs no credential, or "unclear".

| tier | backend | what for | account / plan | caveats | status | Token | Token-less by |
|---|---|---|---|---|---|---|---|
| real API | voip.ms REST API, https://voip.ms/api/v1/rest.php | console status panel: balance, trunk registration and DID, polled on intervals of 300 s, 300 s and 3600 s | house sub-account 000000_house (faxconsole/voipms.py:42) | low-balance warning at $5.00 and a cache stale after 900 s (faxconsole/voipms.py:44-45); the api_password is scrubbed from output (faxconsole/voipms.py:85) | live | VOIPMS_USER and VOIPMS_PASS, read from a creds file by _voipms_creds (faxconsole/voipms.py:90-122); the file path is not named here | unclear |
| vendor | IBM Bob gateway, https://api.us-east.bob.ibm.com (the coding agent that built this repo) | build-time only: the gateway the sandbox is pinned to (scripts/bob-sandbox.sh:45); no Bob call found in faxconsole/ or faxcli/ | IBM Bob hackathon entry (README.md:5); account unclear | hackathon terms (README.md:153); the Bob share is reported at submission (README.md:117) | live (build time) | unclear (the gateway policy in /etc/bob/policy.json pins the URL, scripts/sandbox-probe.sh:146; no credential name in repo) | unclear |

## Where this came from

- voip.ms endpoint and intervals: faxconsole/voipms.py:40-45; the call is named at docs/analysis.md:113.
- voip.ms credential names (names only): faxconsole/voipms.py:112-122.
- voip.ms password scrub: faxconsole/voipms.py:74, 85.
- IBM Bob gateway pin: scripts/bob-sandbox.sh:45-46; scripts/bob_lock_check.py:38; scripts/sandbox-probe.sh:145-146.
- IBM Bob hackathon context: README.md:5, README.md:117, README.md:153.

Skeleton written 2026-12-10 from the repo's own files only; unclear cells are for the owner.
