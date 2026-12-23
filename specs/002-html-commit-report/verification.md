# Verification: HTML Commit Report (002)

Evidence recorded during implementation on 2026-12-23 against the working tree
(`f985080` plus the existing pre-session edits). Scratch outputs live under
`/opt/data/cache/scratch/kuper-002/`.

## Baseline and foundation (T001, T002)

- T001 quickstart-style baseline (`tests/unit` + `tests/e2e/test_trustworthy_reporting_offline.py`):
  `2 failed, 139 passed`. The two failures were
  `test_main_report_flow_passes_status_and_rows_to_report_generation` and
  `test_main_passes_period_end_date_to_service_and_report_title`, matching
  `research.md`. Narrower first command (`test_kuper_unit.py` + offline e2e):
  `2 failed, 46 passed`.
- T002: both report-title tests now pin requested dates, the stubbed effective
  period and the period clock (`2026-12-22`, UTC noon) through the new
  `_fix_report_clock` test helper. No production date handling changed and the
  existing assertions on title text and passed `end_date` were preserved.
  Targeted rerun: `2 passed`.
- Rewritten legacy test mapping (T002):
  - `test_main_report_flow_passes_status_and_rows_to_report_generation` (unit):
    wall-clock date replaced by fixed `2026-12-22` + fixed UTC period clock;
    title/status/scope assertions unchanged.
  - `test_main_passes_period_end_date_to_service_and_report_title` (unit):
    wall-clock dates replaced by fixed `2026-12-22` start/end + fixed UTC
    period clock; `Period: 2026-12-22 to 2026-12-22` assertion unchanged.
  No test groups were deleted and no other legacy assertions were weakened.
  All other legacy coverage remains in place.

## US1: Report of collected commits (T003-T008)

- Added failing-then-passing offline cases in
  `tests/e2e/test_trustworthy_reporting_offline.py`:
  - verified-zero `--report` artifact + path announcement (T003/T004);
  - incomplete zero-row artifact retains gaps and never claims verified zero (T003);
  - omitted `--report` real-collector run makes zero `/diff` requests and no artifact (T003);
  - multi-repository rows, repeated evidence for one full ID, two full IDs sharing
    a short ID (real collector via `FakeGitLab`), one summary per distinct commit,
    terminal-vs-HTML period/scope/coverage/links (T005);
  - invalid input, fatal collection before a result, and filesystem failure at
    `os.replace` using the real writer (nonzero exit, no announcement, no final
    artifact, no leftover temp file) (T007).
- Added unit regression
  `test_render_report_preserves_literal_polish_markup_and_slot_like_text` in
  `tests/unit/test_kuper_unit.py` (T005): Polish text, markup-like strings and
  template-slot-like strings stay literal; fails before T006, passes after.
- T006 implementation in `KuperOutput`: single-pass `{{ slot }}` substitution with
  recognized keys, escaped values, existing link validation, and defaults for
  omitted metadata; ordered rows rendered once with no filtering/dedupe/sorting.
- T008 focused offline run: `tests/unit/test_kuper_unit.py tests/e2e/test_trustworthy_reporting_offline.py` -> **56 passed**.
- US1 acceptance: AC1-8 and SC-001/SC-004 exercised by the listed offline cases
  (including the full real-collector fixture for multi-repo/short-ID collision).
- No regressions required production fixes beyond T004/T006 changes; T007's
  invalid/fatal/replace-failure cases passed with the existing CLI/writer error
  paths once the real writer was exercised.

## US2: Report header (T009-T011)

- Added four failing-then-passing header cases (T009/T010):
  explicit end, omitted end (run-start cutoff), UTC midnight cutoff vs separate
  generation date, and verified-empty artifact.
- T010 implementation: `utc_generation_date()` in `src/kuper/cli.py` sampled at
  the report write stage and passed as `report_generated`; template shows
  `Generated (UTC): YYYY-MM-DD` separately from the period; exact FR-005 Polish
  notice placed directly after the title in a `lang="pl"` paragraph.
- Notice check: template notice text compared programmatically with the FR-005
  blockquote in `spec.md` -> exact match (single-line text).
