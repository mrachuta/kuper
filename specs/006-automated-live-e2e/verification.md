# Verification: Automated Live E2E Verification

**Feature**: `006-automated-live-e2e` | **Date**: 2026-12-24 | **Baseline**: commit `791bf14` (working tree changes uncommitted)

## Scope and files

Implemented only in:

- `pyproject.toml`
- `tests/e2e/test_kuper_e2e.py`
- `tests/e2e/kuper_live_harness.py`
- `tests/e2e/test_live_harness_offline.py`
- E2E documentation: `README.md`, `specs/006-automated-live-e2e/quickstart.md`

`src/kuper/` was not modified. No live-marked case was executed; no external GitLab request was made during delivery. Live execution remains operator-owned after convergence and requires explicit approval (FR-002, constitution IV).

## Offline verification results

Environment: repo root `/workspace/python/kuper`; Python 3.14.9 via `uv run --offline --no-project --with ...` with cached packages. All commands used fresh scratch `--basetemp` outside Git and no real credentials.

| Gate | Command | Exit | Result |
| --- | --- | --- | --- |
| Full offline suite (final run) | `env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"` | 0 | **734 passed, 7 deselected** in 43.05s |
| Separate slices | `pytest --collect-only` over `tests/unit` (528) and `tests/e2e` (206 offline + 7 deselected live = 213) | 0 | 528 unit + 206 offline E2E = 734; live deselected = 1 read-only + 6 sandbox |
| New harness regressions | `pytest tests/e2e/test_live_harness_offline.py` collected 113 offline tests (all passed within full suite) | 0 | Includes harness-boundary subprocess tests and the pytest `--showlocals` leak-display regression |
| Default selection | `pytest --collect-only -q tests/e2e/test_kuper_e2e.py` | 0 | `1/8 tests collected (7 deselected)` — only `test_cli_accepts_end_date_in_real_subprocess` |
| Offline expression | `-o addopts= -m 'not live_e2e and not live_e2e_readonly'` collect-only | 0 | `1/8 tests collected (7 deselected)` — same offline node |
| Read-only selection | `-o addopts= -m live_e2e_readonly` collect-only with dummy opt-in/env | 0 | `1/8 tests collected (7 deselected)` — exactly one read-only node, no sandbox overlap |
| Sandbox selection | `-o addopts= -m live_e2e` collect-only with dummy opt-in/env | 0 | `6/8 tests collected (2 deselected)` — exactly six sandbox nodes |
| Black | `uv run --offline --no-project --with 'black>=24' python -m black --check` on the three Python files | 0 | 3 files unchanged |
| isort | `uv run --offline --no-project --with 'isort>=5' python -m isort --check-only` on the three Python files | 0 | Clean |
| pylint | `uv run --offline --no-project --with 'pylint>=3' --with requests --with 'pytest>=8' --with PyYAML python -m pylint --rcfile=pyproject.toml` on the three files | 0 | Score 9.59/10 (configured threshold 8); 0 errors |
| mypy | `uv run --offline --no-project --with 'mypy>=1.8' --with requests --with 'pytest>=8' --with PyYAML python -m mypy --config-file pyproject.toml --cache-dir "$scratch/cache" --cobertura-xml-report "$scratch/mypy"` on the three files | 0 | 0 errors in 3 source files (untyped test bodies noted) |
| Diff hygiene | `git diff --check`; `git status --short`; `git diff --stat`; secret-pattern grep | 0 | No whitespace errors; no `src/kuper/` changes; no `.env`, tokens, scratch caches, generated reports, or coverage/typing artifacts staged; `.gitignore` already covers Python/build/report/config artifacts |

No configured check was skipped or unavailable. Browser-based product tests were not part of the `006` offline gate and were not run.

## Delta from baseline

Baseline (`791bf14`): 621 passed, 6 deselected. Final: 734 passed, 7 deselected. Delta: +113 offline tests in `tests/e2e/test_live_harness_offline.py`; legacy sandbox group (5 live cases) retired and replaced by one read-only plus six sandbox live cases (7 deselected). Existing offline tests, including the loopback subprocess case, remain available.

## Acceptance evidence mapping

