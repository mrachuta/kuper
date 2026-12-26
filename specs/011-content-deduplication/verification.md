# Verification: Content-Based Commit Deduplication

**Date**: 2026-12-25 | **Baseline commit**: `fff7d21` on `develop` | **Feature directory**: `specs/011-content-deduplication/`

**Scope**: Offline deterministic verification only. No live GitLab requests, sandbox writes, browser walkthroughs or production measurements were performed.

## Checklist Gate (read-only)

| Checklist | Total | Checked | Unchecked | Status |
| --- | --- | --- | --- | --- |
| `checklists/requirements.md` | 16 | 16 | 0 | PASS |

No checklist files or markers were modified.

## Test-First / Red-Green Evidence

- **US1 (T003/T004 before T005/T006)**: initial focused run failed collection with `ModuleNotFoundError: No module named 'kuper.content_dedup'` (exit 2, 1 error, 61 deselected); after implementation the seven focused normalization/collector/CLI-HTML tests passed. Two initial observations were corrected before implementation: the CRLF fixture lacked the matching trailing newline (a fixture defect, not production behavior), and the terminal `--report` view prints URLs rather than commit messages so that assertion was moved to HTML while preserving the URL/suppressed-row checks.
- **US2 (T011/T012 before T013/T014)**: pre-implementation run had **4 failed, 3 passed**; the three passes (empty-list classification/collector separation and metadata-only classification) passed because the earlier US1 foundation already supplied the conservative non-comparable row path and generic classification shape. After classification/ledger extension all seven focused US2 tests passed.
- **US3 (T016/T017 before T018/T019)**: pre-implementation run had **6 failed, 1 passed**; the single-commit report-only optional detail test passed because US1 already preserved the 002 single-commit path. After strict entry validation and fail-closed gap/omission/terminal-stop handling all seven focused US3 tests passed. One terminal-before-dedup fixture was corrected to trigger the terminal stop on the second push's reverse read so two rows existed when dedup began.
- **US4**: the skip/cache/pagination/report-reuse tests passed on first run because T006's collector foundation already implemented the two-or-more trigger, `get_paginated` reuse, run-local `(project_id, sha)` cache and report cache check; no separate red/green defect is claimed for those mechanisms. Excluded-project terminal log presence was distinguished from report output (existing `INFO: Skipping repository` remains on terminal; HTML has no excluded/alias scope).
- **US5**: parity/redaction tests largely passed on first run because 010's generic advisory formatter/renderer already handled new advisory type strings; two fixture/assertion defects were fixed (wrong test helper module name in HTML safety and an over-broad terminal alias/scope assertion; HTML-only scope privacy preserved). One contradictory assertion was corrected to verify the raw binary diff payload is absent rather than searching the word "binary" in row subjects.
- **Implementation notes**: no production change was required in `src/kuper/cli.py` or `src/kuper/templates/template.html`; the existing shared 010 advisory/gap renderers and redaction satisfied US5. The actual production changes are `src/kuper/content_dedup.py` (new) and `src/kuper/gitlab_activity.py`.

## Legacy Test Triage and Coverage Mapping

