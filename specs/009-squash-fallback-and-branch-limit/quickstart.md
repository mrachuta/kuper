# Validation Guide: Squash/Merge Fallback and Expanded Branch-Creation Limit

## Prerequisites

Run from the KUPer checkout root with `uv`, a supported Python interpreter, and cached pytest, Requests and PyYAML packages. The offline runs need no GitLab account or network service; collector and CLI tests use simulated transports and loopback fixtures with dummy credentials, fake clocks and scratch output. Do not opt in to live tests.

## Offline validation

After implementation, run the focused collector and CLI/HTML suites, then the full default offline suite. The commands below were run during planning against the unchanged baseline; the new regressions must be added before these commands can verify the feature.

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)" \
  tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"
```

Compare collector reads and CLI/HTML output with the [acceptance scenarios](spec.md#user-scenarios--testing-mandatory), [data model](data-model.md), and [contract](contracts/squash-fallback.md). Expected after implementation:

| Scenario | Verification |
| --- | --- |
| Branch-creation counts 20, 21, 30 and 31 | 20, 21 and 30 verify exactly the declared positions with no read past the span; 31 produces `unverified branch creation` with zero object reads and no credit. Count 0 remains verified zero. Existing atomic failure modes still apply inside a 30-commit walk. |
| Message references | Multiline default wording recognized; nested path URL-encoded; malformed wording, zero or non-numeric IID and prose-like text ignored; multiple references handled conservatively; leading zeros normalized; repeated references use one cached lookup. |
| Fallback outcomes | Matching `merge_commit_sha` or `squash_commit_sha` (case-insensitive) excludes the commit with no gap; valid non-match remains eligible; no reference produces no extra read. |
| Fallback failures | HTTP, network/decode, non-object, missing key and blank/short/non-hex/wrong-type fields produce scoped classification gaps, no credit for that occurrence, preserved independently verified rows, terminal/HTML agreement, exit 1 and no verified-zero wording. Cached failures are reused without another request. |
| Trigger isolation | Non-matching author, multi-parent commit, non-empty list, failed/malformed list, and terminal-stop paths do not start fallback reads; baseline behavior is unchanged. |
| Operational and output safety | Shared three-starts-per-second ceiling, retry and terminal-stop policy hold; no cross-origin redirects; no diffs without `--report`; dummy credentials and markup in responses/gaps do not leak; HTML scope renders literally. |

## Static checks before implementation review

Use the Black, isort, pylint and mypy commands from the [project's verification guide](../006-automated-live-e2e/quickstart.md), setting its `FILES` variable to the changed Python files and putting reports in scratch. Record commands, exit statuses and new test counts separately from the [planning baseline](research.md#planning-evidence-and-live-feasibility). Do not present the baseline counts in `research.md` as feature verification.

## Separately authorized live gate

No live GitLab requests, sandbox writes or merges were performed during planning. Before claiming live compatibility, obtain explicit authorization for the existing opt-in `live_e2e` sandbox group with its documented credentials, target, cleanup and serial constraints from the [006 live contract](../006-automated-live-e2e/contracts/live-e2e.md).

The sanctioned live scenario is the seventh sandbox case: one branch-creation push carrying 21-30 authored commits whose Activity event is then collected by KUPer, verifying the creation walk rows and startup dates against independently read evidence and checking that the count above 20 is accepted. In the same authorized case, exercise a commit whose message contains `See merge request <path>!<iid>` pointing at a run-owned merge request and confirm the detail endpoint is requested at most once per distinct IID and never for a non-referenced commit. For generated squash commits, observe the actual commit-scoped association returned by the instance: only if the list is empty (the spec trigger) does the fallback detail read run; if GitLab associates the squash commit directly, verify no false credit through the baseline path and record the live fallback exclusion as unverified rather than passed. Do not change project settings or fabricate associations to force the trigger condition. Extend the existing squash-merge case's assertions if its setup already provides the observed association. All assertions must use fresh evidence, run-owned branches/MRs, the existing subprocess guard and cleanup rules, and must fail without exposing credentials.
