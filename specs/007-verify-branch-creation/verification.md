# Verification: Verify Branch-Creation Pushes

**Feature**: `007-verify-branch-creation` | **Date**: 2026-12-25 | **Baseline**: commit `2e996a8`

## Scope and files

Implemented only in:

- `src/kuper/gitlab_activity.py`
- `tests/unit/support.py`
- `tests/unit/test_push_evidence.py`
- `tests/e2e/test_offline_reporting_e2e.py`
- `README.md`
- `specs/007-verify-branch-creation/tasks.md`, `specs/007-verify-branch-creation/verification.md`

Confirmed unchanged: `pyproject.toml`, `src/kuper/cli.py`, `src/kuper/gitlab_transport.py`, configuration behavior, report schema, templates, `tests/e2e/kuper_live_harness.py`. No live test or credentialed request was executed; no new dependency, CLI flag, config key or output mode was added.

## Baseline gates (T001, before edits)

| Command | Exit | Result |
| --- | --- | --- |
| focused `tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py` (offline `uv run` command from quickstart) | 0 | **110 passed** |
| full default offline suite (offline `uv run` command from quickstart, fresh scratch `--basetemp`) | 0 | **747 passed, 7 deselected** |

## Task slices and red/green evidence

All test commands ran from `/workspace/python/kuper` with the quickstart's `env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest ...` invocation and fresh scratch `--basetemp`.

| Task | Implementation | Red measurement before its production slice | Green after |
| --- | --- | --- | --- |
| T002 | `tests/unit/support.py`: single-commit fake route, `add_commit`, `commit_reads`, raw push-event builder (`omit_commit_from`, `omit_commit_count`, raw count values, `action_name` override) | Fixture support; covered by all downstream failing tests | Existing fixtures unchanged |
| T003 | `src/kuper/gitlab_activity.py`: preserve `commit_from_present`, `commit_from_raw` before normalization | Metadata carrier for eligibility tests | Baseline behavior preserved |
| T004 | T007 eligibility + explicit null/all-zero base + verified zero | `-k "zero_count_verifies_empty"`: **2 failed** (`incomplete` instead of `complete`) | 11 passed (`zero_count_verifies_empty` + controls/omitted/invalid-tip/excluded/out-of-period/rewrite) |
| T005 | T008 bounded single-object walk; T009 helper extraction; T010 verified-span feed | `-k "creation_span"`: **6 failed** (rows/read list absent) | 6 passed (spans 1/1/3/20, final-root accepted, premature-root gap with read stop) |
| T006 | Written after T008/T009/T010 supplied the qualification path; **no red defect measurement** | 3 passed on first run; mechanism already supplied by the verified-span feed into existing `record_valid_entries` | 3 passed (author filter, generated result on later MR page, UTC push date, earliest-push dedup, shared short ID separation) |
| T011 | T018 raw count validation with fixed safe count description | `-k "unsupported_count or count_cap"`: **8 failed** (description came from generic base gap) | 8 unsupported-count cases passed; count-20 accepted / 21 rejected passed |
| T012 | T019 full object validation, transport-error conversion, atomic discard | `-k "invalid_commit_evidence or validates_then_filters"`: **10 failed** (uncaught errors or wrongly credited rows) | 10 passed; valid nonmatching author filtered only after walk (passed on first run after T008/T009) |
| T013 | T020 multi-parent rejection at any required position | `-k "multi_parent_object"`: **3 failed** (tip/middle/final credited or completed) | 3 passed; beyond-boundary case passed before (not examined) and after |
| T014 | CLI/HTML parity tests written after T008–T020 existed | 3 passed on first run; mechanism supplied by `add_gap` scope from T008/T018/T019 and existing CLI/HTML publishing | 3 passed (failed creation alone exit 1; verified row retained; overlapping candidate dated by verified push) |
| T015 | Classification separation tests | 4 passed on first run; mechanism supplied by T009 helper separation and T019 atomic failure | 4 passed (`commit classification` gap, preserved rows, no MR membership recovery/expansion) |
| T016 | Rate-gate and terminal-throttle tests | First run: test fixture error `NameError: FakeClock` (missing test import, not a production defect); import fixed, then **2 passed on first proper run** — no red/green defect claimed for production behavior (shared transport already supplied it) | 2 passed |
| T017 | Diagnostics/escaping E2E tests | 2 passed on first run; existing redaction/escaping plus fixed safe descriptions from T018/T019 supplied it | 2 passed (payload/credential omitted; markup scope escaped literally in HTML) |
| T021–T024 | Confirmation of fixed safe membership descriptions, request-limit behavior and scope rendering | No additional production edit was required: T018/T019 already emit fixed `push evidence / event_label / unverified branch creation` texts with no payload, existing `transport.get_json` policy supplied rate/retry/terminal stop from T008, and existing CLI/HTML rendering escaped the new scope in T017 | Covered by T011, T014, T016, T017 |
| T025 | `README.md` "Push evidence" bullet documents the bounded creation rule, count 0/1–20, exact traversal, atomic discard, gap disclosure; no live claim | n/a | documentation only |
| T028 | Live gate recorded below as unverified blocker (operator-owned, not authorized, not run) | n/a | blocker recorded |

