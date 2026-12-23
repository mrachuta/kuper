---
description: "Implementation and validation tasks for the existing KUPer HTML report"
---

# Tasks: HTML Commit Report

**Input**: [Specification](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), [CLI contract](contracts/cli.md), and [quickstart](quickstart.md).
**Tests**: Required by the constitution. Use simulated GitLab, dummy credentials, deterministic UTC clocks, and disposable output directories. Do not select the credentialed E2E suite.
**Format**: `[ID] [P?] [Story?] Description`; `[P]` marks tasks that can start together after their dependencies and have disjoint write paths. Paths are relative to the repository root.

## Phase 1: Setup

- [X] T001 Confirm the active feature, preserve existing working-tree edits, and run the offline baseline command in `specs/002-html-commit-report/quickstart.md`; compare with the 139-pass, two-period-fixture-failure baseline in `specs/002-html-commit-report/research.md` and record any differences in scratch.

## Phase 2: Foundational

- [X] T002 Make the two report-title tests in `tests/unit/test_kuper_unit.py` deterministic: align their fixed UTC clocks, requested dates, and stubbed effective periods without weakening assertions or changing production date handling; rerun both tests (depends on T001).

## Phase 3: User Story 1 - Generate a report of collected commits (P1)

**Goal**: Extend existing `--report` output to every returned coverage result without recollecting or changing coverage.
**Independent test**: Run the offline CLI cases with and without `--report`; compare the written report, console announcement, exits, and captured requests against known fixture outcomes.

- [X] T003 [US1] In `tests/e2e/test_trustworthy_reporting_offline.py`, add a failing verified-zero artifact and announcement check. Add or retain neighboring assertions for incomplete coverage with zero or some verified rows and omitted `--report` with no artifact or optional diff requests; exercise the real collector with simulated HTTP for at least one of these or T005's cases (US1/AC2-4; depends on T002).
- [X] T004 [US1] In `src/kuper/cli.py`, `src/kuper/gitlab_activity.py`, and `src/kuper/templates/template.html`, extend the existing `--report` path to every returned coverage result. Preserve the existing filename, destination, terminal mode and request limit. Respect the model rule: "Complete plus no rows is verified zero. Incomplete plus no rows is not verified zero; retain the status and gaps." Use the contract's verified-zero wording and retain exit 1 for incomplete coverage. Run T003's checks (FR-001, FR-003, FR-007; depends on T003).
- [X] T005 [US1] Extend `tests/e2e/test_trustworthy_reporting_offline.py` to check independently expected multi-repository rows, repeated evidence for one full ID, and two different full IDs with the same short ID. Check one summary per distinct commit and compare source links, dates, subject, branch, repository, period, scope and coverage with the fixture and terminal where displayed. In `tests/unit/test_kuper_unit.py`, add a failing literal-text regression for Polish text, markup-like strings and template-slot-like strings; check the report and diagnostics for absence of the dummy credential in the offline CLI cases (US1/AC1, AC7-8; depends on T004).
- [X] T006 [US1] Update `KuperOutput` in `src/kuper/gitlab_activity.py` only where T005 exposes a gap: substitute recognized slots once, preserve literal text and existing link validation, and keep direct calls without optional metadata usable. Respect the model rule: "Ordered rows are rendered once, without new filtering, deduplication or sorting." Rerun T005's checks; do not alter the collector or coverage rules (FR-002, FR-009; depends on T005).
- [X] T007 [US1] In `tests/e2e/test_trustworthy_reporting_offline.py`, cover invalid input and a fatal collection failure before a result. Extend the write-failure case to inject a filesystem failure at replacement, assert nonzero exit, no successful path announcement, no new final artifact, and no leftover temporary report in scratch; exercise the real writer. Fix only demonstrated regressions in `src/kuper/cli.py` or `src/kuper/gitlab_activity.py` and rerun these cases (US1/AC5-6, FR-008; depends on T006).
- [X] T008 [US1] Run the focused offline suites in `specs/002-html-commit-report/quickstart.md` for US1 and record the actual results for US1/AC1-8, SC-001 and SC-004 in scratch (depends on T007).

## Phase 4: User Story 2 - Understand the report at a glance (P1)

**Goal**: Make the exact Polish notice, effective UTC period, and UTC generation date visible before commit entries.
**Independent test**: Use the existing offline CLI fixture to produce explicit-end, omitted-end, verified-empty and UTC-midnight reports; check the header independently of commit details.

- [X] T009 [US2] In `tests/e2e/test_trustworthy_reporting_offline.py`, add failing header assertions for explicit-end, omitted-end and UTC-midnight cases (including an empty artifact). Compare the parsed notice character-for-character with FR-005 in `specs/002-html-commit-report/spec.md`, require it immediately after the title and outside disclosures, and assert independently expected date and cutoff values (US2/AC1-3, SC-002; depends on T008).
- [X] T010 [US2] Pass the generation date through `src/kuper/cli.py` and `src/kuper/gitlab_activity.py` and render it alongside the existing period in `src/kuper/templates/template.html`; add the static Polish notice verbatim from FR-005 immediately below the title and mark its language. Implement the model rules: "An explicit end date is inclusive in UTC; an omitted end uses the actual UTC run-start cutoff. Generation date is sampled separately at the report write stage." Display a separately labeled `YYYY-MM-DD` UTC date without changing the existing filename convention or classifying commits as creative work (FR-004, FR-005; depends on T009).
- [X] T011 [US2] Run the header tests and inspect a generated report against `specs/002-html-commit-report/quickstart.md`, including the verified-empty header and separate midnight cutoff and generation date; record US2/AC1-3 and SC-002 results in scratch (depends on T010).

## Phase 5: User Story 3 - Expand and collapse commit details (P2)

