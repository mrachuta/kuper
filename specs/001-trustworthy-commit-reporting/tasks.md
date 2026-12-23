---
description: "Implementation tasks for trustworthy GitLab commit reporting"
---

# Tasks: Trustworthy GitLab Commit Reporting

**Input**: `specs/001-trustworthy-commit-reporting/`

**Prerequisites**: [spec](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), [CLI contract](contracts/cli.md), and [quickstart](quickstart.md). The constitution was an unratified template when these tasks were planned; ratified v1.0.0 (2026-12-23) applies to the gate in T039. Preserve existing worktree changes.

**Tests**: Use pytest and synthetic data; take each focused test from RED to GREEN before starting the next behavior slice on the same files. No credentials or live GitLab traffic during implementation checks.

## Format: `[ID] [P?] [Story] Description`

`[P]` marks tasks that can start together after their listed prerequisites; other tasks follow the indicated dependencies. Paths are relative to the repository root. Acceptance references use `USn/ACn`.

## Phase 1: Setup (Shared Infrastructure)

- [X] T001 Capture the offline baseline from `pyproject.toml` and `tests/unit/test_kuper_unit.py`: use the existing Python/pytest environment, run `python -m pytest -q -p no:cacheprovider tests/unit` and the explicitly local `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` case; record existing failures rather than running credentialed E2E cases.

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T002 Add the failing fake-clock/fake-transport test in `tests/unit/test_gitlab_transport.py` for three combined request starts per rolling second, including boundary timestamps and the fourth request waiting (depends on T001).
- [X] T003 Add the shared read transport in `src/kuper/gitlab_transport.py` with an injectable monotonic clock and sleeper, a single rolling gate, bounded request timeouts, and explicit GET attempts with implicit redirects and retries disabled; make T002 pass (depends on T002).

**Checkpoint**: A shared gated request seam exists before work on the collector; no GitLab calls are needed to verify it.

## Phase 3: User Story 3 - Protect normal GitLab work (Priority: P1)

**Goal**: Govern every read and preserve commit coverage when optional details fail.

**Independent Test**: Script a mixed request sequence including a profile lookup, pagination, throttling, and diffs; inspect start times, methods, destinations, and coverage without live traffic. The final CLI rate/outcome check follows report integration.

- [X] T004 [US3] Add failing tests in `tests/unit/test_gitlab_transport.py` for same-origin relative pagination, stopping on redirect or off-origin next link before forwarding credentials, pagination loops, and throttling with valid seconds/HTTP-date or invalid/missing delay; assert no early or hidden retry and safe stop on repeated throttling (depends on T003; US3/AC2-3, FR-007, FR-008, FR-010).
- [X] T005 [US3] Complete `src/kuper/gitlab_transport.py` with strict origin validation, explicit pagination and cycle detection, sanitized failures, and server-delay handling with at most one explicit retry after a usable delay; stop if the delay cannot be honored or the retry is throttled. Count the retry through the same gate; fail closed on redirects. Make T004 pass (depends on T004).
- [X] T006 [US3] Add failing service seam tests in `tests/unit/test_kuper_unit.py` proving profile, project metadata, list pages and diff requests share the same governed transport; assert all operations are reads and credentials are absent from diagnostics (depends on T005; US3/AC1, FR-007, FR-010).
- [X] T007 [US3] Route all current reads in `src/kuper/gitlab_activity.py` through one transport for the entire CLI run, preserving caller injection and carrying throttle or required-read failures to the eventual report outcome. Remove direct bypasses and make T006 pass (depends on T006).
- [X] T008 [US3] Add a failing optional-detail test in `tests/unit/test_report_details.py` for no diffs when disabled, metadata-only collection before optional diff requests, and unchanged commit coverage when an optional diff fails (depends on T007; US3/AC1, AC4).
- [X] T009 [US3] Separate optional detail retrieval from commit collection in `src/kuper/gitlab_activity.py`; model detail as "One of not requested, available, or unavailable; tracked separately from collection coverage." Keep requests on the same transport and make T008 pass (depends on T008).