| Legacy test/fixture | Old contract | New contract and replacement coverage |
| --- | --- | --- |
| `tests/unit/test_report_details.py::test_reporting_omitted_makes_no_diff_calls_for_multiple_commits` (renamed) | No diff requests without `--report` even for two commits | Explicit 011 amendment: multi-commit run issues one dedup diff per unique commit while optional details stay `not_requested`; asserts two `diff_calls` with `per_page=100`. |
| `tests/unit/test_report_details.py` terminal-throttle/decode tests | Multi-commit optional detail failures stayed complete or affected later details | Split into single-commit optional-detail tests (complete, `detail unavailable`, no gap) and multi-commit fail-closed tests (omitted rows, scoped gaps, terminal stop, no further reads, verified row detail preserved). |
| `tests/unit/test_push_evidence.py::test_terminal_throttle_during_optional_diff_preserves_complete_coverage` (split/renamed) | Two-commit optional diff terminal failure stayed complete | Single-commit preserves 002 complete behavior; new multi-commit test asserts fail-closed incomplete with two dedup gaps and one terminal gap and one diff read. |
| `tests/unit/test_push_evidence.py::test_probe_runs_once...` | Asserted zero `/diff` paths for two unique commits | Asserts exactly one `diff_calls` entry per unique commit with `per_page=100`. |
| `tests/e2e/test_offline_cli_config_e2e.py` optional decode test (renamed) | Multi-commit decode failure allowed later detail and stayed complete | Multi-commit dedup decode failure now exits 1, omits failed commit, emits scoped gap and preserves verified second row/detail through cache; token/parser-excerpt/markup redaction retained. |
| `tests/e2e/test_offline_redaction_e2e.py` credential-content test | Two rows and optional-unavailable warning with complete status | Dedup fail-closed outcome now asserts exit 1/incomplete, first row credential variants redacted everywhere, gap line redacted, omitted second row absent; retained token/report refusal assertions. |
| `tests/e2e/test_live_harness_offline.py` selection matrix/count tests | 9 sandbox / 1 read-only / 2 offline / 12 collected; opt-in expected 9 | Updated to 11 sandbox / 1 read-only / 2 offline / 14 collected and opt-in expected 11; 006 spec/contract/quickstart and README counts amended via 011 contract. |
| `tests/unit/support.py` `FakeGitLab` default diff | Identical `+a` payload for every commit | Empty list `[]` default (non-comparable, no advisory, no merge), explicit `add_diff`/`add_diff_sequence`/`diff_calls` recording; new `test_content_deduplication.py` supplies explicit comparable/non-comparable fixtures. |

No legacy test group was deleted; all retained valid coverage has an equivalent assertion or replacement test.

## Commands and Results

### Planning baseline (pre-change)

```bash
cd /workspace/python/kuper
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan011/tmp_full
```

- Full offline baseline: **944 passed, 10 deselected** in 45.76s.
- Focused baseline (`test_report_details.py`, `test_report_html_safety.py`, `test_live_harness_offline.py`): **169 passed** in 27.44s.
- Collect-only baseline: `-m live_e2e` 9/12 collected (3 deselected); `-m live_e2e_readonly` 1/12 collected (11 deselected); unfiltered `test_kuper_e2e.py` 12 collected.

### Final post-change offline suites

```bash
cd /workspace/python/kuper
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan011/tmp_final_focused \
  tests/unit/test_content_deduplication.py tests/unit/test_report_details.py \
  tests/unit/test_report_html_safety.py tests/e2e/test_offline_reporting_e2e.py \
  tests/e2e/test_live_harness_offline.py

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan011/tmp_final_full
```

- Focused post-change: **261 passed** in 29.50s.
- Full default offline post-change: **978 passed, 12 deselected** in 47.39s; exit 0.
- Test additions: new `tests/unit/test_content_deduplication.py` plus new regression tests in unit/e2e suites; difference from baseline is +34 passed and +2 deselected live nodes.

### Collect-only live selection checks (offline, dummy opt-in values recorded in logs only)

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

- `live_e2e`: **11/14 collected (3 deselected)**, exit 0.
- `live_e2e_readonly`: **1/14 collected (13 deselected)**, exit 0.
- Unfiltered `tests/e2e/test_kuper_e2e.py`: **14 collected**, exit 0.
- Cases 10 (`test_live_e2e_cherry_pick_content_deduplication`) and 11 (`test_live_e2e_rebase_content_deduplication_shifted_hunks`) were collect-only verified offline and **not executed**; both remain a separately authorized, pending/unverified operator gate.

### Static checks

Baseline HEAD formatter check: materialized `git show HEAD:<file>` copies of all changed tracked Python files under `/opt/data/cache/scratch/plan011/head` and ran `black --check`; all 11 baseline files were unchanged (exit 0). All tracked diffs in those files were this feature's hunks plus the new untracked module/test file.

```bash
cd /workspace/python/kuper
FILES="src/kuper/content_dedup.py src/kuper/gitlab_activity.py tests/unit/support.py \
tests/unit/test_content_deduplication.py tests/unit/test_report_details.py \
tests/unit/test_push_evidence.py tests/unit/test_kuper_unit.py \
tests/unit/test_report_html_safety.py tests/e2e/test_offline_reporting_e2e.py \
tests/e2e/test_offline_cli_config_e2e.py tests/e2e/test_offline_redaction_e2e.py \
tests/e2e/test_kuper_e2e.py tests/e2e/test_live_harness_offline.py"
uv run --offline --no-project --with 'black>=24' python -m black --check $FILES
uv run --offline --no-project --with 'isort>=5' python -m isort --check-only $FILES
uv run --offline --no-project --with 'pylint>=3' --with requests --with 'pytest>=8' --with PyYAML python -m pylint --rcfile=pyproject.toml $FILES
uv run --offline --no-project --with 'mypy>=1.8' --with requests --with 'pytest>=8' --with PyYAML \
  python -m mypy --config-file pyproject.toml --cache-dir /opt/data/cache/scratch/plan011/mypy/cache \
  --cobertura-xml-report /opt/data/cache/scratch/plan011/mypy/report $FILES
```