| Requirement / task | Verification evidence |
| --- | --- |
| FR-001 markers/default deselection (T001, T008, T010) | `pyproject.toml` registers `e2e`, `live_e2e_readonly`, `live_e2e` with `addopts = '-m "not live_e2e_readonly and not live_e2e"'`; selection-matrix test and collect-only matrix run above |
| Opt-in gate before credentials/I/O (T002, T003, T009, T010) | `test_opt_in_gate_requires_exact_process_value`, `test_opt_in_gate_never_reads_dotenv_or_credentials`, `test_live_markers_skip_without_opt_in_before_io` (pytest subprocess with sitecustomize blocking `.env` opens and non-loopback sockets) |
| Credential boundary and precedence (T004, T005, T018) | `test_env_precedence_and_blank_override_has_no_fallback`, `test_credential_loading_requires_gate_and_keeps_named_keys`, `test_secret_interface_never_formats_raw_value`, `test_missing_credential_skip_names_only_keys`, `test_private_config_is_0600_removed_after_use`; live read-only case loads only `API_TEST_TOKEN` after gate |
| Leak scan and diagnostics hygiene (T006, T007, T017, T018, T036) | `test_leak_scan_fails_without_quoting_value`, `test_leak_scan_passes_when_tokens_are_absent`, `test_leak_failure_does_not_quote_captured_output`, `test_leak_failure_under_pytest_showlocals_omits_secret_and_material`; `PrivateText`/`Secret` reprs and guarded-run reprs hide captured material; live checks scan stdout/stderr/HTML before parsing/report assertions |
| Loopback fixture and offline subprocess case (T011) | `test_loopback_server_is_controlled_and_closes`; `test_cli_accepts_end_date_in_real_subprocess` now hits a controlled loopback server returning 503 and remains offline |
| GET-only child guard and fail-closed bootstrap (T012, T013) | `test_guard_allows_get_and_records_only_allowlisted_fields`, `test_guard_denies_non_get_before_send`, `test_guard_denies_off_origin_and_userinfo_urls_before_send`, `test_guard_intercepts_off_origin_redirect_before_send`, `test_guard_install_failure_is_fail_closed`, `test_child_bootstrap_fails_closed_before_cli_entry`, `test_guarded_child_runs_cli_against_loopback`, `test_guarded_child_records_trace_when_cli_fails` |
| Read-only UTC window (T014, T015, T016) | `test_read_only_window_defaults_to_previous_utc_day_once`, `test_read_only_window_accepts_explicit_supported_date`, invalid/future/out-of-lookback parametrized tests, `test_sandbox_window_ignores_read_only_date_and_uses_observed_events`; live `test_live_readonly_report_smoke` implements the single read-only case |
| Report/notice/verified-zero validation (T017, T018, FR-005) | `test_spec_notice_round_trip_matches_spec_source` (sourced from spec line and rendered directly below title, rejecting notice inside details); `_check_report_artifact` checks HTML structure, coverage/period/row agreement, exact notice, placeholders, verified-zero/empty controls, incomplete gaps, and token scans; `test_incomplete_coverage_is_not_a_verified_smoke_result`, `test_guard_clean_fails_on_violation_even_with_exit_zero` |
| Sandbox preflight and actor identity (T019, T020) | `test_sandbox_preflight_accepts_approved_identity`, target/path/id parametrized rejections before lookup, origin mismatch, matching exact path/id lookups incl. lookalike/path mismatch, identity errors, alias rules, blank/missing credential skips, `test_gitlab_rest_rejects_redirect_and_sanitizes_errors` |
| Constrained literal SSH Git pushes (T021, T022) | `test_git_env_isolates_inherited_config_and_removes_secrets`, `test_ssh_alias_and_remote_url_are_exact`, parametrized invalid Git args (force/option/refspec/URL/token cases), valid Git args, `test_run_git_ssh_uses_isolated_local_commands_and_rejects_remote_mismatch` |
| Intent/ownership ledger and guaranteed finally (T023, T024) | `test_ledger_requires_complete_intent_fields_and_single_submission`, `test_ledger_claims_require_evidence_not_prefix_alone`, `test_case_context_enters_finally_before_first_mutating_intent`, `test_case_context_no_intents_does_no_writes_on_failure` |
| Single submission and uncertain-outcome reconciliation (T025, T026) | `test_submit_once_ignores_ack_and_confirms_once`, `test_submit_once_lost_ack_reconciles_without_replay`, `test_submit_once_unknown_outcome_fails_safely_and_cannot_replay`, `test_submit_once_unavailable_reconciliation_fails_without_replay`, `test_fresh_run_uses_new_namespace_and_does_not_adopt_prior_resources` |
| Cleanup sequencing, continued cleanup, safe reporting (T027, T028, T030) | `test_cleanup_closes_mrs_before_deleting_refs_and_verifies`, `test_cleanup_accepts_already_terminal_mrs_and_absent_branches`, `test_cleanup_continues_after_failed_step_and_reports_unresolved`, `test_cleanup_reconciles_failed_close_acknowledgment_with_fresh_read`, pending reconcile confirmed/unknown tests, confirmed MR reconcile, unknown ownership/unrelated resource, `test_cleanup_failure_preserves_original_failure_and_safe_identifiers`, `test_cleanup_unknown_mr_state_is_unresolved_and_never_written` |
| Six sandbox cases (T029, T031–T036) | Implemented in `tests/e2e/test_kuper_e2e.py`: `test_live_e2e_ordinary_push_uses_activity_range`, `test_live_e2e_regular_merge_excludes_generated_commit`, `test_live_e2e_squash_merge_uses_commit_scoped_lookup`, `test_live_e2e_branch_deletion_uses_recorded_outcome`, `test_live_e2e_explicit_alias_configuration`, `test_live_e2e_sandbox_subprocess_output_hygiene`; legacy flows removed; collect-only confirms six `live_e2e` nodes |
| Documentation and gates (T037–T040) | `README.md` Testing section; `quickstart.md` gate file lists updated; all lint/type/offline gates above exit 0; `check-prerequisites.sh --json --require-spec --require-tasks --include-tasks` resolves `specs/006-automated-live-e2e` and lists `tasks.md` |

