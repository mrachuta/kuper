# Tasks: Redesigned Commit Report Template

**Input**: Design documents from `/specs/008-report-template-redesign/`
**Prerequisites**: plan.md (required), spec.md (required for user stories), research.md, data-model.md, contracts/report.md, quickstart.md
**Tests**: Included — the project constitution requires deterministic offline tests and regression coverage for behavior changes.

**Organization**: Tasks are grouped by user story to enable independent implementation and testing of each story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (e.g., US1, US2, US3)
- Include exact file paths in descriptions

## Path Conventions

- Single project: `src/kuper/`, `tests/` at repository root; packaged templates in `src/kuper/templates/`.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Confirm the untouched baseline before editing templates.

- [X] T001 Record the pre-change baseline by running the offline suite command in `specs/008-report-template-redesign/quickstart.md` and confirm `git status` shows no local modifications outside `specs/008-report-template-redesign/`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Formatting helpers and report metadata/slot plumbing shared by all stories.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete

- [X] T002 [P] Add failing formatter tests in `tests/unit/test_report_formatting.py` for header ISO period `YYYY-MM-DD – YYYY-MM-DD` (explicit end and omitted end using effective inclusive end date), exact UTC period boundaries (explicit end and omitted-end run-start wording, no `cut-off`/`cutoff` tokens), and UTC generation timestamp `YYYY-MM-DD HH:MM UTC` independent of the period boundary across UTC midnight
- [X] T003 Implement the period/timestamp formatter helpers in `src/kuper/cli.py` (`_period_header_dates`, `_period_exact_utc`, `utc_generation_timestamp`) without altering the existing terminal `_period_summary` display or local filename timestamp
- [X] T004 [P] Add failing renderer metadata/slot tests in `tests/unit/test_report_html_safety.py` for new slot defaults, `report_scope` no longer consumed, and raw HTML slots (`commits`, `report_controls`, `report_gaps_alert`) only produced through existing escaping/redaction while unknown slots stay untouched
- [X] T005 Update `KuperOutput.generate_report` in `src/kuper/gitlab_activity.py` metadata defaults and slot assembly for the redesigned report (new escaped footer/header metadata keys, removal of the `report_scope` slot, safe renderer-built raw slots) while preserving single-pass substitution, credential refusal and atomic write

**Checkpoint**: Foundation ready — user stories can begin

---

## Phase 3: User Story 1 - Identify the report and its companion note at a glance (Priority: P1) 🎯 MVP

**Goal**: Header shows the verbatim Polish notice directly below the title, the account, ISO period dates, exact UTC generation timestamp and coverage status, with English interface chrome.

**Independent Test**: Generate explicit-end and omitted-end reports offline and inspect the header without expanding anything; compare the notice character-for-character and check the displayed fields.

- [X] T006 [US1] Update test helpers and add failing header acceptance tests in `tests/e2e/conftest.py`, `tests/e2e/test_offline_reporting_e2e.py`, and `tests/unit/test_kuper_unit.py` for: notice verbatim and first element after `</h1>`, account, ISO header period `YYYY-MM-DD – YYYY-MM-DD`, `Generated (UTC):` with `YYYY-MM-DD HH:MM UTC`, always-visible `Coverage status:`, English labels apart from the notice, and independent omitted-end boundary vs generation date across UTC midnight
- [X] T007 [US1] Rewrite the header region and header CSS in `src/kuper/templates/template.html`: `<h1>` title, verbatim Polish notice `<p lang="pl" class="report-notice">` as the first block after the title, then account/period/generated/status metadata in a prominent header card using English chrome
- [X] T008 [US1] Wire the redesigned header metadata in `src/kuper/cli.py` report creation: pass `report_period` (ISO header dates), `report_generated` (UTC `YYYY-MM-DD HH:MM UTC`), and `report_account` into `report_meta` while keeping report gating, title semantics and exit codes unchanged

**Checkpoint**: User Story 1 works and is independently testable

---

## Phase 4: User Story 2 - See coverage status immediately and gaps only when relevant (Priority: P1)

**Goal**: Coverage status is always in the header; known gaps appear as a prominent alert only for incomplete reports; complete and verified-zero reports stay clean and distinct.

**Independent Test**: Generate complete, incomplete-with-rows, incomplete-without-rows and verified-zero reports; check header status, alert presence, exact zero-match sentence and exit codes.

