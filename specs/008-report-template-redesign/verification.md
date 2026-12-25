# Verification: Redesigned Commit Report Template

**Feature**: `008-report-template-redesign` | **Date**: 2026-12-25 | **Baseline**: commit `f550c21`

## Scope and files

Implemented only in:

- `src/kuper/cli.py`
- `src/kuper/gitlab_activity.py`
- `src/kuper/templates/template.html`
- `src/kuper/templates/commit_template.html`
- `tests/unit/test_report_formatting.py` (new)
- `tests/unit/test_report_html_safety.py`
- `tests/unit/test_report_details.py`
- `tests/unit/test_kuper_unit.py`
- `tests/e2e/conftest.py`
- `tests/e2e/test_offline_reporting_e2e.py`
- `tests/e2e/test_offline_cli_config_e2e.py`
- `README.md`
- `specs/008-report-template-redesign/tasks.md`, `specs/008-report-template-redesign/verification.md`

Confirmed unchanged: `pyproject.toml`, `src/kuper/gitlab_transport.py`, `src/kuper/redaction.py`, `tests/e2e/kuper_live_harness.py`, terminal `Report period:` / `Report scope:` / coverage-gap output, exit code semantics, filename timestamp. No live test or credentialed request was executed; no dependency, CLI flag, config key or collection query was added.

## Baseline gates (T001, before edits)

| Check | Result |
| --- | --- |
| Quickstart offline suite command, scratch cache, live opt-ins unset | exit 0, **802 passed, 7 deselected** in 109.63 s |
| `git status --porcelain` before edits | no tracked modifications; only pre-existing untracked `.agents/`, `.codex/`, `BASELINE_AUDIT.md`, `KUPer-Spec-Kit-Input.md` outside `specs/008-report-template-redesign/` |

## Task slices and red/green evidence

All commands ran from `/workspace/python/kuper` using the quickstart's `env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN uv run --offline --no-project --with 'pytest>=8' --with PyYAML --with requests python -m pytest -q -p no:cacheprovider ...` invocation, with logs kept in scratch (not in the repository).

| Task | Implementation | Pre-change/first-run measurement | Green/result |
| --- | --- | --- | --- |
| T002 | `tests/unit/test_report_formatting.py`: ISO header range, exact UTC boundaries explicit/omitted, fractional seconds, generation timestamp across UTC midnight | `test_report_formatting.py` → **6 failed** (`AttributeError` missing helpers) | T003 → **6 passed** |
| T004 | `tests/unit/test_report_html_safety.py`: empty metadata defaults, `report_scope` not consumed, renderer-built raw slots not overridable, raw slots empty for direct callers | selected tests → **4 failed** | T005 → selected **6 passed** |
| T006 | Header acceptance tests in `tests/e2e/conftest.py`, `test_offline_reporting_e2e.py`, `test_kuper_unit.py`; helpers switched to `utc_generation_timestamp` and full `YYYY-MM-DD HH:MM UTC`; English-chrome/diacritics check outside notice | `-k "header or report_flow or omitted_end_cutoff or fractional"` → **8 failed** | T007/T008 + legacy assertion migration → focused report/CLI suites **89 passed** |
| T009 | Gap absence/prominence/escaping/redaction tests in E2E and renderer | first run **2 failed, 4 passed**: assertions `"coverage-alert" not in html` collided with the new CSS class selector, not with rendered markup; assertions narrowed to `'class="coverage-alert"'` | **6 passed**; no production alert edit was needed at T010 (see sequence note) |
| T011 | Commit entry/control tests in `test_report_details.py`, `test_report_html_safety.py`, `test_offline_reporting_e2e.py` | **3 failed, 1 passed** (zero-entry guard test passed on first run, already supplied) | T012 → **4 passed** |
| T012 | `src/kuper/templates/commit_template.html` restyled to `article.commit`/`commit-meta`/`commit-details` preserving all fields and collapsed native details | red above | **4 passed** |
| T013 | Template controls/CSS/script | already supplied by the T007 shared-template rewrite; tests from T011 cover controls presence, absent controls for zero rows, offline self-containment, native details/summary, button types and guarded script | covered by T011/T012 and final focused suite |
| T014 | Footer/absence/escape/redaction and metadata tests in E2E, renderer HTML safety and CLI unit | **6 passed on first run** (mechanism supplied by T005/T007/T008) | covered by final focused suite; see legacy migration for full-suite scope assertion fixes |
| T015 | Template scope removal and technical footer | supplied by T007 shared-template rewrite (footer markup/CSS, no Scope section) | tests passed; template has no `report_scope`/`Scope:`/`cut-off`/`cutoff` |
| T016 | CLI metadata rewrite | supplied by T008 (header + footer metadata, `report_scope` no longer supplied, title wording without cutoff terminology for omitted end, terminal `Report scope:` retained) | tests passed; dedicated metadata test asserts footer keys and absence of `report_scope` |