**Goal**: Keep summaries visible with offline keyboard and pointer controls for each entry or all entries.
**Independent test**: Open the multi-commit and empty fixture artifacts in a browser with networking disabled. Try individual and global toggles without activating source links.

- [X] T012 [US3] In `tests/e2e/test_trustworthy_reporting_offline.py`, add failing artifact assertions that available diff text appears only inside a closed disclosure and that empty reports have no actionable controls. Cover available, unavailable and omitted detail states and check that optional detail failure retains the commit and coverage (US3/AC1-3, FR-006, FR-007; depends on T011).
- [X] T013 [US3] Update `src/kuper/templates/commit_template.html`, `src/kuper/templates/template.html`, and `src/kuper/gitlab_activity.py` to retain the native individual disclosures and local bulk buttons, keeping summaries outside them. Respect the model rules: "Do not copy available diff text into the visible summary." and "With zero entries, there are no actionable controls." Keep unavailable and omitted status distinguishable on expansion, and make the bulk script safe when there are no controls. Rerun T012's checks (FR-006, FR-007; depends on T012).
- [X] T014 [US3] Run the offline browser walkthrough in `specs/002-html-commit-report/quickstart.md`. Use pointer and keyboard to show one entry changes independently and bulk actions change every entry without hiding the notice or summaries. Verify unavailable detail, zero-entry controls, and SC-003's first-attempt header review and two control activations; record actual results or a browser blocker in scratch (US3/AC1-3, SC-003; depends on T013).

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T015 [P] Update `README.md` for the existing `--report` flag: cover the separate UTC generation date, verified-empty artifact, and offline detail controls without implying broader commit coverage (depends on T014).
- [X] T016 [P] Run the full selected offline tests and configured lint/type commands in `specs/002-html-commit-report/quickstart.md`; record pass/fail, counts, and any blockers in scratch. Confirm preserved request limits, no credential exposure, and no report artifacts in the source diff. Do not run live GitLab validation; any optional live check requires separate approval (depends on T014).
- [X] T017 Review the final diff and compare evidence against `specs/002-html-commit-report/spec.md` and `specs/002-html-commit-report/contracts/cli.md`; report any remaining failure or unverified requirement instead of claiming acceptance (depends on T015, T016).

## Dependencies & Execution Order

`T001 -> T002 -> US1 (T003-T008) -> US2 (T009-T011) -> US3 (T012-T014) -> {T015, T016} -> T017`

- US1 owns the shared report flow and extends it to empty artifacts; US2 uses the same CLI and template for all outcomes. US3 uses the same renderer and artifact fixtures. Verify each story independently at its checkpoint, but do not implement these overlapping phases in parallel.
- Within each story, run the focused failing check before making the corresponding behavior change. Existing behavior checks may already pass and must continue to pass.

## Parallel Execution Examples

| Story | Safe scheduling |
| --- | --- |
| US1 | Run focused renderer and CLI test commands independently in separate scratch directories after T007. Do not split simultaneous edits to the shared offline fixture file. |
| US2 | After T010, inspect explicit-end and omitted-end/UTC-midnight artifacts independently with separate scratch outputs. T011 combines the evidence. |
| US3 | After T013, the artifact tests and the real-browser walkthrough can run independently. Use separate fixture outputs and capture the browser result in T014. |
| Final checks | T015 only edits `README.md`; T016 only reads source and writes verification outputs in scratch. Either can start after T014. |

## Implementation Strategy

The smallest end-to-end checkpoint is US1 after setup and foundation: prove the existing CLI writes correct nonempty, empty, and incomplete artifacts without changing collection. It is not the final feature. For delivery, add US2's exact notice and date, deliver or verify US3's required controls, and pass Phase 6 and the offline browser gate. No live activity is required or authorized by this task list.


## Phase 7: Convergence

- [X] T018 CRITICAL: Prevent the configured credential from appearing in collected report fields, terminal output, or diagnostics, and add offline regression tests with the dummy credential embedded in collected content and error paths per Constitution III, Constitution V, FR-009 (contradicts)
- [X] T019 Preserve the actual UTC run-start cutoff including fractional seconds consistently in terminal and HTML period labels, with deterministic fractional-second coverage per FR-004, US2/AC3 (partial)


## Phase 8: Convergence

- [X] T020 CRITICAL: Preserve original coverage status and detail control values for all decisions while redacting sensitive data at output boundaries; add offline regression cases where the configured credential overlaps incomplete and detail status values, verifying incomplete exit and no verified-zero claim per Constitution V, FR-003, T018 (contradicts)
- [X] T021 CRITICAL: Prevent unexpected exceptions after configuration from exposing the configured credential in process diagnostics, including interpreter-rendered stderr; add an offline subprocess regression exercising exception unwinding per Constitution III, FR-009, T018 (partial)


## Phase 9: Convergence

- [X] T022 CRITICAL: Sanitize configured credentials in non-integer SystemExit messages arising after configuration before the interpreter writes diagnostics, preserving exit semantics; add an offline subprocess regression per Constitution III, FR-009, T021 (contradicts)
- [X] T023 CRITICAL: Preserve valid HTML markup, offline controls, and the exact mandatory notice while preventing credential disclosure; safely fail without announcing a report when a credential conflicts with mandatory static report content and the requirements cannot both be met, and add offline regressions for credentials overlapping markup and notice text per FR-005, FR-006, FR-009, T020 (contradicts)


## Phase 10: Convergence

- [X] T024 CRITICAL: Ensure reports and terminal output unambiguously identify incomplete coverage when the configured credential overlaps a coverage label, without exposing the credential; fail safely without announcing a report if the required indication cannot be represented, and add an offline acceptance regression for the token complete with incomplete coverage per Constitution V, FR-003, US1/AC3, T020 (contradicts)
