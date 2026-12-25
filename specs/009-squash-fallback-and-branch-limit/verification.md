# Verification: Squash/Merge Fallback and Expanded Branch-Creation Limit

**Date**: 2026-12-25
**Feature**: `specs/009-squash-fallback-and-branch-limit`
**Baseline**: `develop` at `c5c5052` (clean working tree except existing untracked `specs/009-...`, `.agents/`, `.codex/`, `BASELINE_AUDIT.md`, `KUPer-Spec-Kit-Input.md`)

## Planning / pre-change baseline (T001)

Both quickstart commands were run with live opt-ins unset (`KUPER_RUN_LIVE_E2E`, `API_TEST_TOKEN`, `API_E2E_TEST_SA_TOKEN`, `KUPER_E2E_SANDBOX_PROJECT`, `PYTEST_ADDOPTS` unset):

| Slice | Command | Result |
| --- | --- | --- |
| Focused | `uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp ... tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py` | `176 passed in 6.13s` (rc 0) |
| Full offline | same runner without paths | `831 passed, 7 deselected in 121.44s` (rc 0) |

`git status` showed no modified tracked files before edits.

## Red/green evidence

### US1 (T003–T008)

- Red (pre-implementation, after T002 `FakeGitLab` detail route): focused run on `tests/unit/test_commit_attribution.py tests/unit/test_push_evidence.py` → **10 failed, 190 passed in 5.15s** (rc 1). Failing cases were the new fallback match/non-match/cache/encoding/creation-span expectations. Malformed-reference, no-reference, and trigger-isolation guards passed pre-change because no fallback path existed; they are regression guards and are not counted as red/green defect evidence.
- Green after T005–T008: same two files → **200 passed in 4.16s** (rc 0).

### US2 (T009–T012)

The failure mapping, strict field validation, per-run `(path, iid)` failure caching, and fail-closed reporting mechanism were supplied while implementing the US1 lookup/wiring tasks, so the US2 tests did not produce a separate production red run. First run of the new US2 tests had one faulty assertion (`len(gaps) == 2` for two commits in the same push); the existing `add_gap` deduplicates by `(stage, scope, reason)` and records one gap for the push scope, so the test was corrected to expect one scoped gap plus no credit and one request. No production edit was made for T011/T012. Combined run of `tests/unit/test_commit_attribution.py tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py` after the assertion fix: **265 passed in 13.88s** (rc 0), including terminal-throttle (`unusable retry delay` latch during detail read), cached-failure reuse, multi-reference short-circuit, preserved-row parity, and credential/markup redaction tests.

### US3 (T013–T015)

- Red (pre-constant change): `tests/unit/test_push_evidence.py -k "creation_count or thirtieth or unsupported_count"` → **3 failed, 10 passed in 3.26s** (rc 1): counts 21 and 30 accepted-span parameters failed and the 30th-position multi-parent case failed because count 30 was rejected pre-change with zero reads. Count 31 rejection and malformed-count cases already passed pre-change as guard behavior.
- Green after raising the window to 1–30 and updating the fixed diagnostic: `tests/unit/test_push_evidence.py tests/unit/test_commit_attribution.py` → **223 passed in 4.51s** (rc 0).

## Rewritten legacy tests and replaced coverage

| Replaced test/assertion | Equivalent coverage now |
| --- | --- |
| `test_creation_count_cap_is_inclusive_twenty_and_rejects_twenty_one` | `test_creation_count_cap_accepts_exact_declared_span_through_thirty[20,21,30]` (exact declared reads, no read beyond span, dates) plus `test_creation_count_thirty_one_is_rejected_without_reads` and `test_creation_multi_parent_at_thirtieth_position_invalidates_whole_creation` |
| `test_creation_with_unsupported_count_is_scoped_gap_without_reads` parameter `commit_count=21` | Parameter changed to `commit_count=31`; valid 21 is covered by the new accepted-span parameter and the 30-commit walk |
| `test_selection_matrix_has_no_live_overlap`: `len(sandbox_nodes) == 6`, total == 9 | Updated to 7 sandbox nodes, total 10 (two offline, one read-only, seven sandbox) |
| `test_live_markers_skip_without_opt_in_before_io`: expected `live_e2e` skipped count 6 | Updated to 7 |
| README live-testing line “six sandbox cases” | Updated to “seven sandbox cases” |

No test groups or assertions were deleted; unrelated coverage is unchanged.

## T018–T021 evidence