### Implementation sequence note (shared template file)

`src/kuper/templates/template.html` is edited by T007, T010, T013 and T015. Because keeping the removed `{{ report_scope }}` slot or the legacy summary section between slices would leave unresolved placeholders or knowingly emit the superseded layout in intermediate states, the template was rewritten once during T007 with the final header, conditional alert markup/CSS hook (`{{ report_gaps_alert }}`), commit list/controls styling and local script, and muted technical footer; the old summary/Scope/gaps block was removed then. The renderer's conditional alert (T005) and CLI header/footer metadata (T008) supplied the rest early, so T010/T013/T015/T016 required no further production edits beyond tests and verification. No red/green defect is claimed for those tests that passed on first run; they are recorded as evidence that earlier slices supplied the required behavior.

### Spec/task wording check

No task sentence contradicted the spec contract; no `tasks.md` wording correction was needed.

### Legacy test triage

Tests replaced/updated because they encoded superseded layout requirements:

- `tests/unit/test_report_html_safety.py::test_credential_assembled_only_after_escaping_is_refused`: now assembles a credential from `report_account` + `report_status` instead of `report_scope` + `report_status`. Same escaped-assembly credential refusal coverage remains; the old slot is no longer consumed.
- `test_dynamic_fields_and_metadata_redacted_before_escaping`, `test_render_report_preserves_literal_polish_markup_and_slot_like_text`, and `test_generate_report_default_templates_do_not_depend_on_working_directory`: metadata fixtures moved to `report_period_exact`/`report_instance`/`report_account` and new ISO/footer assertions, no `report_scope`.
- `tests/e2e/conftest.py`: `fixed_generation` now patches `utc_generation_timestamp` (date-only inputs normalized to `00:00 UTC`); `header_generated_date` replaced by `header_generated_timestamp` returning `YYYY-MM-DD HH:MM UTC`; `header_region` added; `run_cli` accepts `start_date`.
- `tests/e2e/test_offline_reporting_e2e.py`:
  - header tests updated to ISO period, UTC timestamp, account, header region and effective-end vs generation date across UTC midnight; old `cutoff` header strings and old `(UTC)` period strings removed; renamed tests: `test_header_notice_and_generation_timestamp_for_explicit_end`, `test_header_notice_and_omitted_end_for_omitted_end`, `test_header_keeps_effective_end_date_and_generation_date_separate_across_utc_midnight`.
  - `test_fractional_utc_cutoff_is_preserved_in_terminal_and_html` retains terminal fractional cutoff assertion and now checks header ISO period/timestamp; fractional footer assertion lives in `test_technical_footer_omitted_end_shows_run_start_without_cutoff_tokens`.
  - `test_complete_report_matches...`, `test_html_only_walkthrough...`, `test_report_rows_match...`, `test_omitted_end_cutoff_and_accepted_author_identities...`: old `Scope:`-in-HTML assertions replaced by absent-scope assertions plus footer instance/account checks; terminal `Report scope:` assertions preserved.
- `tests/e2e/test_offline_cli_config_e2e.py`: four tests (`test_default_config_controls_authentication_and_alias_scope`, `test_explicit_config_controls_authentication_and_exclusions_without_fallback`, `test_omitted_and_empty_excludes_preserve_scope_with_alias`, `test_exclusions_hide_paths_and_descendants_in_both_outputs_without_gaps`) replaced `Scope:</strong> {expected_scope}` HTML assertions with absence of `Scope:`/scope listings plus footer instance/account assertions; terminal scope-line assertions preserved.
- `tests/unit/test_kuper_unit.py`: `test_main_report_flow...` assertions updated to new metadata keys and no `report_scope`; new `test_report_metadata_carries_footer_fields_and_omits_scope`.
- `tests/e2e/test_offline_redaction_e2e.py::test_report_written_safely_with_credential_in_subprocess[***-[REDACTED]-True]` was **not weakened**. It failed because the redesigned CSS began with a universal `*` selector, while the token `***` requires no `*` anywhere in the report; the template CSS was replaced with an explicit selector list so the existing refusal/redaction assertion passes unchanged.

Equivalent coverage locations: header/footer/absence tests are in `test_offline_reporting_e2e.py` and `test_report_html_safety.py`; metadata/CLI checks in `test_kuper_unit.py`; per-entry/controls in `test_report_html_safety.py`, `test_report_details.py` and E2E. No assertion group was deleted without replacement.

## Static gates (final file bytes)