- Black: in-place formatting applied to the 11 changed/new files (only this feature's hunks; HEAD baseline clean); final `--check`: **exit 0, 13 files unchanged**.
- isort: formatted import order in `src/kuper/content_dedup.py`; final `--check-only`: **exit 0**.
- pylint: **exit 0**, rated 9.53/10 (previous recorded run 9.46/10).
- mypy: **exit 0**, `Success: no issues found in 13 source files`; Cobertura report written under scratch only.

### Final diff hygiene

```bash
cd /workspace/python/kuper
git diff --check
git status --porcelain
git status --ignored --porcelain
grep -rInE "BEGIN (RSA|OPENSSH|PRIVATE)|glpat-[A-Za-z0-9_-]{10,}|API_TEST_TOKEN=[^[:space:]]" \
  specs/011-content-deduplication src/kuper/content_dedup.py tests/unit/test_content_deduplication.py
```

- `git diff --check`: exit 0.
- Changed tracked paths are limited to feature source/tests/README/006 docs; untracked feature paths are `specs/011-content-deduplication/`, `src/kuper/content_dedup.py`, `tests/unit/test_content_deduplication.py`.
- Ignored artifacts (`.coverage`, `config.yaml`, `reports/`, existing sample `commit_report_*.html`) remain ignored and unstaged.
- Credential grep found only the documented dummy opt-in literal `API_TEST_TOKEN=dummy` in `specs/011-content-deduplication/quickstart.md`; no real token/private-key material appears in changed files.

## Task Completion Map

- **T001**: dependency/ignore inspection confirmed Python >=3.9, no new dependencies, existing Python/artifact ignore patterns in `pyproject.toml`, `requirements.txt`, `.gitignore`.
- **T002**: `tests/unit/support.py` fake diff route defaults, `diff_calls`, `add_diff_sequence`; covered by new unit/e2e tests.
- **T003–T010 (US1)**: canonical fingerprint/normalization tests, collapse/representative/date/advisory tests, offline CLI/HTML duplicate-collapse test, legacy traces updated, live cases 10/11 authored/collect-only; focused US1 passed.
- **T011–T015 (US2)**: classification/non-comparable tests and collector separation/advisory tests plus CLI/HTML parity; focused US2 passed.
- **T016–T021 (US3)**: failure/gap/omission/terminal/optional tests and legacy report-detail/push-evidence triage; focused US3 passed.
- **T022–T026 (US4)**: skip/pagination/cache/report-reuse/rate/exclusion tests; focused US4 passed; legacy cli-config/redaction traces updated.
- **T027–T030 (US5)**: CLI/HTML advisory parity/redaction tests and e2e scope/privacy/read-only trace tests; focused US5 passed; no template/CLI changes needed.
- **T031–T033**: README, 006 spec/contract/quickstart ceiling and selection-matrix updates to 11/1/2/14.
- **T034**: final focused 261 and full 978 passed (12 deselected); recorded above.
- **T035**: Black/isort/pylint/mypy all exit 0; HEAD formatter baseline clean; results recorded above.
- **T036**: offline collect-only counts verified 11/14, 1/14, 14; live cases pending/unverified (no live execution).
- **T037**: final diff/credential/ignored-artifact hygiene recorded above.

## Not Run / Residual Gates

- No live `live_e2e` or `live_e2e_readonly` tests were executed; no GitLab credentials or network requests were used. Cases 10/11 remain pending explicit operator authorization and are not claimed passed.
- No browser walkthrough of HTML reports or production performance measurement was performed; 50–200-commit budget target remains a simulated trace/design expectation.
- GitLab file-list truncation without `collapsed`/`too_large` on older versions remains the documented residual limitation; flagged entries are handled fail-safe.