- **T017/T018 (live harness and live case)**: `tests/e2e/kuper_live_harness.py` classifies `GET /projects/<path-encoded>/merge_requests/<iid>` as `merge_request_by_path`; `tests/e2e/test_live_harness_offline.py` adds a guard-record test for the encoded detail request and updates selection-matrix expectations. The seventh `@pytest.mark.live_e2e` case `test_live_e2e_branch_creation_span_and_reference_fallback` was added (25-commit branch creation via primary push, run-owned reference MR, one detail read assertion) and the existing squash case asserts no fallback detail read when its commit-scoped list is non-empty. `--collect-only -m live_e2e tests/e2e/test_kuper_e2e.py` → **7/10 tests collected (3 deselected)**. **Live gate not executed** (no live requests, merges, or sandbox writes; `KUPER_RUN_LIVE_E2E` unset); it remains a separately authorized operator gate under the 006 live contract. Live compatibility and actual GitLab association behavior are therefore **unverified**.
- **T019 offline validation (final bytes after formatting)**:
  - Focused: `tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py` → **183 passed in 1.63s** (rc 0)
  - Units: `tests/unit` → **641 passed in 6.94s** (rc 0)
  - E2E offline: `tests/e2e` → **240 passed, 8 deselected in 38.77s** (rc 0)
  - Full default offline suite → **881 passed, 8 deselected in 45.29s** (rc 0); 641 + 240 = 881 checks the split. Deselected live count rose from 7 to 8 because the seventh sandbox case is excluded by default.
- **T020 static checks (final bytes)**:
  - Baseline HEAD copies of all eight changed Python files passed `black --check` (8 files unchanged), confirming the worktree had no pre-existing formatting edits; black was then run in place only on the changed feature files.
  - `uv run --offline --no-project --with 'black>=24' python -m black --check $FILES` → rc 0, 8 files unchanged
  - `uv run --offline --no-project --with 'isort>=5' python -m isort --check-only $FILES` → rc 0
  - `uv run --offline --no-project --with 'pylint>=3' --with requests --with 'pytest>=8' --with PyYAML python -m pylint --rcfile=pyproject.toml $FILES` → rc 0, rated 9.48/10
  - `uv run --offline --no-project --with 'mypy>=1.8' --with requests --with 'pytest>=8' --with PyYAML python -m mypy --config-file pyproject.toml --cache-dir "$scratch/cache" --cobertura-xml-report "$scratch/mypy" $FILES` → rc 0, `Success: no issues found in 8 source files` (untyped-function notes only)
  - `$FILES` = `src/kuper/gitlab_activity.py tests/unit/support.py tests/unit/test_commit_attribution.py tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py tests/e2e/test_kuper_e2e.py tests/e2e/kuper_live_harness.py tests/e2e/test_live_harness_offline.py`
- **T021 contract audit**: `src/kuper/gitlab_activity.py` adds only `transport.get_json` same-origin read-only GET for `/projects/<encoded>/merge_requests/<iid>` (no redirect change, no new endpoint category or source scan); `committer_email` does not appear in source; no new CLI option, config key, gap reason/stage, report field, or output mode was introduced (existing `commit classification unavailable` / `malformed classification response` / `push evidence` / `unverified branch creation` reused); diff fetching remains gated by `fetch_diffs`/`--report`; diagnostics reuse fixed safe wording and redaction tests pass. `git diff --check` → rc 0. Credential/artifact grep over the feature diff matched only existing/dummy test strings (`PRIVATE-TOKEN` header assertions and test token constants); no local config, generated report, or coverage artifact entered the diff or index.

## Open gates

- Live E2E group (`live_e2e`, including the new seventh case and the squash-case fallback-isolation assertion) was authored and collect-only verified but **not executed**; operator authorization, credentials, sandbox target and cleanup constraints remain outstanding.
- No coverage percentage gate was run; tasks.md did not request branch-inventory or coverage evidence for this feature.

## Convergence (Phase 7: T022–T025)

Earlier feature edits were already uncommitted and dirty when this convergence slice started; they did not implement any T022–T025 behavior, so the new regressions were measured as-is against that tree without stashing or reverting anything.

### T022 — invalid/missing `message` fail-closed

- Red (pre-production-change): `tests/unit/test_commit_attribution.py -k "invalid_message_on_fallback or ..."` → **9 failed, 2 passed in 1.05s** (the 2 passing were the T025 exclusion/redirect tests; all 6 `test_invalid_message_on_fallback_eligible_commit_fails_closed` parameters and all 3 T023 tests failed). `tests/e2e/test_offline_reporting_e2e.py -k "invalid_message or excluded_referenced_project"` first run → 5 failed, 1 passed (one faulty new T025 redirect assertion; see T025); after correcting that assertion and rerunning pre-change → **4 failed, 2 passed in 0.59s**, where all 4 `test_cli_and_html_fail_closed_on_invalid_message_and_preserve_rows[missing|null|number|list]` cases were red and both T025 e2e tests passed.
- Implementation: a fallback-eligible commit (author matched, non-merge, successful empty commit-scoped list, fallback gates reached) with a missing or non-string `message` now records scoped `commit classification / malformed classification response` naming the `message` field, does not echo its value, leaves the occurrence uncredited, preserves verified rows and exits 1; no detail lookup is made. Regressions cover 6 unit cases and 4 CLI/HTML parity cases (exit 1, gap line agreement, verified row preserved, no verified-zero wording, marker not leaked).

