# Validation Guide: Report Advisories and Rewrite Detection

## Prerequisites

Run from the KUPer checkout root with `uv`, a supported Python interpreter, and cached pytest, Requests and PyYAML packages. Offline runs need no GitLab account or network service; collector and CLI/HTML tests use simulated transports, loopback fixtures, fake clocks, dummy credentials and scratch output. Do not opt in to live tests.

## Offline validation

After implementation, run the focused collector/advisory/transport/report suites, then the full default offline suite. Commands below were run during planning against the unchanged baseline; the new regressions must exist before these commands verify the feature.

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)" \
  tests/unit/test_advisories_and_rewrites.py tests/unit/test_gitlab_transport.py \
  tests/unit/test_report_html_safety.py tests/unit/test_kuper_unit.py \
  tests/e2e/test_offline_reporting_e2e.py

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"
```

Compare collector reads and terminal/HTML output with the [acceptance scenarios](spec.md), [data model](data-model.md) and [contract](contracts/advisories-and-rewrite-detection.md). Expected after implementation:

| Scenario | Verification |
| --- | --- |
| Advisory rendering and non-fatal behavior | Complete and verified-zero runs show identical advisories (type, path, branch, count, order) in terminal and HTML, omit the section when empty, keep complete status/exit 0 and preserve verified-zero wording; repeated occurrences aggregate as specified. |
| Reverse-range triggers and outcomes | Fast-forward produces no advisory; non-fast-forward confirms `history_rewrite`; repeated identical reverse checks reuse cache without request; skipped trigger conditions issue zero reverse reads; reverse failure maps to existing range gap with incomplete/exit 1. |
| Third-party rewrites | Verified range and creation-walk commits with non-matching author and matching committer stay excluded and count unique SHAs per project/branch; matching committer never qualifies; missing/malformed committer adds no gap/advisory; failed creation walk emits only its gap and no advisory. |
| Scope, retention, redaction and parity | Earlier pushed commits/dates survive later force-push; advisory path/branch render even with zero included rows while excludes/full scope/aliases remain absent; dummy credential and markup are redacted/literal in terminal and HTML; excluded projects produce zero requests/advisories/gaps. |
| Request safety and live selection | Added reads are single-page same-origin GETs within the 3-per-second gate, never after terminal stop; no new endpoint families or diffs without `--report`; default suite deselects all live cases; `-m live_e2e` collects nine sandbox nodes and `-m live_e2e_readonly` one node offline. |

## Static checks before implementation review

Use the Black, isort, pylint and mypy commands from the [project's verification guide](../006-automated-live-e2e/quickstart.md), setting its `FILES` variable to changed Python files and putting reports in scratch. Record commands, exit statuses and new test counts separately from the planning baseline in [research](research.md#planning-evidence). Do not present baseline counts as feature verification.

## Separately authorized live gate

No live GitLab requests, sandbox writes, force-pushes or merges were performed during planning. Before claiming live feature behaviour, obtain explicit authorization for the opt-in `live_e2e` sandbox group with the credentials, target, cleanup and serial constraints from the [006 live contract](../006-automated-live-e2e/contracts/live-e2e.md), as amended by the [010 contract](contracts/advisories-and-rewrite-detection.md#live-e2e-amendment-006).

The sanctioned live additions are the 8th and 9th sandbox cases:

- **8th — force-push history rewrite**: create a fresh run-owned branch, write a known base push, then rewrite only that run-owned non-protected branch with the provided force-push helper using explicit lease/expected prior and result tips; confirm the Activity force-push event and independently read tips, run the guarded KUPer subprocess, and verify a complete exit-0 report with a `history_rewrite` advisory for the repository path and branch in terminal and HTML and the retained earlier row/date.
- **9th — rewritten third-party commit**: advance a run-owned branch with a commit authored by a non-primary email but committed by the primary accepted identity; verify the push Activity event and independently read commit fields, then check KUPer excludes the commit and reports a complete exit-0 result with the `rewritten_third_party_commits` advisory in terminal and HTML (verified-zero wording if no row qualifies).

Safety note: no live assertion may imply coverage change from advisories, display raw author/committer emails or token values, or use any force push outside the run-owned, non-protected, expected-tip branch allowance. All assertions use fresh GET evidence, existing subprocess guards, cleanup/reconciliation rules and fail without exposing credentials. If prerequisites are absent, skip/fail safely rather than fabricating evidence. Live execution remains unverified until operator authorization. Implementation status at feature convergence: both cases are authored under `@pytest.mark.live_e2e` and collect-only verified offline (`9/12` sandbox collection); neither case has been executed and this gate is recorded as **pending/unverified**, not passed.