**Checkpoint**: Rate and retry controls work independently with simulated reads. T023 verifies the final end-to-end rate cap and incomplete status.

## Phase 4: User Story 1 - Find my commits for a reporting period (Priority: P1)

**Goal**: Identify candidates from Activity and return a scoped, evidence-backed result.

**Independent Test**: Use an independently enumerated event and commit fixture. Verify selected repository/branch pairs, boundary dates, and distinct complete-empty versus incomplete outcomes through the CLI; requires the Phase 3 transport.

- [X] T010 [US1] Add failing period tests in `tests/unit/test_reporting_period.py` for explicit UTC bounds, same-day ranges, omitted cutoff, reversed/invalid dates, zero requests for rejected input, and accepted day 32 versus rejected day 33 (depends on T009; US1/AC1, AC5).
- [X] T011 [US1] Implement the period in `src/kuper/cli.py` and pass it to the collector in `src/kuper/gitlab_activity.py`: "explicit dates form a half-open interval [start midnight, day after end midnight). Omitted end uses the run-start cutoff. Reject invalid or reversed ranges and starts older than 32 UTC calendar days before networking." Make T010 pass (depends on T010; FR-002).
- [X] T012 [P] [US1] Add failing discovery checks in `tests/unit/test_push_discovery.py` for padded Activity date requests and exact UTC timestamp filtering, empty pages with a next link, repeated events, non-default branches, unrelated events/projects, namespace boundaries, and missing path/ref evidence (depends on T011; US1/AC1-3, AC6, US2/AC3).
- [X] T013 [P] [US1] Add failing CLI/HTML contract checks in `tests/e2e/test_trustworthy_reporting_offline.py` using a local fixture, with a stubbed result for the rendering slice: assert shared rows, period, scope and status, verified zero versus incomplete exit behavior, local write failure without a false path announcement, source link, no credential, and omitted versus unavailable details (depends on T011; US1/AC3-4, US3/AC3-4, SC-004).
- [X] T014 [US1] Implement discovery in `src/kuper/gitlab_activity.py`: use in-period authenticated-user push events only, keep distinct ranges per project/ref, and remove unconditional membership/default-branch scans. "Filter exclusions by whole path or namespace boundary before follow-up." Carry missing metadata to coverage rather than scanning broadly; make T012 pass (depends on T012, T013; FR-001, FR-005, FR-006).
- [X] T015 [US1] Add failing push-evidence cases in `tests/unit/test_push_evidence.py`: multi-commit ordinary updates, late pushes and old author dates, repeated ranges, bulk push with missing ref, creation without a verified base, deletion, rewrite, compare limits/failures and a late-page failure. Assert the exact expected occurrences and gaps independently, including a separate verified empty case (depends on T014; US1/AC1-3, AC6-7, SC-001, SC-002).
- [X] T016 [US1] Resolve event ranges in `src/kuper/gitlab_activity.py` using bounded immutable before/after evidence and cache exact repeated comparisons within a run. Accept targeted corroboration only when it establishes push membership. Enforce "Commit dates and current branch presence are not evidence of in-period push membership. Merge-request context can identify originals or generated results but cannot supply push timing by itself." Preserve distinct ranges, treat ref deletion as no additions when confirmed, and emit unresolved gaps for insufficient evidence. Use the model constraints "Event actor is not commit author. Multiple events may reference the same pair; preserve distinct ranges. Missing or contradictory required evidence is unresolved, not empty." Make T015 pass (depends on T015; FR-001, FR-006).
- [X] T017 [US1] Carry the verified row set and coverage result through `src/kuper/gitlab_activity.py`, `src/kuper/cli.py` and `src/kuper/templates/template.html`; make T013 pass against `specs/001-trustworthy-commit-reporting/contracts/cli.md`. Coverage gaps include "Stage, known project/ref or event, reason, and actionable description. No credentials. Gaps can coexist with verified rows." Make terminal/HTML status agree and separate optional detail states from coverage (depends on T013, T016; FR-006, FR-009, FR-010).

**Checkpoint**: Activity discovery, evidence, coverage and output can be checked with local fixtures before validating cross-project identity rules.