### T023 — bounded/short-circuit reference verification

- Red: the 3 new unit regressions failed in the same 1.05s pre-change run (`test_first_matching_reference_stops_before_later_references`, `test_bounded_reference_verification_checks_first_five_in_order`, `test_ordered_references_verify_until_match_then_stop`): old code continued past a match and verified unbounded references.
- Implementation: `MAX_MERGE_REQUEST_REFERENCES = 5`; only the first five unique references in message order are verified, and verification stops at the first valid lookup matching the commit's full ID (later references are not requested). A failure before a match still fails closed; all valid non-matches keep the commit normal.
- Contract change / rewritten stale test: `test_multiple_references_fail_closed_even_when_another_matches` (old expectation: match then later failure fails closed with two reads) was replaced by `test_matching_reference_stops_before_later_matching_reference` (match first stops before a later matching reference, one read, complete, no gap). Failure-before-match coverage remains in `test_multiple_references_short_circuit_after_first_failure`; ordered match-then-failure coverage is in `test_ordered_references_verify_until_match_then_stop`.
- Wording reconciled with the code: `spec.md` edge bullet + FR-004/FR-005/FR-007, `contracts/squash-fallback.md` Message Reference + Validation table, `data-model.md` reference set/message field/outcome state, and `README.md` push-evidence text (first five unique references in message order, stop at first match, invalid/missing message fail-closed).
- Green after implementation: selected convergence unit + e2e run → **18 passed, 131 deselected in 0.66s**.

### T024 — 007 specification frozen and cross-referenced

- `specs/007-verify-branch-creation/spec.md` `Status` changed from `Draft` to `Implemented / frozen`, retaining its original 20-commit ceiling wording; added an Amendment cross-reference to `009-squash-fallback-and-branch-limit`, which raises the creation ceiling to 30 while leaving the other 007 requirements intact. Documentation-only change.

### T025 — excluded referenced project and cross-origin redirect regressions

- Added 2 unit and 2 CLI/HTML e2e regressions for a reference to a different, `excludes`-matched project path: percent-encoded same-origin detail GET recorded with no project lookup for the excluded path, no credited row or row markup for the referenced project/excluded commit (while an independently verified row is preserved), and a cross-origin 302 `Location` refused without any follow-up/cross-origin request, producing the scoped `commit classification unavailable` gap and incomplete exit 1 in terminal and HTML.
- These passed on first valid run (the 2 unit cases in the 1.05s red log and 2 e2e cases in the 0.59s run) because the existing fallback lookup/exclusion behavior and transport redirect refusal already satisfied the contract; the regressions lock that behavior. First pre-change e2e run had one faulty assertion checking that the affected commit's short SHA never appears in output, but the required fail-closed gap description legitimately identifies commit `11111111`; changed to assert the full commit ID/URL never appears as a credited row. No production code change was needed for T025.

### Final convergence validation (final bytes after formatting)

- Formatter baseline check: `git show HEAD:` copies of the three changed Python files in `src/kuper/gitlab_activity.py`, `tests/unit/test_commit_attribution.py`, `tests/e2e/test_offline_reporting_e2e.py` were `black --check` clean (3 unchanged, rc 0). Current files initially failed black (3 would reformat); formatted only those changed files in place.
- Static gates after formatting: black `--check` rc 0 (3 unchanged), isort `--check-only` rc 0, pylint `--rcfile=pyproject.toml` rc 0 (9.47/10) on the eight feature Python files, mypy rc 0 (`Success: no issues found in 8 source files`; untyped-function notes only).
- Test slices after formatting:
  - Focused: `tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py` → **189 passed in 1.70s** (previous 183 + 6 new e2e cases)
  - Units: `tests/unit` → **652 passed in 7.06s** (previous 641 + 11 new unit cases)
  - E2E offline: `tests/e2e` → **246 passed, 8 deselected in 39.65s** (previous 240 + 6 new e2e cases)
  - Full default offline suite → **898 passed, 8 deselected in 46.87s**; 652 + 246 = 898 and previous 881 + 17 new cases = 898, with the 8 deselected live cases unchanged.
- Diff hygiene: `git diff --check` rc 0; credential/artifact grep over the feature diff matched only existing dummy `PRIVATE-TOKEN` header assertions and test token constants; `git status` shows only the feature files plus the pre-existing untracked artifacts (`specs/009-...`, `.agents/`, `.codex/`, `BASELINE_AUDIT.md`, `KUPer-Spec-Kit-Input.md`).
- Live gate remains unexecuted as recorded above; T022–T025 introduced no live-test execution.