| Gate | Command | Exit | Result |
| --- | --- | --- | --- |
| Black | `uv run --offline --no-project --with 'black>=24' python -m black --check <9 changed Python files>` | 0 | 9 files would be left unchanged |
| isort | `uv run --offline --no-project --with 'isort>=5' python -m isort --check-only src/kuper tests` | 0 | clean |
| pylint | `uv run --offline --no-project --with 'pylint>=3' python -m pylint --rcfile=pyproject.toml src/kuper/cli.py src/kuper/gitlab_activity.py` | 0 | rated 9.81/10 |
| mypy | `uv run --offline --no-project --with 'mypy>=1.8' --with requests --with PyYAML python -m mypy --config-file pyproject.toml --cache-dir <scratch>/mypy_cache --cobertura-xml-report <scratch>/mypy src/kuper` | 0 | Success: no issues found in 5 source files |

Formatting basis: the tracked worktree had no pre-existing modifications before this feature (only untracked pre-existing artifacts), so `git diff` contained only this feature's hunks; Black formatted the changed files in place before the final static gate run and full test run. Cobertura/cache output stayed in scratch.

## Offline gates (final)

| Gate | Exit | Result |
| --- | --- | --- |
| Focused quickstart suite (`test_report_html_safety.py`, `test_report_details.py`, `test_kuper_unit.py`, `test_report_formatting.py`, `test_offline_reporting_e2e.py`) | 0 | **105 passed** |
| Full default offline suite | 0 | **829 passed, 7 deselected** in 43.82 s |
| Collection split | 0 | `tests/unit` **594 collected**; `tests/e2e` **235/242 collected** (7 live deselected); 594 + 235 = **829** matches the combined run |
| `git diff --check` | 0 | clean |

No live-marked case was selected or executed. The diff touches only the files listed above; scratch logs/reports, browser artifacts, coverage output, local config and credentials did not enter the repository diff. (`.agents/`, `.codex/`, `BASELINE_AUDIT.md`, `KUPer-Spec-Kit-Input.md`, `specs/008-report-template-redesign/` were already untracked before the feature; the new feature test file `tests/unit/test_report_formatting.py` is untracked as expected.)

## Offline real-browser walkthrough (T020)

Artifacts: three CLI-generated reports in `/opt/data/cache/scratch/kuper_browser/{complete,zero,incomplete}/` (simulated local service, no GitLab calls), opened via `file://` in Chromium with CDP network emulation offline.

- **Offline/self-contained**: `navigator.onLine` false; `performance.getEntriesByType('resource')` empty for complete, zero and incomplete reports; local document rendered and controlled with no network.
- **Header/notice before expanding**: notice is first element after `h1` (`h1.nextElementSibling` true), visible with computed display block/visibility visible/opacity 1; header shows account, ISO period `2026-12-23 – 2026-12-24`, `Generated (UTC): 2026-12-25 19:45 UTC` and `Coverage status: complete`; footer rendered visible.
- **Collapsed details / diff visibility**: 3 details all `open=false` initially; diff `<pre>` elements report `checkVisibility()` false when closed and true when opened; hit testing returns no element at the closed diff area and the summary when open. Optional-detail state labels and available/unavailable/not-requested texts preserved.
- **Pointer**: clicking the first summary toggled `[true, false, false]`, clicking again `[false, false, false]`; clicking `Expand all` produced `[true, true, true]`; clicking `Collapse all` produced `[false, false, false]`.
- **Keyboard**: focused summary toggled with Space and with Enter carrying its text event; `Expand all` toggled all entries with Space and with Enter carrying its text event; `Collapse all` closed all entries. (An Enter event dispatched as `rawKeyDown` without a text component did not trigger default button action in this CDP harness; re-sending the standard Enter key event with text activated it. Pointer activation of the same buttons worked.)
- **Zero-row report**: notice visible/first after title, header status complete, fixed sentence `No qualifying commits found within the verified scope.` visible, 0 buttons, 0 details, no controls/alert markup, footer visible, no cutoff tokens in rendered text, 0 resource entries.
- **Incomplete report**: header status incomplete, prominent gaps alert visible between header and footer with red background `rgb(255, 235, 233)` and the GAP line, 2 control buttons, details collapsed, no cutoff tokens in rendered text, 0 resource entries; generation run exited 1 while writing the report.
- **Responsive**: at 360 px viewport `scrollWidth` 345 ≤ 360 (no horizontal overflow), header/notice visible, metadata grid collapsed to one column (`287px`), commit metadata flex-direction column, branch labels do not overflow (`scrollWidth <= clientWidth + 1`).
- **Print media**: emulated print media gives `.controls { display: none }`, body background `rgb(255, 255, 255)`, notice still displayed, header and commit `break-inside: avoid`.