### Task wording correction

T006 originally listed a multi-parent commit inside a verified creation span as qualifying-filter behavior. Spec FR-003/B3 requires any multi-parent object at a required creation position to invalidate the whole event, so the tasks.md sentence was corrected before writing T006 tests; verified multi-parent behavior is covered by T013/T020.

### Legacy test triage

One legacy test encoded the removed contract:

- `tests/unit/test_push_evidence.py::test_creation_without_verified_base_is_gap_and_does_not_scan_ancestry` asserted that an eligible creation with zero base and count 1 made no `/repository/commits` request at all. Renamed to `test_creation_with_missing_commit_object_is_gap_and_does_not_scan_ancestry`: it now asserts the bounded single-object read at the recorded tip, no classification read after the failed walk, and no range/probe read. Equivalent no-broad-scan coverage remains here and in T004/T012; no assertions were deleted without replacement.

All other legacy tests passed unchanged (final full suite below).

## Static gates after edits

| Gate | Command (via `uv run --offline --no-project` with cached tools) | Exit | Result |
| --- | --- | --- | --- |
| Black | `python -m black --check src/kuper/gitlab_activity.py tests/unit/support.py tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py` | 0 | 4 files would be left unchanged |
| isort | `python -m isort --check-only <same files>` (project profile) | 0 | clean |
| pylint | `python -m pylint --rcfile=pyproject.toml <same files>` | 0 | rated 9.42/10 (fail-under 8) |
| mypy | `python -m mypy --config-file pyproject.toml --cache-dir <scratch>/cache --cobertura-xml-report <scratch>/mypy <same files>` | 0 | Success: no issues found in 4 source files |

Formatting note: all four files had only feature working-tree edits (clean baseline), so Black formatted the changed files in place before these final checks; `git diff --check` is clean.

## Offline gates (final, after formatting)

| Gate | Exit | Result |
| --- | --- | --- |
| focused `tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py` | 0 | **165 passed** (110 baseline + 50 new unit + 5 new E2E) |
| full default offline suite | 0 | **802 passed, 7 deselected** (747 baseline + 55 new tests) |
| collection split | 0 | `tests/unit` 578 collected; `tests/e2e` 224/231 collected (7 live deselected); 578 + 224 = 802 matches the combined full run |

No live-marked case was selected or executed. `git diff --check` exited 0; the diff touches only the listed files; no scratch output, report artifact, local config or credential value entered the diff.

## Live gate

**Status: unverified (operator-owned).** Live compatibility of the bounded creation walk against a real GitLab instance was not tested. No approval was obtained for live validation, no read of a real instance was made, and no branch or merge request was created. Before claiming live compatibility, obtain explicit approval for the narrowly scoped read-only validation in `quickstart.md` (existing Activity events, known expected commits, read-only guard, protected credentials, scratch output, request limits) and record the result here; if no approved sample exists, keep this gate unverified rather than passed.