- [X] T009 [US2] Add failing acceptance/layout tests in `tests/e2e/test_offline_reporting_e2e.py` and `tests/unit/test_report_html_safety.py` for: no gaps markup anywhere in complete reports, prominent gaps alert near the header only for incomplete reports with exit code 1, preserved sentence `No qualifying commits found within the verified scope.` for verified zero, and gap text escaped/redacted in the alert
- [X] T010 [US2] Implement the conditional gaps alert in `src/kuper/gitlab_activity.py` (renderer builds escaped/redacted `report_gaps_alert` only for incomplete/alert status) and update `src/kuper/templates/template.html` alert markup/CSS near the header while removing any complete-report gaps display

**Checkpoint**: User Stories 1 and 2 both work independently

---

## Phase 5: User Story 3 - Scan commits and expand only what needs inspection (Priority: P2)

**Goal**: Commits stay grouped by repository with preserved fields and per-entry availability states; details start collapsed and per-entry plus Expand all/Collapse all controls work offline by keyboard and pointer; zero entries have no controls.

**Independent Test**: Open a saved multi-repository report offline, verify grouping/metadata/diff states, toggle one entry and all entries by pointer and keyboard, and confirm zero-row report has no toggles.

- [X] T011 [US3] Add/update failing interaction and entry tests in `tests/unit/test_report_details.py`, `tests/unit/test_report_html_safety.py`, and `tests/e2e/test_offline_reporting_e2e.py` for preserved repository grouping, link/subject/date/short identifier/branch labels, per-entry optional-detail states (`not_requested`/`available`/`unavailable`), collapsed-by-default details, keyboard/pointer operable per-entry and `Expand all`/`Collapse all` controls offline, no controls for zero entries, and distinct short-ID collisions/literal escaping
- [X] T012 [P] [US3] Restyle `src/kuper/templates/commit_template.html` preserving subject link, reporting date, short identifier, branch, `Optional detail:` availability states, `Details and Diff` summary and native collapsed `<details>` markup
- [X] T013 [P] [US3] Update `src/kuper/templates/template.html` commit-list/controls markup, CSS and local script for the redesigned layout: details collapsed by default, per-entry toggle, `Expand all`/`Collapse all`, script safe when controls are absent, responsive/print styling, no external assets; preserve renderer repository grouping in `src/kuper/gitlab_activity.py`

**Checkpoint**: User Stories 1–3 work independently and together

---

## Phase 6: User Story 4 - Keep scope noise out and technical particulars discreet (Priority: P3)

**Goal**: Remove Scope section and all `cut-off`/`cutoff` wording; move exact UTC period boundaries, GitLab instance and account into a muted technical footer in small print.

**Independent Test**: Open reports with configured excludes and both explicit/omitted end dates; confirm no Scope/excludes/projects/branches/author aliases or cutoff tokens appear, and the footer shows exact UTC period, instance and account in muted small print.

- [X] T014 [US4] Add failing footer/absence tests in `tests/e2e/test_offline_reporting_e2e.py`, `tests/unit/test_report_html_safety.py`, and `tests/unit/test_kuper_unit.py` for: no Scope section or scope listings (excludes, projects, branches, aliases/authors), absence of tokens `cut-off` and `cutoff` in source/rendered text, muted footer with exact UTC boundaries for explicit end and omitted end (run-start wording), GitLab instance and account, optional-details summary, and removal of `report_scope` from report metadata
- [X] T015 [US4] Update `src/kuper/templates/template.html`: remove the legacy summary/Scope section and add the muted `<footer class="tech-footer">` markup/CSS with exact period, instance, account and optional-details small print
- [X] T016 [US4] Update `src/kuper/cli.py` report metadata: stop supplying `report_scope`, supply `report_period_exact`, `report_instance`, and `report_account`, keep terminal `Report scope:` output and all coverage/exit behavior unchanged

**Checkpoint**: All user stories are independently functional

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Documentation and mandatory verification gates across stories.