## Phase 5: User Story 2 - Count each contribution once (Priority: P1)

**Goal**: Attribute original commits to the correct author and emit a single row per full ID.

**Independent Test**: Feed independently enumerated occurrences with repeated branch/range sightings, forks, squash results, short-ID collisions and exclusions into the collector. Verify the expected authors, IDs, reporting dates and representative locations; requires Phase 4 evidence.

- [X] T018 [US2] Add failing attribution tests in `tests/unit/test_commit_attribution.py` for the authenticated primary email and any explicitly confirmed aliases, a merger different from the author, squash originals and generated merge/squash results, and exclusions for targeted MR lookups without losing an eligible sibling (depends on T017; US2/AC2-3).
- [X] T019 [US2] Implement consistent authorship and targeted MR attribution in `src/kuper/gitlab_activity.py`; use MR evidence to identify originals/generated results without assuming push timing or querying excluded projects, and pass T018 (depends on T018; FR-003, FR-005).
- [X] T020 [P] [US2] Add failing identity checks in `tests/unit/test_report_identity.py` for a duplicate across source, non-default target, MR and fork; a distinct full ID with the same short ID; selection stability when input order changes; and the earliest qualifying observation independently of the representative location (depends on T019; US2/AC1, SC-001).
- [X] T021 [P] [US2] Document report scope, observed push dates rather than authored or first-ever dates, per-report deduplication, 32-day bound, incomplete status and rate ceiling in `README.md`; keep CLI flags as described in `specs/001-trustworthy-commit-reporting/contracts/cli.md` (depends on T019).
- [X] T022 [US2] Deduplicate in `src/kuper/gitlab_activity.py` after eligibility and exclusions; enforce "Exactly one row per full commit ID per report; separate IDs sharing a short display ID remain separate. Use earliest qualifying in-period observation for the date; choose the display occurrence deterministically, favoring a verified target over its source where applicable." Make T020 pass (depends on T020, T021; FR-004).

**Checkpoint**: The independently enumerated reference set has the expected full IDs and no duplicates.

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T023 Add and run full-pipeline reference and transport cases in `tests/e2e/test_trustworthy_reporting_offline.py` without stubbing the collector. Check all US1/AC1-7, US2/AC1-3 and US3/AC1-4 with the focused tests cited above; fixture outcomes must prove SC-001/002, request timestamps must prove SC-003 including profile/pages/retries/diffs, and an HTML-only walkthrough must verify SC-004 (depends on T022).
- [X] T024 Run the two offline suites and the local subprocess baseline described in `specs/001-trustworthy-commit-reporting/quickstart.md`; reconcile stale tests that assumed broad scans or commit-date filtering in `tests/unit/test_kuper_unit.py` without removing valid coverage. Check existing CLI/launcher compatibility and record results (depends on T023).
- [X] T025 Record the operator-owned compatibility gate in `specs/001-trustworthy-commit-reporting/quickstart.md`: only after separate authorization, validate a narrowly scoped, read-only sample with independently known ordinary and unresolved pushes on the approved instance, one run under the cap, stopping on unexpected errors or throttling. Record the deployed version and results or an explicit approval/evidence blocker. Offline tests do not close this gate or establish production impact (depends on T024).

## Dependencies & Execution Order

- Setup -> Foundation -> US3 transport and optional details -> US1 collection and output -> US2 attribution and identity -> integrated offline verification -> separately authorized live compatibility gate.
- US3 exposes an independently testable transport; its final CLI confirmation depends on all stories. US1 needs the governed transport but not cross-project deduplication to exercise its own evidence fixtures. US2 needs US1's verified occurrences rather than querying GitLab independently.
- All dependencies attached to checklist items refer to earlier tasks. The readiness check in T025 is independent of task-list generation; do not make a live request to close a documentation task.

## Parallel Examples

- US1: T012 and T013 can run together after T011; their write paths are disjoint, and the CLI contract test starts with provided fixture results.
- US2: T020 and T021 can run together after T019; one modifies an identity test file, the other only `README.md`.
- US3: No safe parallel group within the story. Tests and fixes share the request path and must land in RED/GREEN order before collection work starts.