## Live gate

**Not run (operator-owned, out of scope).** Per quickstart, no live GitLab E2E suite or credentialed request was executed, so live compatibility is unverified. The live harness report-row parser and `_check_report_artifact` expectations were updated in convergence T021/T022 and exercised only offline against packaged-renderer output and a synthetic guarded-run fixture; no live GitLab call was made with them. Nothing in this verification claims live validation passed.

## Convergence (T021–T022)

No production (`src/kuper`) change was needed; this slice updates the live E2E harness expectations that still encoded the superseded report markup/period contract, and adds offline regressions. Only `tests/e2e/kuper_live_harness.py`, `tests/e2e/test_live_harness_offline.py`, `tests/e2e/test_kuper_e2e.py`, `specs/008-report-template-redesign/tasks.md` and this verification file changed.

| Task | Implementation | Red measurement before its test-harness slice | Green after |
| --- | --- | --- | --- |
| T021 | `kuper_live_harness._REPORT_COMMIT_RE`/`report_rows` parse `<article class="commit">`, `h3.commit-subject`, `commit-meta` spans and reject old `<div class="commit">` markup; offline `_commit_block` fixture moved to the redesigned markup; new packaged-renderer regression `test_packaged_renderer_report_rows_reconcile_as_report_mode_urls` asserts every row field and every report-mode URL for two repositories, a shared short ID, escaped HTML/URL characters and Polish text | New regression `-k "packaged_renderer_report_rows or report_artifact_check_accepts"`: **2 failed** (old parser could not parse article rows; old `_check_report_artifact` looked for terminal `Report period:` substring). After fixture migration and before parser update, legacy reconciliation tests `-k "terminal_summary_table_mode or terminal_summary_report_mode_urls"`: **2 failed** (`report commit blocks do not match report-mode terminal output`) | Selected tests including T021 regression and legacy reconciliation tests: **4 passed**; full suite below |
| T022 | `test_kuper_e2e._check_report_artifact` now asserts terminal period vs selected window, header `<strong>Period:</strong> START – END`, footer `<strong>Period (UTC):</strong> START 00:00:00 – END+1 00:00:00 UTC`, rejects superseded `<div class="commit">` markup and checks `<article class="commit">` count against resolved rows; verified-zero guard checks `<article class="commit">` instead of the old selector; new offline fake-`GuardedRun` test `test_report_artifact_check_accepts_redesigned_layout_period_and_footer` | Red in the same 2-failure run above (`LiveCheckError: report period does not agree with the terminal` from the offline artifact check test) | Same selected run **4 passed**; negative legacy-markup assertions were added after the red run (the red counts predate those strengthened negative assertions) |

Additional legacy-fixture migration: `test_selection_matrix_has_no_live_overlap` expects the offline non-live node set in `test_kuper_e2e.py`; adding the T022 offline regression changed the default non-live count from 1 to 2 and the combined node total from 8 to 9. Its expectations were updated to include `test_report_artifact_check_accepts_redesigned_layout_period_and_footer`; that matrix test alone then passed (1 passed), and the full suite passed. No assertion group was weakened or deleted.

### Convergence static gates (final file bytes)

| Gate | Exit | Result |
| --- | --- | --- |
| Black (`black --check` across all 12 changed Python files including convergence files) | 0 | 12 files would be left unchanged (Black formatted only the convergence hunks of `test_kuper_e2e.py` in place; clean-baseline basis) |
| isort (`--check-only src/kuper tests`) | 0 | clean |
| pylint (`src/kuper/cli.py src/kuper/gitlab_activity.py`) | 0 | rated 9.81/10 |
| mypy (`src/kuper`) | 0 | Success: no issues found in 5 source files |
| `git diff --check` | 0 | clean |

### Convergence offline gates (final)

| Gate | Exit | Result |
| --- | --- | --- |
| New/legacy harness focused selection (`-k "packaged_renderer_report_rows or report_artifact_check_accepts or terminal_summary_table_mode or terminal_summary_report_mode_urls"`) | 0 | **4 passed** |
| Selection-matrix guard | 0 | **1 passed** |
| Full default offline suite | 0 | **831 passed, 7 deselected** in 45.48 s (829 previous + 2 convergence tests) |
| Collection split | 0 | `tests/unit` **594 collected**; `tests/e2e` **237/244 collected** (7 live deselected); 594 + 237 = **831** matches the combined run |

No live-marked case was selected or executed. Offline T021 coverage feeds the actual packaged renderer output through the live parser; T022 exercises `_check_report_artifact` with a synthetic `GuardedRun`/`TerminalSummary`/`ReportingWindow`; live GitLab compatibility remains unexecuted and unverified.