- [X] T017 [P] Update the HTML report artifact section in `README.md` to describe the redesigned header, technical footer, absence of the Scope section and removal of cutoff wording (FR-014)
- [X] T018 Run the focused report/CLI suites and the full offline suite commands from `specs/008-report-template-redesign/quickstart.md`; fix regressions and record actual pass/fail/deselected counts
- [X] T019 Run the configured Black, isort, pylint and mypy checks from `specs/008-report-template-redesign/quickstart.md` once dev extras are available; record results or environmental blockers without claiming a pass
- [X] T020 Perform the offline real-browser walkthrough from `specs/008-report-template-redesign/quickstart.md` (notice/header/status before expanding, pointer and keyboard single/all toggles, collapsed details, zero-row no controls, print/responsive check); record actual outcome or blocker; do not run live GitLab suites

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — can start immediately
- **Foundational (Phase 2)**: Depends on Setup completion — BLOCKS all user stories
- **User Stories (Phase 3–6)**: Each depends on Phase 2 completion; execute sequentially in priority order (US1 → US2 → US3 → US4) because template/metadata changes accumulate in shared files
- **Polish (Phase 7)**: Depends on all user story phases; T017 can proceed in parallel with T018; T019/T020 follow the code/test stabilization

### User Story Dependencies

- **US1 (P1)**: After Phase 2; establishes header/notice/date fields and header metadata plumbing
- **US2 (P1)**: After Phase 2 and US1; builds conditional alert behavior on the header/template foundation
- **US3 (P2)**: After Phase 2 and US1; completes commit entry/control presentation and styling
- **US4 (P3)**: After Phase 2 and US1–US3; removes remaining Scope markup and adds footer metadata

### Within Each User Story

- Write/update the focused failing tests first and confirm failure before implementing
- Implement template and renderer/CLI changes to make those tests pass
- Complete the story checkpoint before moving to the next priority

### Parallel Opportunities

- Phase 2: T002 and T004 can run in parallel (different test files); after T002, T003 can run in parallel with T005 (different source files) once T002/T004 start
- Phase 5: T012 and T013 can run in parallel after T011 (different template files)
- Phase 7: T017 (`README.md`) can run in parallel with T018 (test execution)
- No parallel edits in `src/kuper/templates/template.html`, `src/kuper/cli.py`, or `tests/e2e/test_offline_reporting_e2e.py` across stories; keep those sequential

---

## Parallel Example: Foundational Phase

```bash
# Launch new test files together:
Task: "Add failing formatter tests in tests/unit/test_report_formatting.py"
Task: "Add failing renderer metadata/slot tests in tests/unit/test_report_html_safety.py"
```

## Parallel Example: User Story 3

```bash
# After interaction tests are in place, edit both templates in parallel:
Task: "Restyle src/kuper/templates/commit_template.html"
Task: "Update commit-list/controls markup and CSS in src/kuper/templates/template.html"
```

---

## Implementation Strategy

### MVP First (User Story 1)

1. Complete Phase 1 (baseline) and Phase 2 (shared formatters/metadata plumbing)
2. Complete Phase 3 (US1): header, verbatim notice placement, ISO dates, UTC generation timestamp, status, English chrome
3. **STOP and VALIDATE**: run focused header tests; inspect an offline report header
4. US2 and US4 remain incomplete for gaps behavior and footer/Scope removal at this point

### Incremental Delivery

1. Phase 1 + Phase 2 → shared foundation
2. US1 → header/notice/dates (MVP slice)
3. US2 → conditional gaps alert and coverage clarity
4. US3 → commit entry/controls presentation
5. US4 → Scope removal and technical footer
6. Polish → README, full offline/lint/browser gates

---

## Notes

- [P] tasks touch different files and have no incomplete dependencies
- Story labels map tasks to spec user stories; tests follow constitution and are mandatory here
- Do not run live GitLab E2E suites; all validation is offline/simulated
- Record actual verification results/blockers; never report unrun checks as passed

## Phase 8: Convergence

- [X] T021 Update the live E2E report-row parser in `tests/e2e/kuper_live_harness.py` (`_REPORT_COMMIT_RE` and `report_rows`) and its offline fixtures in `tests/e2e/test_live_harness_offline.py` to parse the redesigned `<article class="commit">`/`commit-meta`/span markup, and add regression coverage that the packaged renderer's report output yields every row and report-mode URL without running live GitLab suites, per FR-009 (contradicts)
- [X] T022 Update `tests/e2e/test_kuper_e2e.py::_check_report_artifact` and the verified-zero commit-row guard to replace the superseded terminal `Report period:` HTML substring check (which requires forbidden cutoff wording for omitted-end runs) and old `<div class="commit">` selector with assertions on the redesigned header ISO period, technical-footer exact UTC period and `<article class="commit">` markup, per FR-003/FR-007/FR-011 (contradicts)
