# Validation Guide: Content-Based Commit Deduplication

## Prerequisites

Run from the KUPer checkout root with `uv`, a supported Python interpreter (3.9+) and cached pytest, Requests and PyYAML packages. Offline runs need no GitLab account or network service; collector and CLI/HTML tests use simulated transports, loopback fixtures, fake clocks, dummy credentials and scratch output. Do not opt in to live tests.

## Offline validation

After implementation, run the focused deduplication/collector/report suites, then the full default offline suite. Commands below mirror the planning commands; the planning baseline was run against the unchanged checkout with dedicated scratch directories, and the new regressions must exist before these commands verify the feature.

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)" \
  tests/unit/test_content_deduplication.py tests/unit/test_report_details.py \
  tests/unit/test_report_html_safety.py tests/e2e/test_offline_reporting_e2e.py \
  tests/e2e/test_live_harness_offline.py

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"
```

Compare collector reads and terminal/HTML output with the [acceptance scenarios](spec.md), [data model](data-model.md) and [contract](contracts/content-deduplication.md). Expected after implementation:

| Scenario | Verification |
| --- | --- |
| Cherry-pick and rebase collapse | Identical comparable content under distinct full identifiers (including shifted hunk coordinate headers, CRLF/LF differences and metadata differences) produces one row; earliest qualifying UTC date and 001 representative precedence/tie-breakers hold; cross-branch, cross-project and fork occurrences collapse; `duplicate_content_merged` counts suppressed unique full identifiers on representative rows' `(path, branch)`. |
| Content discrimination | Leading-indentation or other line-content differences, path/mode/rename/deletion differences never collapse; canonical fingerprint is deterministic and ignores commit metadata/file order. |
| Non-comparable safety | Empty diff list `[]` keeps separate rows with no advisory; binary-without-hunks, `too_large`, `collapsed` and missing/empty non-metadata diffs keep separate rows with `non_comparable_diff` count and complete status/exit 0; pure metadata-only rename/mode changes remain comparable. |
| Fail-closed deduplication | When two or more unique identifiers require diffs, HTTP/transport/decode/shape/entry/pagination failure omits the affected commit with a `content deduplication / unverified commit diff` gap, incomplete status and exit 1, while independently verified rows remain; terminal throttling stop starts no further reads and omits every still-unverified commit; single-commit `--report` optional detail failure keeps complete coverage and `detail unavailable`. |
| Request budget and cache | Zero or one unique identifier makes zero dedup diff reads; two or more make at most one paginated diff sequence per `(project_id, sha)` (including `--report` reuse with no second request); all requests stay under the shared 3-per-second gate; excluded projects make zero diff requests. |
| Advisory/output parity and privacy | Both new advisory types and 010 types sort identically and render in terminal and HTML with the same path/branch/count/order; zero advisories omit the section; markup/Polish/dummy-credential text is escaped/redacted literally; no messages, emails, diff payloads or suppressed SHA lists appear; 008 structure is unchanged. |

## Offline live-selection checks

After adding live cases 10 and 11, collect-only checks must show (with dummy opt-in values only, no network calls):

```bash
for sel in live_e2e live_e2e_readonly; do
  env KUPER_RUN_LIVE_E2E=1 API_TEST_TOKEN=dummy API_E2E_TEST_SA_TOKEN=dummy \
    KUPER_E2E_SANDBOX_PROJECT=mrachuta-public/kuper-e2e KUPER_E2E_SANDBOX_PROJECT_ID=1 PYTEST_ADDOPTS= \
    uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
    python -m pytest -o addopts= -q --collect-only -p no:cacheprovider -m "$sel" \
    tests/e2e/test_kuper_e2e.py
done

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -o addopts= -q --collect-only -p no:cacheprovider tests/e2e/test_kuper_e2e.py
```

Expected after implementation: `live_e2e` **11/14 collected (3 deselected)**, `live_e2e_readonly` **1/14 collected (13 deselected)**, unfiltered **14 collected**; default suite deselects twelve live nodes and keeps the two offline nodes. Planning baseline before the feature was nine/12, one/12 and twelve collected. Update `tests/e2e/test_live_harness_offline.py` selection-matrix assertions to these new counts.

## Static checks before implementation review

Use the Black, isort, pylint and mypy commands from the [project's verification guide](../006-automated-live-e2e/quickstart.md), setting its `FILES` variable to changed Python files (including `src/kuper/content_dedup.py`, `src/kuper/gitlab_activity.py`, new and amended test files) and putting reports in scratch. Record commands, exit statuses and new test counts separately from the planning baseline in [research](research.md#planning-evidence). Do not present baseline counts as feature verification.

## Separately authorized live gate

No live GitLab requests, sandbox writes, force-pushes or merges were performed during planning. Before claiming live feature behavior, obtain explicit authorization for the opt-in `live_e2e` sandbox group with the credentials, target, cleanup and serial constraints from the [006 live contract](../006-automated-live-e2e/contracts/live-e2e.md), as amended by the [011 contract](contracts/content-deduplication.md#live-e2e-amendment-006). No new force-push allowance is added; the two new cases use normal pushes to run-owned temporary branches only.

The sanctioned live additions are the 10th and 11th sandbox cases:

- **10th — cherry-pick deduplication**: create run-owned temporary branches and base evidence with the setup identity, author a qualifying commit on one run-owned branch, cherry-pick that commit onto another run-owned base branch, push it normally, wait for the observed Activity push evidence, run the guarded KUPer subprocess (`--report`), and verify a complete exit-0 report with one collapsed row, `duplicate_content_merged` advisory, earliest qualifying push date, terminal/HTML parity and guarded trace evidence showing no more than one `commit_diff` read per `(project_id, sha)`.
- **11th — rebase deduplication with shifted context**: create a run-owned base that inserts lines above the changed file, rebase the same authored change onto it so hunk coordinate headers shift, push the run-owned base and rebased commit normally, confirm observed push evidence and the new distinct full identifier, then verify the same one-row/duplicate advisory/complete exit-0/terminal-HTML outcome.

Safety note: both cases follow 006 ownership, target preflight, normal-push, cleanup/reconciliation, credential hygiene and guarded-subprocess rules; no shared/default/protected/pre-existing refs or project settings are modified and no force push is added. Implementation status at feature convergence: both cases are authored in `tests/e2e/test_kuper_e2e.py` marked `@pytest.mark.live_e2e` and offline collect-only verified (`live_e2e` 11/14 collected, `live_e2e_readonly` 1/14, unfiltered 14); neither has been executed and the live gate remains pending/unverified, not passed. See [verification.md](verification.md). No live assertions may expose tokens, raw commit messages, emails, diff payloads or suppressed SHA lists.