## Legacy live test replacement mapping

The five prior `live_e2e` cases in `tests/e2e/test_kuper_e2e.py` were retired per `006` scope (they merged into `main`, embedded tokens in remote URLs, and relied on best-effort cleanup):

| Removed legacy test | Replacement coverage |
| --- | --- |
| `test_first_e2e_flow_lists_commits_and_generates_report` | S3.2/S3.3 originals-once assertions, S3.6 report content and token scan, plus existing offline report/HTML contract tests |
| `test_cli_uses_explicit_config_and_excludes_real_project` | S3.5 explicit temporary configuration and verified-zero HTML exclusion case |
| `test_second_e2e_flow_squash_merge_keeps_original_commits_and_skips_squash` | S3.3 squash classification with independently verified commit-scoped MR lookup |
| `test_third_e2e_flow_excludes_duplicates_and_lists_commits_once` | S3.1 repeated qualifying push on two distinct temporary refs, commit listed once |
| `test_fourth_e2e_flow_commits_captured_when_mr_merged_by_another_user` and `test_fifth_e2e_flow_merger_does_not_get_merge_commit_as_contribution` | S3.2 confirmed multi-parent merge excluded for the merger with primary originals once; cross-actor setup/collection separation and authorization prerequisites in the harness regressions; no legacy SA-merger live case is retained under `006` |

## Operator-owned live gates (not executed)

- **S2.1 / `live_e2e_readonly`**: requires explicit approval after convergence, `KUPER_RUN_LIVE_E2E=1`, and a read-only `API_TEST_TOKEN`; optional `KUPER_E2E_READONLY_DATE`. Status: **pending approval; not run during delivery**.
- **S3.1–S3.6 / `live_e2e`**: requires explicit approval, both sandbox credentials, exact `KUPER_E2E_SANDBOX_PROJECT`, independently confirmed `KUPER_E2E_SANDBOX_PROJECT_ID`, `KUPER_E2E_AUTHOR_EMAIL`, pinned SSH aliases `kuper-e2e-primary`/`kuper-e2e-setup`, and a sandbox project supporting regular and squash merges without unrelated primary-account activity in the measured window. Status: **pending approval; not run during delivery**.
- Neither a passing build nor a passing offline check closes either live gate. Use the operator commands in `quickstart.md` only with that approval and record results or blockers separately.

## Phase 7 Convergence (T041–T047)

### Red/green evidence