- T011 run + artifacts with
  `--basetemp=/opt/data/cache/scratch/kuper-002/us2_artifacts`: `4 passed`.
  Inspected generated headers for explicit-end (`Generated UTC 2026-12-23`,
  period `2026-12-22 to 2026-12-22 (UTC)`), omitted-end (`11:15:30 UTC
  (run-start cutoff)`), midnight (`23:59:59 UTC` cutoff with generation date
  `2026-12-23`), and verified-empty (`No qualifying commits found within the
  verified scope.`). Results recorded as US2 AC1-3 / SC-002 pass.

## US3: Expand/collapse details (T012-T014)

- Added failing-then-passing offline artifact assertions (T012):
  - available diff text occurs only once, inside a closed `<details>`;
  - verified-empty and incomplete-empty artifacts have no buttons, `.controls`
    block or `<details>`, and the bulk script is guarded;
  - unavailable vs omitted statuses stay distinct and closed;
  - real collector optional-diff HTTP 500 keeps the commit, coverage complete,
    and marks details unavailable.
- T013 implementation: `commit_template.html` keeps summary and status outside
  `<details>`, diff/status body inside collapsed details; `template.html` uses
  `{{ report_controls }}`, injected only when rows exist; bulk script checks for
  both controls before binding.
- T014 offline browser walkthrough (Chromium via `browser_exec`, network
  emulated offline with `Network.emulateNetworkConditions(offline=True)`),
  artifacts retained under `/opt/data/cache/scratch/kuper-002/us3_artifacts`:
  - multi-commit artifact (`test_report_rows_match_expecte0/...html`): notice
    directly after `<h1>` with `lang="pl"`, `Generated (UTC): 2026-12-23`,
    period visible, 2 entries starting collapsed (`[false, false]`).
  - Pointer click on first summary -> `[true, false]` only first opened;
    notice and both summaries remained visible.
  - Keyboard: focus second summary, Enter -> `[true, true]`; focus remained on
    `<summary>`.
  - SC-003 two-activation review after reload: activation 1 open selected
    entry (pointer) -> `[true, false]`; activation 2 `Collapse all` ->
    `[false, false]`; header/notice/summaries visible.
  - `Expand all` -> `[true, true]`; `Collapse all` -> `[false, false]`.
  - verified-empty artifact (`test_verified_empty_report_has0/...html`):
    notice + header visible, verified-zero sentence and `Coverage status:
    complete` present, 0 buttons, 0 details, 0 `.controls`.
  - Screenshot inspection confirmed title, Polish notice directly below it,
    and `Generated (UTC)`/coverage lines visible without expanding anything.
- US3 AC1-3 and SC-003 recorded as pass in the offline browser environment.

## Phase 6: Polish and cross-cutting (T015-T017)

- T015: `README.md` updated for `--report`: separate UTC generation date,
  verified-empty artifact, collapsed detail controls and no-controls empty
  report, literal/unavailable detail wording, incomplete exit 1; states report
  lists only commits collected for the run and does not imply broader coverage
  or classify creative work.
- T016 full selected offline tests (Python 3.14.9 via cached `uv` env):
  - quickstart command 1 (`tests/unit/test_kuper_unit.py` + offline e2e):
    **64 passed**;
  - quickstart command 2 (`tests/unit` + offline e2e): **157 passed**.
  - Request budget / no credential exposure remain covered by existing full
    pipeline tests (`<= 3` request starts per rolling second, token absent from
    diagnostics/report) and all new offline cases asserting no `/diff` without
    `--report` and `SECRET` absent from output/HTML; all passed.
  - `git status`/`git diff --name-only` checked: no `commit_report_*.html` or
    other report artifact added to the repository; pre-existing root-level
    legacy templates were not edited.
