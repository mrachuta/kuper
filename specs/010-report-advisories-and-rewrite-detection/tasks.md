---
description: "Task list for Report Advisories and Rewrite Detection"
---

# Tasks: Report Advisories and Rewrite Detection

**Input**: Design documents from `/specs/010-report-advisories-and-rewrite-detection/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/advisories-and-rewrite-detection.md](contracts/advisories-and-rewrite-detection.md), [quickstart.md](quickstart.md)

**Tests**: Required by the feature specification (comprehensive offline pytest matrix plus opt-in live scenarios) and the constitution. Test-first slices are ordered test before implementation. Live tasks must never run without explicit operator authorization; offline collect-only/authorization checks are part of delivery.

**Organization**: Tasks are grouped by user story to enable independent implementation and testing. Shared test doubles are foundational; production advisory aggregation is implemented in US1 and reused by US2–US4.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Which user story this task belongs to (US1, US2, US3, US4)
- Every task includes an exact file path.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Confirm the existing single-package CLI structure and dependency constraints; no new runtime dependencies or project scaffolding are required.

- [X] T001 Confirm Python >=3.9 and dependency constraints remain unchanged in pyproject.toml and requirements.txt, with no new runtime packages or entry points added.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Extend shared test doubles needed by every story. No production code is changed in this phase.

**⚠️ CRITICAL**: Complete this phase before any user story work.

- [X] T002 [P] Extend `tests/unit/support.py`: make `FakeGitLab` handle distinct-tip reverse-range requests (`per_page=1`, ref `after..before`) separately from forward ranges and probes, record `reverse_range_calls`, default to fast-forward `[]`, allow configurable rewrite/failure/continuation responses, preserve total `calls` recording for rate/terminal-stop assertions, and add optional `committer_email` support (including absent/null/malformed cases) to `make_commit`.
- [X] T003 [P] Extend `tests/e2e/conftest.py`: add an optional `advisories` argument to `make_result`/related report fixtures so CLI/HTML tests can supply advisory records while existing calls default to an empty list.

**Checkpoint**: Shared fakes are ready; online GitLab access is never used.

---

## Phase 3: User Story 1 - Read informational advisories without disturbing coverage status (Priority: P1) 🎯 MVP foundation

**Goal**: Add the non-fatal structured advisory collection, deterministic deduplication/ordering/count rules, and dedicated terminal/HTML Advisories rendering without changing gaps, commits, coverage status, exit codes or verified-zero wording.

**Independent Test**: Use stubbed complete, verified-zero, zero-advisory and multi-advisory results plus the collector ledger helper; compare terminal and HTML advisory entries, order, counts, section presence/omission, coverage status and exit behavior.

### Tests for User Story 1

> **NOTE: Write these tests first and confirm they fail before implementation.**

- [X] T004 [P] [US1] Add failing tests in `tests/unit/test_advisories_and_rewrites.py` for advisory aggregation: deduplicate by `(advisory_type, path_with_namespace, branch)` with positive integer `occurrence_count`, increment history-rewrite count per qualifying push, count unique third-party identifiers per project/branch (repeat same identifier once, separate branch separate), sort ascending by `(path_with_namespace, branch, advisory_type)`, empty collection in results, and no raw messages/emails/payloads/secrets in records.
- [X] T005 [P] [US1] Add failing CLI tests in `tests/unit/test_kuper_unit.py` for the shared canonical advisory line `ADVISORY [<advisory_type>] <path_with_namespace> @ <branch>: <occurrence_count>`, terminal `Advisories` section emitted only when non-empty, report metadata carrying the same lines, complete/exit-0 and verified-zero wording preservation.
- [X] T006 [P] [US1] Add failing HTML safety tests in `tests/unit/test_report_html_safety.py` for the renderer-built informational `.advisory-section` (`Advisories` heading and list items), HTML escaping, 005 credential redaction in advisory lines, omission when empty, default-empty raw slot `report_advisories`, and rejection of metadata-injected overrides.
- [X] T007 [P] [US1] Add failing offline CLI/HTML parity tests in `tests/e2e/test_offline_reporting_e2e.py` for identical advisory types, paths, branches, counts and ordering in terminal and HTML; complete status/exit 0 with advisories; verified-zero plus advisories remaining complete exit 0 with the fixed zero-match sentence; zero advisories omitting the section from both outputs.

### Implementation for User Story 1

- [X] T008 [US1] Implement the advisory accumulator/ledger and sorted `advisories` result key in `src/kuper/gitlab_activity.py` with the data-model constraints (type enum `history_rewrite`/`rewritten_third_party_commits`, path/branch, positive integer `occurrence_count`, dedup/sort rules, no sensitive fields), keeping `gaps`/`status` unchanged and defaulting `advisories` to `[]`.
- [X] T009 [P] [US1] Implement shared advisory line formatting and terminal rendering in `src/kuper/cli.py`: print the dedicated `Advisories` section after status/gap lines only when non-empty, preserve result order, and pass newline-separated lines in report metadata without changing verified-zero or exit behavior.
- [X] T010 [US1] Add the `{{ report_advisories }}` slot and visually distinct informational `.advisory-section` CSS in `src/kuper/templates/template.html`, and build the escaped/redacted renderer-only raw HTML section in `src/kuper/gitlab_activity.py` with empty default and omission when no lines exist.
- [X] T011 [US1] Update legacy report metadata/raw-slot regression expectations in `tests/unit/test_kuper_unit.py` and `tests/unit/test_report_html_safety.py` for the added report slot/default without weakening existing scope-absence, notice, escaping or refusal assertions.
- [X] T012 [US1] Run the focused US1 tests in `tests/unit/test_advisories_and_rewrites.py`, `tests/unit/test_kuper_unit.py`, `tests/unit/test_report_html_safety.py` and `tests/e2e/test_offline_reporting_e2e.py`; record results and confirm advisories never change complete status or exit 0.

**Checkpoint**: The advisory layer renders consistently and non-fatally; detection stories can plug into the ledger and shared formatter.

---

## Phase 4: User Story 2 - Detect non-fast-forward history rewrites and fail closed when unverifiable (Priority: P1)

**Goal**: Add the bounded single-page reverse-range check and per-run cache, recording `history_rewrite` advisories for confirmed force-pushes and mapping unverifiable checks to the existing range-verification gap and incomplete exit 1, preserving all skip/trigger conditions and the request policy.

**Independent Test**: Simulate qualifying and skipped pushes with the range probe, forward range, reverse range (non-empty, empty, continuation, failure), cache reuse and throttling; compare advisories, gaps, status, exit behavior and request traces.

### Tests for User Story 2

- [X] T013 [P] [US2] Add failing transport tests in `tests/unit/test_gitlab_transport.py` for the bounded single-page JSON-list read: one GET through the shared rate/retry/terminal/origin/no-redirect/header-only-token path, list-shape and decode failures, non-empty first page confirming without following pages, empty page with continuation failing closed, empty page without continuation accepted, and malformed continuation rejected.
- [X] T014 [P] [US2] Add failing collector tests in `tests/unit/test_advisories_and_rewrites.py` for reverse-range behavior: fast-forward no advisory; non-fast-forward `history_rewrite` advisory with complete status; `per_page=1` request and cache reuse keyed by `(project_id, after, before)` for success/failure with no extra requests; reverse failure mapping to `push evidence / unverified push range` gap and incomplete status; skip cases for excluded project, failed metadata, failed/unsupported probe, failed forward range (only its existing gap), equal-tip/deletion/creation/invalid-or-zero tips, and terminal throttling stop; cached failure repeats the gap without a request; each qualifying confirmed push increments the branch count.
- [X] T015 [P] [US2] Add failing offline live-harness authorization tests in `tests/e2e/test_live_harness_offline.py` for the constrained force-push helper: accept only a run-owned non-protected branch with expected prior/result tips and explicit lease, record `update_ref` intent and reconcile via fresh GET; reject missing/moved branches, default/protected/preexisting/other-namespace refs, broad or unleased force options, and unrelated writes before transmission.
- [X] T016 [P] [US2] Add failing offline CLI/HTML tests in `tests/e2e/test_offline_reporting_e2e.py` for force-push history-rewrite outcomes: fast-forward produces no advisory; confirmed rewrite remains complete exit 0 with identical `history_rewrite` advisory in terminal and HTML; reverse failure produces the existing gap, incomplete status and exit 1 with no verified-zero wording; skipped conditions start zero reverse-range requests.

### Implementation for User Story 2

- [X] T017 [US2] Implement the bounded single-page list read in `src/kuper/gitlab_transport.py` reusing `_request`/decode/origin/gate/retry/terminal rules, following no links, validating list shape, and handling empty-page continuation as fail-closed without extra requests.
- [X] T018 [US2] Add the reverse-range helper, run-local cache keyed by `(project_id, after, before)`, trigger gating and outcome handling in `src/kuper/gitlab_activity.py`; place the check only after successful forward-range processing, skip all specified non-triggers/post-terminal-stop paths, map failures to the existing `push evidence / unverified push range` gap scoped to the affected push, and increment `_AdvisoryLedger` history-rewrite counts per qualifying push event without altering rows, dates, status logic or terminal-stop handling.
- [X] T019 [P] [US2] Implement the constrained force-push helper and authorization in `tests/e2e/kuper_live_harness.py` (run-owned ref only, default/protected/preexisting/head checks, expected lease/tips, `update_ref` ledger intent, fresh-GET reconciliation, no credential exposure).
- [X] T020 [US2] Update affected request-trace, range-call and rate-window expectations in `tests/unit/test_push_evidence.py` for the legitimate additional single-page reverse-range read; preserve all 3-starts-per-second, retry, terminal-stop and skip assertions while adding assertions that reverse calls use `per_page=1` and the reverse `ref_name`.
- [X] T021 [P] [US2] Update affected rate-window/request-trace expectations in `tests/e2e/test_offline_reporting_e2e.py` for the reverse-range read and ensure full-pipeline tests still prove no cross-origin, redirect, new-endpoint or diff-without-report behavior.
- [X] T022 [US2] Add the 8th opt-in live case `test_live_e2e_force_push_history_rewrite` in `tests/e2e/test_kuper_e2e.py` marked `@pytest.mark.live_e2e` using the constrained helper on a run-owned branch; verify collect-only selection offline and never execute live without explicit operator authorization, recording the unverified live gate.
- [X] T023 [US2] Run focused US2 tests in `tests/unit/test_gitlab_transport.py`, `tests/unit/test_advisories_and_rewrites.py`, `tests/unit/test_push_evidence.py`, `tests/e2e/test_offline_reporting_e2e.py` and `tests/e2e/test_live_harness_offline.py`; record results and confirm skips issue zero reverse requests and failures are incomplete exit 1.

**Checkpoint**: Confirmed force-pushes surface as complete advisories; unverifiable reverse evidence fails closed with the existing gap; cached and skipped paths obey the request policy.

---

## Phase 5: User Story 3 - Detect third-party commits rewritten by the developer (Priority: P1)

**Goal**: Detect non-matching-author commits whose validated committer matches an accepted identity in verified ranges and verified 1–30 creation walks, keeping them excluded and recording deduplicated unique-SHA advisories without adding gaps or committer qualification.

**Independent Test**: Simulate verified ranges and verified/failed creation walks with author-matched, third-party committer-matched, malformed/missing-committer and repeated-SHA commits; compare included rows, advisories, gaps, exit status and requested reads.

### Tests for User Story 3

- [X] T024 [US3] Add failing collector tests in `tests/unit/test_advisories_and_rewrites.py` for rewritten third-party commits: verified range and verified 1–30 creation walk entries with non-matching `author_email` and accepted-identity `committer_email` stay excluded and add `rewritten_third_party_commits` advisory count for unique canonical commit identifiers per `(path_with_namespace, branch)`; repeated identifier counted once, separate branch separate; author-matched commit never gets this advisory; matching committer never qualifies inclusion; missing/null/non-string/blank/no-`@` committer adds no gap and no advisory; malformed `author_email` preserves existing strict gap behavior; failed creation walk emits only `unverified branch creation` with zero commits/advisories; detection makes zero additional API reads.

### Implementation for User Story 3

- [X] T025 [US3] Extend the shared verified-entry path (`record_valid_entries`) in `src/kuper/gitlab_activity.py` to inspect already-fetched `committer_email` only for validated entries whose `author_email` is not accepted: require a string containing `@` whose stripped lowercase value matches an accepted identity, keep the commit excluded, track unique canonical SHAs per project/branch in `_AdvisoryLedger`, skip malformed committer without gaps, preserve author-only qualification and ensure failed creation walks never call this path.
- [X] T026 [US3] Add the 9th opt-in live case `test_live_e2e_rewritten_third_party_commit` in `tests/e2e/test_kuper_e2e.py` marked `@pytest.mark.live_e2e`: advance a run-owned branch with a commit authored by a non-primary email and committed by the primary accepted identity via existing commit identity overrides; assert exclusion plus advisory parity and complete/verified-zero outcome; verify collect-only offline and never execute live without explicit operator authorization.
- [X] T027 [US3] Run focused US3 tests in `tests/unit/test_advisories_and_rewrites.py`, `tests/unit/test_commit_attribution.py` and `tests/e2e/test_offline_reporting_e2e.py`; record results and confirm existing author_email validation, classification gaps and rows are unchanged.

**Checkpoint**: Third-party rewrites are disclosed as advisories while author-only qualification and failed-creation isolation remain intact.

---

## Phase 6: User Story 4 - Keep earlier verified work, scope privacy and operational boundaries intact (Priority: P2)

**Goal**: Prove and preserve retention of earlier pushed commits/dates after force-push, exclusion silence, the 008 advisory-only scope-visibility amendment, 005 redaction/literal rendering in advisory fields, and no-report diff silence.

**Independent Test**: Simulate an earlier qualifying push followed by a force-push rewrite; a repository with an advisory and zero included rows; an excluded project; and advisory text containing markup/Polish/dummy credentials; inspect retained rows/dates, HTML/terminal scope statements, redaction and request traces.

### Tests for User Story 4

- [X] T028 [P] [US4] Add acceptance regressions in `tests/unit/test_advisories_and_rewrites.py` for retention and exclusion: earlier verified commit rows retain their earliest qualifying push date after a later confirmed force-push rewrites the branch; an excluded project generates zero reverse-range, range and commit requests, zero advisories and zero gaps.
- [X] T029 [P] [US4] Add offline e2e tests in `tests/e2e/test_offline_reporting_e2e.py` for the 008 amendment and safety: an advisory repository with zero included commit rows shows path, branch, type and count in HTML while never displaying `excludes`, the full discovered project/branch list or `author_emails` aliases; advisory markup/Polish text renders literally and dummy credentials are redacted in terminal and HTML; runs without `--report` still issue zero optional diff requests.

### Implementation for User Story 4

- [X] T030 [US4] Ensure collector/report behavior in `src/kuper/gitlab_activity.py` and `src/kuper/cli.py` preserves exclusion short-circuiting before any reverse/range/commit read, never removes or re-dates earlier occurrence rows on rewrite, limits advisory display fields to affected path/branch/type/count, and fixes any gap exposed by the US4 tests without weakening 008 scope rules.
- [X] T031 [US4] Run focused US4 tests in `tests/unit/test_advisories_and_rewrites.py` and `tests/e2e/test_offline_reporting_e2e.py`; record results and confirm retained rows/dates, exclusion request silence, advisory-only scope visibility and redaction evidence.

**Checkpoint**: Repeated force-push reporting retains prior proof of work and advisory output never broadens scope or leaks secrets.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, live-contract amendment alignment, full regression/static gates and explicit live-gate accounting.

- [X] T032 [P] Update `README.md` "What a report covers": document reverse-range force-push detection/trigger/skip/failure, non-fatal advisories/aggregation/section/008 scope amendment, retention and 011 content-dedup boundary, and nine sandbox live cases.
- [X] T033 [P] Amend `specs/006-automated-live-e2e/spec.md`, `specs/006-automated-live-e2e/contracts/live-e2e.md` and `specs/006-automated-live-e2e/quickstart.md` for the nine-sandbox/ten-live-case ceiling and the scoped run-owned force-push allowance, referencing the 010 contract and preserving all 006 safety/opt-in guarantees.
- [X] T034 [P] Update `tests/e2e/test_live_harness_offline.py` selection-matrix expectations to nine sandbox nodes, one read-only node, two offline nodes and twelve collected nodes overall, with no overlap; verify the collect-only selector commands documented in `specs/010-report-advisories-and-rewrite-detection/quickstart.md`.
- [X] T035 Run the focused feature suites and full default offline suite exactly as documented in `specs/010-report-advisories-and-rewrite-detection/quickstart.md` with live opt-in variables unset and scratch basetemp; record pass/fail counts and failures without claiming baseline counts as feature verification.
- [X] T036 Run configured Black, isort, pylint and mypy checks on changed files using settings in pyproject.toml and scratch reports; record commands, results and any unavailable checks before review.
- [X] T037 Confirm no live/credentialed test was executed during delivery and record the 8th/9th live cases and harness force-push gate as separately authorized/unverified in `specs/010-report-advisories-and-rewrite-detection/quickstart.md`; do not substitute offline results for the live gate.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 Setup**: T001 starts immediately.
- **Phase 2 Foundational**: T002, T003 depend on T001 and block all user stories.
- **User Story 1 (Phase 3)**: Depends on Phase 2 (T002–T003); T004–T007 tests precede T008–T010 implementation; T011–T012 follow implementation.
- **User Story 2 (Phase 4)**: Depends on US1 ledger/formatter (T008–T012) and Phase 2; T013–T016 tests precede T017–T019 implementation; T020–T023 follow.
- **User Story 3 (Phase 5)**: Depends on US1 ledger/formatter and US2 verified-entry context (T008–T012, T018); T024 test precedes T025 implementation; T026–T027 follow.
- **User Story 4 (Phase 6)**: Depends on US1–US3 (T008–T012, T018, T025); T028–T029 tests precede T030 adjustment; T031 verifies.
- **Polish (Phase 7)**: Depends on all stories and both live-case additions (T032–T034 documentation/selection updates, T035–T037 gates).

### Within Each User Story

- Tests are written first and must fail before implementation (except acceptance guard tests that encode preserved contract behavior; fix any failure before story close).
- Shared ledger/formatter (US1) precedes detection wiring (US2/US3) and preservation checks (US4).
- Transport helper (T017) precedes collector wiring (T018).
- Force-push helper (T019) precedes the 8th live case (T022); collector detection (T025) precedes the 9th live case (T026).
- Story verification tasks run only after their implementation tasks.

### Parallel Opportunities

- T002 and T003 touch different test-support files.
- T004, T005, T006 and T007 touch different test files and can be written together.
- T008 and T009 touch different production files.
- T013, T014, T015 and T016 touch different test files and can be written together.
- T019 is independent of production transport/collector code and can proceed alongside T017–T018 once T015 tests are in place.
- T020 and T021 touch different test files.
- T028 and T029 touch different test files.
- T032, T033 and T034 touch different documentation/test-matrix files after both live cases exist.

### Named Dependency Edges

- T005/T006/T007 tests are made to pass by T009/T010 (and T008 for collector default shape).
- T013 tests are made to pass by T017; T014 tests by T018.
- T015 tests are made to pass by T019; T024 tests by T025.
- T028/T029 acceptance tests are checked/fixed by T030.
- T022 and T026 live tasks are authored and collect-only checked but remain unexecuted until T037 records explicit authorization.

---

## Parallel Example: User Story 1

```bash
# Write all independent failing test slices together:
Task: "Add advisory aggregation tests in tests/unit/test_advisories_and_rewrites.py"
Task: "Add CLI advisory output tests in tests/unit/test_kuper_unit.py"
Task: "Add HTML advisory section safety tests in tests/unit/test_report_html_safety.py"
Task: "Add offline parity tests in tests/e2e/test_offline_reporting_e2e.py"
```

## Parallel Example: User Story 2

```bash
# Write transport, collector, harness-authorization and CLI/HTML test slices together:
Task: "Add single-page list read transport tests in tests/unit/test_gitlab_transport.py"
Task: "Add reverse-range collector tests in tests/unit/test_advisories_and_rewrites.py"
Task: "Add force-push authorization tests in tests/e2e/test_live_harness_offline.py"
Task: "Add reverse-range e2e tests in tests/e2e/test_offline_reporting_e2e.py"
```

---

## Implementation Strategy

### MVP First (US1 + US2 + US3 Detection Core)

1. Complete Phase 1 and Phase 2.
2. Complete US1 (advisory ledger, terminal/HTML rendering, non-fatal parity).
3. Complete US2 (reverse-range read, cache, trigger/fallback, gap mapping).
4. Complete US3 (third-party committer detection in verified ranges and creation walks).
5. Stop and validate offline: advisory summaries, gaps, coverage status and exit codes across terminal and HTML, including verified-zero with advisories.
6. US4 adds retention/exclusion/scope/redaction acceptance evidence; Polish completes docs, live-contract amendment, selection matrix and static/offline gates. Live scenarios stay unexecuted until separately authorized.

### Incremental Delivery

1. US1 alone delivers structured advisory output and report rendering with non-fatal behavior.
2. US2 adds force-push history-rewrite detection and fail-closed range gaps.
3. US3 adds rewritten third-party commit advisories without changing author-only qualification.
4. US4 locks in retention, exclusion, 008 advisory-scope visibility and redaction boundaries.
5. Polish aligns README/006 contracts/selection matrix and records verification.

---

## Notes

- No new runtime dependencies, CLI flags, config keys, endpoints, gap types or output modes are introduced.
- All simulated tests use dummy credentials, fake clocks and scratch outputs; live tests require `KUPER_RUN_LIVE_E2E=1` plus explicit operator authorization and are never run during delivery.
- Preserve 005 redaction and 008 notice/scope refusal behavior; advisory fields must not expose emails, messages, payloads or tokens.
- Stop at each story checkpoint to validate independent behavior before moving to the next story.

---

## Phase 8: Convergence

- [X] T038 Correct the nine-sandbox-case composition wording in `specs/006-automated-live-e2e/spec.md`, `specs/006-automated-live-e2e/contracts/live-e2e.md` and `specs/006-automated-live-e2e/quickstart.md` so the seven pre-010 sandbox cases (six 006 baseline plus the 009 branch-creation case) and the two 010-amended cases are stated as nine sandbox / ten live cases / twelve collected nodes instead of "six baseline plus two" per T033 (partial)