Working tree was already modified/untracked from the earlier feature phases, so the focused convergence regressions were run before editing the harness (no unrelated work was reverted):

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)" tests/e2e/test_live_harness_offline.py -k "terminal_summary or oversized or pacing or pacer or guarded_child_never or new_branch_guard or owned_branch_write_guard or ledger_rejects_preexisting or read_only_window_explicit or guard_records_commit_scoped"
```

Pre-change result: **10 failed, 3 passed, 113 deselected** (exit 1). The 10 failing regressions prove the report-mode reconciliation, oversized project/pagination handling, harness pacing/collector gate, new/owned branch write guards, and single-snapshot explicit read-only window were missing or wrong. Three regressions passed pre-change because earlier phases already provided the mechanism: pre-existing-ref ledger rejection (T045), child token env filtering (T047), and commit-scoped MR trace field classification (T044 support). Those are recorded as already satisfied, not as red/green defect evidence.

Post-change focused result: **13 passed, 113 deselected** (exit 0). No assertions were strengthened after the red run.

### Task mapping and changes

| Task | Change and verification |
| --- | --- |
| T041 (contradicts) | `parse_terminal_summary` now records report-mode bare commit URLs (`report_urls`) separately from table rows; new `report_rows` parses rendered HTML commit blocks; new `reconcile_report_rows` reconciles table rows or report-mode URLs against HTML blocks and rejects mismatched/missing/extra rows. `_check_report_artifact` in `tests/e2e/test_kuper_e2e.py` now uses the reconciled effective rows, so report-mode runs no longer falsely require table rows. Regressions: `test_terminal_summary_table_mode_reconciles_with_report_blocks`, `test_terminal_summary_report_mode_urls_reconcile_with_report_blocks` |
| T042 | `authorize_sandbox` uses bounded positive-decimal project-ID validation (`MAX_PROJECT_ID_DIGITS = 18`) raising `AuthorizationError` before `int()`; `list_events`/`list_merge_requests` use bounded canonical `_next_page_number` (max 6 digits, positive, no leading zero, within `max_pages`) before `int()`, stopping safely on oversized/garbage `X-Next-Page` headers. Regressions: `test_sandbox_preflight_rejects_oversized_project_id_safely`, `test_gitlab_rest_rejects_oversized_pagination_pages_safely` |
| T043 (missing) | Added `CollectorGate` and `RequestPacer` (rolling 3 starts per 1.0 s window, injectable clock/sleep), a shared `DEFAULT_HARNESS_PACER` gating harness REST traffic against an active collector child, and `GitLabRest` pacing before each request; `run_guarded_kuper` holds `COLLECTOR_GATE` while the collector child runs. KUPer's own limiter in `src/kuper/` is unchanged. Regressions: `test_harness_request_pacing_uses_rolling_three_start_window`, `test_gitlab_rest_waits_on_pacer_before_each_request`, `test_harness_pacer_waits_for_active_collector_gate` |
| T044 | S3.3 live case now asserts the guarded collector trace contains a `commit_merge_requests` request for the sandbox project and generated squash SHA before accepting the absent squash row, alongside independent commit-scoped MR evidence. Offline trace-field support regression: `test_guard_records_commit_scoped_merge_request_lookup_fields` |
| T045 | Added `validate_new_branch_target` and `validate_owned_branch_write` guards in the harness and wired `_assert_branch_absent`, `_advance_owned_branch`, and `_delete_owned_branch` to use them before any intent/transmission; rejected default, protected, missing/moved, and pre-existing refs with zero write calls. Regressions: `test_new_branch_guard_rejects_default_protected_existing_before_write`, `test_owned_branch_write_guard_rejects_protected_moved_default_refs`, `test_ledger_rejects_preexisting_ref_intent_before_any_write` |
| T046 | `resolve_read_only_window` now takes one `_utc_now(clock)` snapshot and uses it for explicit-date future/lookback validation and window validation instead of a fresh wall-clock read. Regression: `test_read_only_window_explicit_date_uses_one_clock_snapshot_any_date` (fake clock at 2020-05-05; clock called once) |
| T047 | Added `test_guarded_child_never_receives_live_tokens_even_from_extras`, using a probe child entry point with inherited and `extra_env` tokens, asserting both `API_TEST_TOKEN` and `API_E2E_TEST_SA_TOKEN` are absent from the actual child environment (and thus the read-only smoke child receives no sandbox credential). This passed pre-change because `run_guarded_kuper` already removed token keys; the missing regression now protects that boundary |

### Final convergence gate results

- Full offline suite (same quickstart command, fresh scratch basetemp): **747 passed, 7 deselected** in 43.83 s (exit 0).
- Slice reconciliation: `tests/unit` 528 collected; `tests/e2e` 219 offline + 7 deselected live (226 total); 528 + 219 = 747 (matches combined total). `tests/e2e/test_live_harness_offline.py` now collects 126 tests (113 prior + 13 convergence regressions).
- Collect-only matrix unchanged: default/offline expression `1/8` (offline case only), `live_e2e_readonly` `1/8`, `live_e2e` `6/8` (2 deselected); selectors remain disjoint.
- Black exit 0; isort exit 0; pylint exit 0 (9.59/10); mypy exit 0 (`Success: no issues found in 3 source files`).
- `git diff --check` exit 0; `git diff --stat -- src/kuper` empty; no secrets/generated artifacts staged.
- Live gates (`live_e2e_readonly`, `live_e2e`) remain **operator-owned and pending approval**; they were not executed by the convergence work either.