- T016 configured lint/type commands (tool env
  `/opt/data/cache/scratch/kuper-analyze-venv`, Python 3.13.5; the earlier 3.12
  lint scratch env had been pruned and offline `uv` cache lacked pylint/mypy/isort,
  so Python version differs from quickstart's 3.12 target):
  - `black --check src/kuper/cli.py src/kuper/gitlab_activity.py tests/unit/test_kuper_unit.py tests/e2e/test_trustworthy_reporting_offline.py`:
    **exit 1** — `src/kuper/cli.py` passes; `src/kuper/gitlab_activity.py`,
    `tests/unit/test_kuper_unit.py`, `tests/e2e/test_trustworthy_reporting_offline.py`
    would be reformatted by black 26.12.0. Inspection of `--diff` shows all
    remaining hunks are pre-existing line-wrapping in untouched code (e.g.
    `gitlab_activity.py` lines ~77, ~494, ~508, ~648, ~768, ~824, ~877, ~912,
    ~950, ~976; unit test legacy lines ~685-894; e2e legacy lines ~485-1210).
    New report code and new test hunks were aligned to black style manually;
    no pre-existing working-tree edits were reformatted to avoid unrelated churn.
    This is a recorded lint blocker, not a functional failure.
  - `isort --check-only` same four files: **exit 0** (fixed one pre-existing
    import order in the offline e2e file).
  - `pylint src/kuper/cli.py src/kuper/gitlab_activity.py`: **exit 0**, rated
    **9.77/10** (config fail-under 8).
  - `mypy --cobertura-xml-report /opt/data/cache/scratch/kuper-002/mypy-report src/kuper`:
    **exit 0**, `Success: no issues found in 4 source files`.
- Live GitLab validation was **not** run (not required or authorized for this
  presentation-only feature); optional live checks remain separately gated.
- Python 3.9 runtime was not executed in this environment; tests ran on
  Python 3.14.9 and lint tools on 3.13.5. Source changes use existing
  Python 3.9-compatible syntax.

## Requirement / contract review (T017)

| Requirement | Evidence | Result |
| --- | --- | --- |
| FR-001 write/announce only on success; no flag => no report/no diff requests | verified-zero artifact; omitted-flag real collector; write-failure; fatal/invalid cases | Pass |
| FR-002 one summary per distinct commit; fields/links preserved; short-ID collision kept | multi-repo/duplicate/short-ID real collector case counts and links | Pass |
| FR-003 period/scope/coverage match terminal; verified zero vs incomplete; gaps; exit 1 | verified-zero + incomplete (0 and >0 rows) cases; exits checked | Pass |
| FR-004 effective UTC period + labeled UTC generation date; omitted-end cutoff; midnight separation | 4 header cases + inspected artifacts | Pass |
| FR-005 exact Polish notice directly under title, visible, no creative-work classification | exact comparison to FR-005; header extraction tests; browser first view | Pass |
| FR-006 collapsed details; keyboard+pointer individual/all toggles; header/summaries visible; zero rows no controls | offline artifact tests + Chromium browser walkthrough | Pass |
| FR-007 unavailable detail marked, row/coverage retained; no request broadening | diff-failure real collector case; request-limit full pipeline test; omitted-flag diff count | Pass |
| FR-008 write/invalid/fatal failures never announce path; no report | replace-failure real writer, fatal collection, invalid input cases | Pass |
| FR-009 literal text; no credential exposure in report/diagnostics | literal Polish/markup/slot unit test + SECRET checks in offline CLI cases | Pass |
| SC-001/002 | entry/identity counts, header exactness and UTC values in tests | Pass |
| SC-003 | two-activation browser review + first-view header check | Pass (offline Chromium) |
| SC-004 | flag-omitted/invalid/fatal/unwritable cases; zero diff requests without flag | Pass |

Remaining failures/unverified items reported instead of claiming acceptance:
- `black --check` remains red on pre-existing formatting in three files
  (described above); no new report-code formatting violation remains.
- Live GitLab behavior and production load/impact were not measured and were
  not required.
- Browser validation was performed only in the available offline Chromium
  environment; no other browsers were exercised.

## Convergence (Phase 7: T018, T019)

Commands run from `/workspace/python/kuper` on 2026-12-23 using the cached
offline test environment. Regressions were added before implementation and
initially failed; all pass after the changes. No live GitLab validation was run.

### T018: credential redaction (contradicts)

Implementation:

- `src/kuper/gitlab_activity.py`: added `redact_secret_text` and
  `redact_secret_data`; configured token is now redacted in all collector
  result fields (`commits`, `gaps`, `scope`, `period`), collector diagnostics
  (excluded-project INFO, diff-unavailable WARNING, profile-fetch error), and
  invalid-config YAML error text (best-effort extraction of the token from the
  raw config before reporting the YAML error).
- `src/kuper/cli.py`: wrapped the post-config run in redacting stdout/stderr
  streams (`_RedactedTextStream` / `_redacted_streams`), redacted terminal
  scope/period/gap/title/path output, sanitized successful report inputs and
  metadata, redacted report-write and collection exceptions before `sys.exit`,
  and used redacted profile fields for displayed titles/username filename
  components.

New regressions:

- Unit (`tests/unit/test_kuper_unit.py`):
  `test_get_config_invalid_yaml_redacts_embedded_token` — invalid YAML with an
  embedded dummy token yields `invalid YAML in config file` with `***` and no
  credential in the exception message.
- Offline E2E (`tests/e2e/test_trustworthy_reporting_offline.py`):
  - `test_configured_credential_embedded_in_collected_content_is_redacted_everywhere`
    — real collector with dummy token in project path, branch, commit message,
    commit URL/query and diff content; token absent from terminal stdout/stderr,
    HTML report and report path; redacted fields and warning diagnostics remain
    meaningful; coverage stays complete.
  - `test_configured_credential_in_terminal_diagnostics_is_redacted_without_report`
    — real collector without `--report`: token embedded in excluded path,
    branch, message and URL is absent from terminal output; no artifact created.
  - `test_collection_and_write_errors_redact_configured_credential` — dummy
    token embedded in `KuperAPIError`, `GitLabTransportError`, and `os.replace`
    `OSError` messages is absent from `SystemExit` messages and stdout/stderr;
    no artifact or temp file remains.

### T019: fractional UTC cutoff

Implementation: `src/kuper/cli.py` `_period_summary` formats omitted-end
run-start cutoffs with `.ffffff` only when microseconds are present, preserving
existing whole-second output for zero microseconds; the same display string is
used for terminal `Report period:` and the HTML header/title.

New regression (offline E2E):
- `test_fractional_utc_cutoff_is_preserved_in_terminal_and_html` — cutoff
  `2026-12-22T11:15:30.123456+00:00` produces exactly
  `2026-12-22 00:00 to 2026-12-22 11:15:30.123456 UTC (run-start cutoff)` in
  terminal output and HTML, with generation date still independent
  (`2026-12-22` in this fixture).

### Convergence test and tool results

- Focused offline command:
  `uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml python -m pytest -q -p no:cacheprovider tests/unit/test_kuper_unit.py tests/e2e/test_trustworthy_reporting_offline.py`
  -> **69 passed** (includes new unit + E2E regressions; separate E2E-only run
  of the four T018/T019 shared tests: **4 passed**).
- Full selected offline suite:
  `tests/unit tests/e2e/test_trustworthy_reporting_offline.py` -> **162 passed**.
- No subprocess/cross-process harness tests were run for this batch; CLI
  failure cases are in-process `SystemExit` assertions plus filesystem writer
  checks.
- Lint/type (tool env Python 3.13.5, quickstart tool versions differ as
  recorded above):
  - `black --check` all four files -> **exit 0**, all files unchanged;
  - `isort --check-only` all four files -> **exit 0**;
  - `pylint src/kuper/cli.py src/kuper/gitlab_activity.py` -> **exit 0**, rated
    **9.80/10**;
  - `mypy --cobertura-xml-report /opt/data/cache/scratch/kuper-002/mypy-report-s2 src/kuper`
    -> **exit 0**, `Success: no issues found in 4 source files`.
- Convergence mapping:
  - T018 (FR-009, Constitution III/V): unit config-error regression + four
    E2E/real-collector redaction regressions all pass.
  - T019 (FR-004, US2/AC3): fractional cutoff regression passes alongside the
    existing whole-second cutoff tests.
- Remaining unverified/blocked items: no live GitLab validation was performed
  (not authorized/required); production load remains unmeasured; browser
  validation unchanged from the earlier offline Chromium result.

## Convergence (Phase 8: T020, T021)

Commands run from `/workspace/python/kuper` on 2026-12-23 with the cached
offline test environment. Regressions were added first and failed before
implementation; all pass after changes. No live GitLab validation was run.

### T020: preserve decision values while redacting at output boundaries (contradicts)

Implementation:

- `src/kuper/gitlab_activity.py`: collector returns raw result values again
  (decision payloads no longer mutated); collector diagnostics remain redacted
  at their print boundary. `KuperOutput.generate_report` accepts an optional
  `secret=None` argument; detail-state label/body selection, repository grouping
  and verified status decisions use raw values, then every rendered/literal
  field is redacted before HTML escaping, with a final HTML-string redaction as
  a safety net. `print_console_output` relies on the CLI redacted streams.
- `src/kuper/cli.py`: coverage decisions (`status == STATUS_INCOMPLETE`,
  verified-zero condition, incomplete exit, commit truthiness, `_detail_summary`
  selection) use raw result values; terminal diagnostics are redacted by the
  redacting stdout/stderr streams, report inputs are passed raw to the renderer
  with `secret=token`, and the report filename component uses a redacted
  username.

New regressions (offline E2E, `tests/e2e/test_trustworthy_reporting_offline.py`):

- `test_credential_overlapping_incomplete_status_preserves_coverage_decisions`:
  configured token `incomplete` with an incomplete zero-row result exits `1`,
  writes an artifact with gaps, never prints or embeds the verified-zero
  sentence, and contains no credential in stdout/stderr/HTML.
- `test_credential_overlapping_detail_states_preserves_detail_controls`:
  configured token `available` overlapping both `available` and `unavailable`
  detail states still selects the correct detail labels/bodies (rendered with
  `***`/`un***` redaction), keeps details collapsed with the diff only inside
  `<details>`, keeps coverage complete, and leaks no credential to terminal or
  HTML.

### T021: redact unexpected-exception process diagnostics (partial)

Implementation: `src/kuper/cli.py` wraps the post-config `_run` call in
`try/except SystemExit: raise / except Exception` inside the redacted-streams
context, writes `traceback.format_exc()` through the redacted stderr stream and
exits `1`, so interpreter-rendered traceback stderr cannot expose the credential.

New regression (offline subprocess):
- `test_unexpected_exception_after_config_redacts_interpreter_diagnostics` runs
  a separate `python -c` process importing `kuper.cli` with a fake service whose
  `create_transport` raises `RuntimeError("unexpected transport setup failure
  for " + token)`; asserts nonzero exit status, `RuntimeError` traceback present,
  credential absent from combined stdout/stderr, redacted `***` message present,
  and no report artifact in the subprocess working directory.

### Convergence test and tool results

- Targeted Phase 8 regressions: **3 passed**.
- Unit suite (`tests/unit`): **131 passed** (includes 1 new unit test from
  Phase 7 config redaction; no Phase 8 unit additions).
- Offline E2E suite (`tests/e2e/test_trustworthy_reporting_offline.py`):
  **34 passed** (includes the two T020 cases and the T021 subprocess case).
- Combined selected offline suite (`tests/unit` + offline E2E): **165 passed**.
- Subprocess result (T021): the in-test subprocess returned exit status `1`,
  produced the redacted traceback, and leaked no credential.
- Compile/lint/type gate (same Python 3.13.5 tool env as prior sections):
  - `black --check` all four files -> **exit 0**;
  - `isort --check-only` all four files -> **exit 0**;
  - `pylint src/kuper/cli.py src/kuper/gitlab_activity.py` -> **exit 0**, rated
    **9.79/10** (broad-exception-caught reported for the intentional T021
    catch-all; below fail-under threshold);
  - `mypy --cobertura-xml-report /opt/data/cache/scratch/kuper-002/mypy-report-s3 src/kuper`
    -> **exit 0**, `Success: no issues found in 4 source files`.
- Convergence mapping:
  - T020 (FR-003, FR-009, T018 contract change): collector/CLI/render decision
    preservation + two overlapping-token E2E regressions pass.
  - T021 (FR-009, Constitution III): unexpected-exception subprocess regression
    passes alongside prior redaction regressions.
- Remaining unverified/blocked items: no live GitLab validation run (not
  authorized/required); production load unmeasured; browser behavior unchanged
  from Phase 5 offline Chromium evidence. No report artifacts were added to the
  source diff.

## Convergence (Phase 9: T022, T023)

Commands run from `/workspace/python/kuper` on 2026-12-23 with the cached
offline test environment. Regressions were written first and failed before
implementation; all pass after changes. No live GitLab validation was run.

### T022: non-integer SystemExit credential sanitization (contradicts)

Implementation: `src/kuper/cli.py` now catches `SystemExit` inside the
redacted-streams context. `None` and integer codes are re-raised unchanged to
preserve exit semantics; any non-integer code is converted with
`redact_secret_text(code, token)` and re-raised as `SystemExit(redacted)` before
the interpreter writes diagnostics, preventing uncaught string SystemExit
messages from leaking the credential after configuration.

Regressions (offline E2E / subprocess, `tests/e2e/test_trustworthy_reporting_offline.py`):

- `test_non_integer_system_exit_after_config_redacts_credential_message`:
  separate `python -c` process raises
  `SystemExit("Error: transport setup stopped with " + token)` after config;
  asserts exit status `1`, no credential in combined stdout/stderr, redacted
  `Error: transport setup stopped with ***` message, no traceback, no artifact.
- `test_integer_system_exit_after_config_preserves_exit_code`: in-process
  `SystemExit(7)` after config preserves exit code `7`, leaks no credential, and
  writes no report.

### T023: preserve markup/controls/notice and fail safely on static conflicts (contradicts)

Implementation:

- `src/kuper/gitlab_activity.py`: removed the blanket final HTML string
  redaction (which could corrupt tags, attributes, controls script, or the exact
  notice when a credential overlapped them). Dynamic fields remain redacted
  before HTML escaping and detail/status decisions use raw values. After slot
  filling, if the credential still appears in the assembled document (meaning
  it conflicts with mandatory static report content/markup/notice), report
  generation raises a redacted `KuperReportError` before creating or replacing
  any artifact; CLI reports the failure and does not announce a report.
- `src/kuper/templates/template.html`: removed the static
  `.status-incomplete` CSS selector containing a coverage-status token so
  credentials overlapping `incomplete`/`complete` can still be redacted from
  dynamic status output without corrupting valid HTML markup; status text,
  coverage class attribute, controls, script and exact Polish notice remain
  intact for non-conflicting runs.

Regressions:

- `test_credential_overlapping_markup_or_notice_fails_without_writing_report`:
  loops credentials overlapping markup (`div`, `details`, `class`, `button`)
  and mandatory notice text (`raport`, `Niniejszy`); each must exit nonzero,
  contain no credential in `SystemExit` message or stdout/stderr, print no
  `Report generated:` announcement, write no HTML artifact, and report the
  static-content conflict.
- `test_nonconflicting_credential_preserves_html_markup_controls_and_notice`:
  a credential embedded only in dynamic row/diff content is redacted while the
  exact FR-005 notice, closed single `<details>`/`</details>`, both bulk
  buttons, balanced `<div>` markup and redacted summary/diff text remain valid.

### Convergence test and tool results

- Targeted Phase 9 regressions: **4 passed**.
- Targeted Phase 8+9 combined redaction/error cases: **7 passed**.
- Unit suite (`tests/unit`): **131 passed** (no Phase 9 unit additions).
- Offline E2E suite (`tests/e2e/test_trustworthy_reporting_offline.py`):
  **38 passed**.
- Combined selected offline suite: **169 passed**.
- T022 subprocess result: the non-integer SystemExit subprocess exited `1`,
  printed the redacted message, and produced no traceback or credential.
- Compile/lint/type gate (same Python 3.13.5 tool env as prior sections):
  - `black --check` all four files -> **exit 0**;
  - `isort --check-only` all four files -> **exit 0**;
  - `pylint src/kuper/cli.py src/kuper/gitlab_activity.py` -> **exit 0**, rated
    **9.79/10** (broad-exception-caught remains for the intentional catch-all);
  - `mypy --cobertura-xml-report /opt/data/cache/scratch/kuper-002/mypy-report-s4 src/kuper`
    -> **exit 0**, `Success: no issues found in 4 source files`.
- Convergence mapping:
  - T022 (FR-009, Constitution III, T021): subprocess non-integer SystemExit
    regression + integer exit preservation pass.
  - T023 (FR-005, FR-006, FR-009, T020): markup/notice overlap safe-failure
    regression + non-conflicting markup/controls/notice preservation pass.
- Remaining unverified/blocked items unchanged: no live GitLab validation was
  run (not authorized/required); production load unmeasured; browser behavior
  unchanged from Phase 5 offline Chromium evidence; no report artifacts added
  to the source diff.

## Convergence (Phase 10: T024)

Commands run from `/workspace/python/kuper` on 2026-12-23 with the cached
offline test environment. Regression written first (failed before
implementation); all pass after changes. No live GitLab validation was run.

### T024: unambiguous incomplete indication when credential overlaps coverage label (contradicts)

Implementation:

- `src/kuper/cli.py`:
  - added `_display_status(status, secret)`: if a credential does not occur in
    the raw status value, the existing `complete`/`incomplete` label is shown;
    if it overlaps, a semantically unambiguous replacement label is selected
    from safe candidates that do not contain the credential (`NOT VERIFIED`
    for incomplete, `VERIFIED` for complete). If no safe label exists, the CLI
    fails safely before emitting status lines, writing a report, or announcing
    a report path.
  - added `_incomplete_footer(secret)`: keeps the existing incomplete footer
    verbatim when safe; when the credential overlaps it, substitutes a
    credential-free partial-verification message that still states required
    evidence is missing; if none is safe, fails safely before report output.
  - terminal `Coverage status:` and HTML `report_status` now use the same
    selected label so report and terminal agree (FR-003); raw status continues
    to drive exit code, verified-zero distinction, gap handling and the
    verified-zero sentence decision.
  - report metadata passes the display label separately from a fixed
    status class (`alert`/`ok`) so the class never contains coverage-label
    words that a credential could overlap.
- `src/kuper/gitlab_activity.py` / `templates/template.html`: added the
  `report_status_class` slot (defaults derived from raw report status for
  direct callers) and separated it from the visible status text slot; the
  static conflict check from T023 still applies after assembly.

Regression (offline E2E, `tests/e2e/test_trustworthy_reporting_offline.py`):

- `test_token_complete_with_incomplete_coverage_identifies_incomplete_without_leak`:
  configured credential `complete`, incomplete coverage with one verified row
  and a coverage gap, `--report` run. Asserts exit code `1`, token absent from
  terminal stdout/stderr and HTML, no ambiguous `in***` text, terminal
  `Coverage status: NOT VERIFIED` and HTML
  `Coverage status:</strong> NOT VERIFIED` agreement, credential-free partial
  footer, no verified-zero claim, and gap/row still present in both outputs.

### Convergence test and tool results

- Targeted Phase 10 regression: **1 passed**.
- Targeted Phase 8-10 label/redaction/error selection: **6 passed**.
- Unit suite (`tests/unit`): **131 passed** (no Phase 10 unit additions).
- Offline E2E suite (`tests/e2e/test_trustworthy_reporting_offline.py`):
  **39 passed**.
- Combined selected offline suite: **170 passed**.
- Compile/lint/type gate (same Python 3.13.5 tool env as prior sections):
  - `black --check` all four files -> **exit 0**;
  - `isort --check-only` all four files -> **exit 0**;
  - `pylint src/kuper/cli.py src/kuper/gitlab_activity.py` -> **exit 0**, rated
    **9.78/10** (broad-exception-caught remains for the intentional catch-all);
  - `mypy --cobertura-xml-report /opt/data/cache/scratch/kuper-002/mypy-report-s5 src/kuper`
    -> **exit 0**, `Success: no issues found in 4 source files`.
- Convergence mapping:
  - T024 (Constitution V, FR-003, US1/AC3, T020): token `complete` overlap with
    incomplete coverage now produces unambiguous matching terminal/HTML labels
    without credential disclosure, preserves exit 1, gaps, verified-row output
    and no verified-zero claim; safe failure path exists if no safe label can
    be formed.
- Remaining unverified/blocked items unchanged: no live GitLab validation was
  run (not authorized/required); production load unmeasured; browser behavior
  unchanged from Phase 5 offline Chromium evidence; no report artifacts added
  to the source diff.

## Closing freeze note (2026-12-23)

Feature 002 is implemented and frozen on branch `develop`. Final offline
baseline: plain `python -m pytest -q` passes 259 offline tests (6 live E2E
tests deselected); Black, isort, pylint and mypy pass. No live GitLab
validation was run; live validation remains opt-in and separately authorized.
Historical convergence logs above are unchanged.