## Implementation Strategy

**MVP:** Deliver US1 with the US3 rate and failure controls and US2's duplicate and attribution rules. No standalone US1 release is acceptable. Validate the existing CLI and HTML surfaces offline before requesting any live compatibility check.

**Incremental delivery:** First prove transport in isolation, then validate push evidence and status, then integrate report identity and run the cross-story fixture. Keep missing GitLab evidence visible as incomplete; do not make the reported set look complete by substituting author timestamps or sweeping undiscovered branches.


## Phase 7: Convergence

- [X] T026 CRITICAL: Require evidence that each MR-derived original belongs to the specific observed push; when a missing base or failed comparison cannot establish push membership, retain an explicit coverage gap rather than treating MR membership as proof, with creation and failed-comparison regression cases per FR-001 and T016 (contradicts).
- [X] T027 Verify immutable push ranges using the correct direct comparison semantics, including rewritten and divergent histories; never treat merge-base-only or otherwise ambiguous membership as verified, and add independent regression cases per FR-001 and FR-006 (partial).
- [X] T028 Stop all further GitLab requests for the run after a terminal throttle or an unhonorable retry delay, preserving known rows and reporting the coverage gap; test required and optional request paths per FR-008 and US3/AC3 (contradicts).
- [X] T029 Classify generated merge and squash results for re-pushed commits even when related merge requests were last updated before the reporting period; if classification cannot be verified, report incomplete coverage rather than counting a generated result per FR-003 and FR-006 (partial).
- [X] T030 Validate required push-range response entries, full commit identifiers, and author identity evidence; record scoped coverage gaps instead of silently discarding malformed or unattributable commits, with regression cases per FR-001, FR-004 and FR-006 (partial).
- [X] T031 Replace diff-producing repository comparisons with a bounded, governed push-evidence approach that does not request diffs when optional details are off; if the deployed API cannot support it, surface the unresolved coverage and compatibility constraint rather than claim conformance per US3/AC1 and FR-001 (contradicts).
- [X] T032 Render all accepted author identities and the effective omitted-end run-start cutoff consistently in terminal and HTML reporting scope and period, with matching-output tests per FR-001 and FR-009 (partial).
- [X] T033 Extend the offline full-pipeline reference fixtures to independently check direct versus merge-base comparisons, MR-only fallback attribution, and cessation of requests after terminal throttling, then rerun the offline acceptance suites per T023 and SC-001 through SC-003 (partial).


## Phase 8: Convergence

- [X] T034 Follow every page of commit-associated merge request classification through the governed transport, and mark coverage incomplete on a failed or unverifiable page; add a regression with a generated result on a later page per FR-003, FR-006 and T029 (partial).
- [X] T035 Preserve verified commit coverage when a terminal throttle affects only optional diff retrieval; stop further requests and mark affected details unavailable without turning complete commit coverage incomplete, with regression cases per FR-009 and US3/AC4 (contradicts).
- [X] T036 Exclude generated multi-parent merge commits even when no merge request associates them, using verified commit evidence and reporting a coverage gap where classification is ambiguous; add a non-MR merge regression per FR-003 (partial).


## Phase 9: Convergence

- [X] T037 Validate the merge and squash classification fields for every associated merge request, distinguishing explicit null values from missing or malformed evidence; report incomplete coverage when generated-result status cannot be established, and add regressions per FR-003, FR-006 and T029 (partial).
- [X] T038 Validate that branch-deletion event metadata consistently establishes a deletion before treating it as adding no commits; mark contradictory or insufficient deletion evidence as a scoped coverage gap and add regression cases per FR-001, FR-006 and T016 (contradicts).


## Phase 10: Constitution gate

- [X] T039 Run and record the ratified constitution's local gate (Constitution II and Development Workflow) for the completed 001 change set: `python -m black --check src tests`, `python -m isort --check-only src tests`, `python -m pylint --rcfile=pyproject.toml src/kuper`, `python -m mypy src/kuper`, and the offline suites from `quickstart.md`; record commands and results in `verification.md` (constitution v1.0.0, ratified 2026-12-23; depends on T038).
