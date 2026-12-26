---
description: "Task list for Content-Based Commit Deduplication"
---

# Tasks: Content-Based Commit Deduplication

**Input**: Design documents from `/specs/011-content-deduplication/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/content-deduplication.md](contracts/content-deduplication.md), [quickstart.md](quickstart.md)

**Tests**: Required by the feature specification (comprehensive offline pytest matrix plus opt-in live scenarios) and the constitution. Test-first slices are ordered test before implementation. Live cases 10 and 11 must never execute without explicit operator authorization; offline collect-only/selection checks are part of delivery.

**Organization**: Tasks are grouped by user story to enable independent implementation and testing. Shared fake-transport support is foundational; content deduplication collection is implemented in US1 and extended by US2–US5.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Which user story this task belongs to (US1, US2, US3, US4, US5)
- Every task includes an exact file path.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Confirm the existing single-package CLI structure, Python/dependency constraints and ignore/artifact hygiene; no new runtime dependencies, flags or project scaffolding are required.

- [X] T001 Confirm Python >=3.9 and dependency constraints remain unchanged in `pyproject.toml` and `requirements.txt`, and inspect existing ignore rules in `.gitignore` so generated reports, coverage/typing output, local config and scratch artifacts remain excluded.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Extend shared test doubles needed by every story. No production code is changed in this phase.

**⚠️ CRITICAL**: Complete this phase before any user story work.

- [X] T002 Extend `tests/unit/support.py`: change `FakeGitLab`'s default `/repository/commits/{sha}/diff` response to an empty list `[]` so legacy multi-commit fixtures neither collapse accidentally nor gain advisories; keep explicit `add_diff` fixtures for comparable content and add diff-read recording (`diff_calls`/paths), configurable paginated diff responses, failure/decode/wrong-shape responses, and entry-mutation fixtures, preserving the existing rate/terminal/total `calls` recording.

**Checkpoint**: Shared fakes are ready; no live GitLab access is needed.

---

## Phase 3: User Story 1 - Collapse identical content changes across full identifiers (Priority: P1) 🎯 MVP

**Goal**: Add canonical patch normalization/fingerprinting, fetch deduplication diffs only when two or more unique qualified full identifiers remain, collapse comparable duplicate groups into one row with earliest qualifying UTC date and 001 representative precedence, and emit `duplicate_content_merged` advisories without changing coverage status.

**Independent Test**: Use simulated distinct full identifiers with identical normalized content across branches, repositories and forks (including shifted hunk headers, CRLF/LF and metadata differences), plus indentation-distinct changes; compare rows, dates, representatives, advisory counts, coverage/exit and request traces.

### Tests for User Story 1

> **NOTE: Write these tests first and confirm they fail before implementation.**

- [X] T003 [P] [US1] Add failing tests in `tests/unit/test_content_deduplication.py` for canonical normalization and collector collapse: ignore commit/parent SHAs, identities, timestamps and messages; sort entries by `(old_path, new_path, new_file, deleted_file, renamed_file)`; convert CRLF to LF; strip unified hunk coordinate headers (`@@ ... @@`); preserve exact remaining text and leading indentation; digest deterministically with SHA-256; collapse identical comparable content across branches, projects and forks; indentation-distinct and path/mode/flag-distinct changes stay separate; merged row date is earliest qualifying push UTC timestamp across all merged occurrences; representative selection uses `target_branch` > regular > `source_branch` then `repo_name`, `branch`, `project_id`, `url`, lowercase full `sha`; `duplicate_content_merged` `occurrence_count` equals suppressed unique full identifiers on the kept representative row's `(path_with_namespace, branch)`; coverage stays complete.
- [X] T004 [P] [US1] Add failing offline CLI/HTML acceptance tests in `tests/e2e/test_offline_reporting_e2e.py` for duplicate content collapse: terminal and HTML agree on one kept row and `duplicate_content_merged` advisory path/branch/count, report stays complete with exit 0, and a run without collapsible duplicates remains unchanged in row count and coverage.

### Implementation for User Story 1

- [X] T005 [US1] Implement `src/kuper/content_dedup.py` with standard-library entry validation, metadata/path/flag inclusion, deterministic entry sorting and canonical compact-JSON SHA-256 fingerprinting, converting CRLF to LF, stripping `@@ ... @@` hunk coordinate header lines, preserving every other character/line/leading indentation, ignoring commit metadata and never invoking Git or external dependencies; expose comparable-payload fingerprinting and a conservative path for payloads not yet classified as comparable.
- [X] T006 [US1] Implement the content deduplication phase in `src/kuper/gitlab_activity.py` after qualification and exact full-identifier deduplication: preserve per-SHA earliest timestamp and source priority internally; when two or more unique qualified full identifiers remain, fetch each representative `(project_id, sha)` diff through `get_paginated` with `per_page=100`; build comparable groups, keep single-member/non-comparable payloads as rows, choose each group representative by 001 priority and deterministic tie-breakers, compute earliest UTC display date across member occurrences, extend `_AdvisoryLedger` with `duplicate_content_merged` counts summed by representative `(path_with_namespace, branch)`, and keep `gaps`/`status` unchanged for successful comparable dedup; strip internal helper fields before returning rows.
- [X] T007 [P] [US1] Update legacy no-diff and request-count expectations in `tests/unit/test_push_evidence.py` and `tests/unit/test_report_details.py` for the explicit amendment where multi-commit runs now issue deduplication diff reads, preserving single-unique-identifier and excluded/failed-path no-diff assertions and keeping all rate-window, terminal-stop and coverage checks intact.
- [X] T008 [P] [US1] Update legacy offline e2e request-trace expectations in `tests/e2e/test_offline_reporting_e2e.py` and `tests/e2e/test_offline_cli_config_e2e.py` for legitimate deduplication diff reads and cached/paginated diff behavior, without suppressing required reads or weakening existing endpoint, redirect, token or parity assertions.
- [X] T009 [US1] Add the 10th opt-in cherry-pick case and 11th opt-in rebase-with-shifted-context case in `tests/e2e/test_kuper_e2e.py` marked `@pytest.mark.live_e2e`, using normal pushes to run-owned temporary branches only (no force push, no shared/default/protected/preexisting refs): verify one collapsed row, `duplicate_content_merged` advisory, earliest qualifying date, complete exit 0, terminal/HTML parity and guarded trace at most one `commit_diff` read per `(project_id, sha)` when `--report` is used; verify collect-only offline and never execute live without explicit operator authorization.
- [X] T010 [US1] Run focused US1 suites in `tests/unit/test_content_deduplication.py`, `tests/unit/test_push_evidence.py`, `tests/unit/test_report_details.py`, `tests/e2e/test_offline_reporting_e2e.py` and `tests/e2e/test_offline_cli_config_e2e.py`; record results and confirm duplicate collapse, representative/date/advisory rules and unchanged complete status/exit behavior.

**Checkpoint**: Comparable duplicate content collapses with 001 representative/date semantics and advisory accounting; zero- and one-identifier paths remain free of deduplication diff reads.

---

## Phase 4: User Story 2 - Keep commits the report cannot compare separate and disclose them (Priority: P1)

**Goal**: Classify non-comparable and incomplete diff payloads (empty list, binary marker without hunks, `too_large`, `collapsed`, missing/empty non-metadata diff) so they never merge, remain separate rows and contribute `non_comparable_diff` advisories except empty-list commits, while pure metadata-only changes stay comparable and coverage stays complete with exit 0.

**Independent Test**: Use simulated diff payloads for empty lists, binary markers, `too_large`/`collapsed`, missing/empty non-metadata entry diffs and pure rename/mode/empty-file changes alongside comparable duplicates; compare row separation, advisories, coverage status and exit behavior.

### Tests for User Story 2

- [X] T011 [P] [US2] Add failing classification tests in `tests/unit/test_content_deduplication.py` for: empty diff list `[]` non-comparable, own row, no advisory; binary marker without textual hunks, `too_large == true`, `collapsed == true` and missing/empty `diff` on non-metadata entries non-comparable, never merged even with identical evidence, own row with `non_comparable_diff` count equal to unique SHAs on representative `(path_with_namespace, branch)`, complete/exit 0; pure metadata-only rename/mode/empty-file change with empty diff and neither flag comparable via metadata and mergeable with an identical metadata fingerprint; comparable duplicates still collapse alongside non-comparable rows.
- [X] T012 [P] [US2] Add failing offline CLI/HTML tests in `tests/e2e/test_offline_reporting_e2e.py` for non-comparable rows and advisories: empty-list commits produce no advisory; binary/flag/missing-diff commits show `non_comparable_diff` in terminal and HTML with complete status and exit 0; zero advisories omit the Advisories section.

### Implementation for User Story 2

- [X] T013 [US2] Extend `src/kuper/content_dedup.py` classification: empty list; any entry `too_large` or `collapsed`; pure metadata-only detection (empty/missing diff with at least one rename/new/deleted flag or mode change and neither flag); non-metadata missing/empty diff; binary-difference notice with no textual hunk/content lines; all other valid entries comparable; return non-comparable kind, advisory eligibility and canonical fingerprint metadata.
- [X] T014 [US2] Extend `src/kuper/gitlab_activity.py` content phase to keep every non-comparable commit as its own row by full SHA, never merge it with any commit, record unique lowercase SHAs in `non_comparable_diff` keyed by representative `(path_with_namespace, branch)` while excluding empty-list commits, and keep coverage complete/exit 0 for non-comparable evidence without creating gaps.
- [X] T015 [US2] Run focused US2 suites in `tests/unit/test_content_deduplication.py` and `tests/e2e/test_offline_reporting_e2e.py`; record results and confirm non-comparable evidence never merges, metadata-only changes remain comparable and advisories do not affect coverage.

**Checkpoint**: Non-comparable evidence is disclosed fail-safe without false merges or coverage failures.

---

## Phase 5: User Story 3 - Fail closed when deduplication evidence cannot be verified (Priority: P1)

**Goal**: Any deduplication-required diff fetch failure or invalid entry structure records a commit-scoped `content deduplication / unverified commit diff` gap, omits the unverified commit and marks coverage incomplete/exit 1 while preserving independently verified rows; terminal stops halt further reads and omit remaining unverified rows; single-commit report-only optional diff failures preserve 002 non-fatal behavior.

**Independent Test**: Use simulated diff reads failing with HTTP/transport/decode/wrong-shape/invalid-entry/invalid-pagination outcomes and terminal throttling stops, plus single-commit optional-detail failure fixtures; compare omitted rows, gaps, preserved rows, request traces, coverage status and exit codes.

### Tests for User Story 3

- [X] T016 [P] [US3] Add failing collector tests in `tests/unit/test_content_deduplication.py` for deduplication-required diff failures: HTTP/transport/decode, wrong top-level shape, non-object entry, invalid entry field type, invalid/unusable pagination and terminal throttle before/during fetch each omit the affected commit with gap stage `content deduplication`, reason `unverified commit diff`, scope `<path_with_namespace>@<branch> commit <short_sha>` and safe description; `status` incomplete; independently verified rows and their verified dedup preserved; terminal stop starts no further reads, omits every still-unverified commit with its gap and retains the single existing `request limit / terminal throttling stop` gap; failed/omitted commits never contribute to either new advisory type; single-commit `--report` optional-detail failure keeps row present as `detail unavailable` with complete coverage unchanged.
- [X] T017 [P] [US3] Add failing offline e2e tests in `tests/e2e/test_offline_reporting_e2e.py` for fail-closed deduplication outcomes: exit 1 and incomplete terminal/HTML parity with the new gap line, no verified-zero wording, verified rows preserved/omitted unverified commit absent, and single-commit report-only diff failure staying complete with `detail unavailable` and exit 0.

### Implementation for User Story 3

- [X] T018 [US3] Extend `src/kuper/content_dedup.py` entry validation so wrong entry/field types (non-object, non-string `old_path`/`new_path`, invalid mode/flag/diff types) surface an explicit invalid-entry classification failure separate from non-comparable payloads, while allowing `null`/absent modes and absent/null/empty diff text per the data model.
- [X] T019 [US3] Implement fail-closed handling in `src/kuper/gitlab_activity.py`: catch deduplication diff transport/pagination/shape failures and invalid entry failures, add the scoped `content deduplication / unverified commit diff` gap with safe description, omit the unverified row, continue other rows when no terminal stop, stop and omit remaining rows without requests when terminal latch is set, preserve independently verified rows/dedup and single-commit 002 optional-detail behavior, and never record failed/omitted commits in new advisories.
- [X] T020 [US3] Update legacy multi-commit optional-detail/terminal-stop tests in `tests/unit/test_report_details.py` and `tests/unit/test_push_evidence.py` to distinguish single-commit 002 non-fatal detail behavior from multi-commit deduplication fail-closed behavior; preserve tests proving optional-only failures remain non-fatal for single-commit report runs and never suppress fail-closed evidence for multi-commit runs.
- [X] T021 [US3] Run focused US3 suites in `tests/unit/test_content_deduplication.py`, `tests/unit/test_report_details.py`, `tests/unit/test_push_evidence.py` and `tests/e2e/test_offline_reporting_e2e.py`; record results and confirm fail-closed gap/omission, preserved verified rows and terminal-stop request silence.

**Checkpoint**: Unverified deduplication evidence cannot enter the report; independently verified work remains with explicit incomplete coverage and exit 1.

---

## Phase 6: User Story 4 - Bound diff reads and reuse them for HTML detail (Priority: P2)

**Goal**: Skip deduplication diff reads at zero/one unique qualified full identifier; fetch at most one complete paginated diff per unique representative `(project_id, sha)` when two or more exist; cache successful payloads run-locally; reuse cached payloads for `--report` HTML details without a second request; obey exclusions and the shared 3-requests-per-second/terminal policy.

**Independent Test**: Use simulated request traces for zero/one/many unique identifiers, exact full-SHA duplicates across forks, paginated diff responses, `--report` on/off, single-commit report runs and excluded projects; count `diff` request starts, per-key requests, rolling rate windows and cached detail rendering.

### Tests for User Story 4

- [X] T022 [P] [US4] Add failing request-budget/cache tests in `tests/unit/test_content_deduplication.py` for: zero or one unique qualified full identifier (including repeated occurrences of one SHA across forks) makes zero deduplication diff requests; two or more fetch each representative `(project_id, sha)` diff once through all validated same-origin pages with `per_page=100`; paginated continuation is followed through the governed transport; successful payloads are cached per `(project_id, sha)` for the run; `--report` reuses cached payloads with zero second request per key; excluded projects produce zero diff requests/advisories/gaps; merged row detail uses the kept representative's cached diff; all request starts respect the shared rolling three-per-second ceiling.
- [X] T023 [P] [US4] Add failing offline e2e tests in `tests/e2e/test_offline_reporting_e2e.py` for `--report` merged-row details rendered from cached deduplication payloads with exactly one diff request per `(project_id, sha)`, single-commit runs skipping dedup fetch and retaining 002 optional-detail behavior, and excluded projects showing zero diff requests.

### Implementation for User Story 4

- [X] T024 [US4] Implement/finalize run-local diff cache and budget logic in `src/kuper/gitlab_activity.py`: skip the content phase for fewer than two unique qualified full identifiers; fetch with `transport.get_paginated` `per_page=100` once per unique representative `(project_id, sha)`; store successful complete payloads in a run-local map keyed `(project_id, lowercase sha)`; reuse the cached payload in the `fetch_diffs` HTML-detail phase without another request; keep single-commit optional-detail fetch/failure semantics and exclusion short-circuiting unchanged; clear all state at run end.
- [X] T025 [US4] Audit and update remaining legacy request-trace/rate-window expectations in `tests/unit/test_report_details.py` and `tests/e2e/test_offline_cli_config_e2e.py` for the explicit amendment and cache reuse, preserving all three-starts-per-second, same-origin/no-redirect/header-token, retry and terminal-stop assertions.
- [X] T026 [US4] Run focused US4 suites in `tests/unit/test_content_deduplication.py`, `tests/unit/test_report_details.py`, `tests/e2e/test_offline_reporting_e2e.py` and `tests/e2e/test_offline_cli_config_e2e.py`; record results and confirm zero/one skip, single paginated fetch per unique key, report cache reuse and rate/trace compliance.

**Checkpoint**: Diff budget is bounded, cached and reused; `--report` adds zero duplicate diff traffic and exclusion/rate boundaries hold.

---

## Phase 7: User Story 5 - Keep advisories, output parity and read-only boundaries intact (Priority: P2)

**Goal**: Confirm both new advisory types reuse 010's collection/schema/order/section/redaction/parity, never alter completeness/exit/verified-zero by themselves, expose no messages/emails/payloads/suppressed SHA lists/secrets, keep 008 structure unchanged, and keep all added access read-only same-origin GET on the existing diff route.

**Independent Test**: Render terminal/HTML output for both new advisory types across multiple repositories/branches alongside 010 types, including markup/Polish/dummy credentials, zero advisories and verified-zero flows; audit rows/details/advisory ordering/redaction and request traces.

### Tests for User Story 5

- [X] T027 [P] [US5] Add failing CLI/HTML safety tests in `tests/unit/test_kuper_unit.py` and `tests/unit/test_report_html_safety.py` for `duplicate_content_merged` and `non_comparable_diff`: shared `ADVISORY [<type>] <path> @ <branch>: <occurrence_count>` line, deterministic `(path_with_namespace, branch, advisory_type)` ordering with 010 types, section omission when zero, non-fatal status/exit and verified-zero preservation, 005 credential redaction before HTML escaping, literal markup/Polish rendering, absence of commit messages/emails/diff payloads/SHA lists/secrets, unchanged 008 report structure and no metadata-injected advisory overrides.
- [X] T028 [P] [US5] Add failing offline e2e boundary tests in `tests/e2e/test_offline_reporting_e2e.py` for terminal/HTML full parity across advisory types/order/counts, merged row representative details with suppressed identifiers absent, excluded-project request/advisory/gap silence, same-origin read-only GET-only request trace with no cross-origin redirects and no endpoint beyond the existing commit-diff route, and no new CLI flags/config keys/notice text.

### Implementation for User Story 5

- [X] T029 [US5] Ensure generic rendering and redaction in `src/kuper/cli.py`, `src/kuper/templates/template.html` and `src/kuper/gitlab_activity.py` handle both new advisory types and the new gap reason with existing shared advisory lines, empty-section omission, gap lines, 005 redaction and literal escaping; keep 008 HTML structure and scope-privacy rules unchanged, prevent suppressed identifiers or payloads from rendering, and fix only leaks/ordering defects exposed without adding new flags, endpoints or layout.
- [X] T030 [US5] Run focused US5 suites in `tests/unit/test_kuper_unit.py`, `tests/unit/test_report_html_safety.py` and `tests/e2e/test_offline_reporting_e2e.py`; record results and confirm advisory parity/redaction, 008 structure preservation, scope silence and read-only same-origin request boundaries.

**Checkpoint**: Advisory output is non-fatal, private, parity-complete and structurally compatible; request boundary remains read-only same-origin.

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, live-contract ceiling amendment, selection-matrix updates, full offline/static gates and explicit live-gate accounting.

- [X] T031 [P] Update `README.md` to document the deduplication diff-read amendment, qualification/exact-dedup/content-dedup order, canonical normalization/non-comparable/fail-closed behavior, advisory types/counts, cache reuse with `--report`, residual diff-limit limitation and eleven sandbox live cases.
- [X] T032 [P] Amend `specs/006-automated-live-e2e/spec.md`, `specs/006-automated-live-e2e/contracts/live-e2e.md` and `specs/006-automated-live-e2e/quickstart.md` for the eleven-sandbox / twelve-live / fourteen-collected-node ceiling and two new normal-push live cases, referencing the 011 contract and preserving all 006 opt-in, target, cleanup and credential guarantees; leave historical 010 contract text as history superseded by 011.
- [X] T033 [P] Update selection-matrix expectations in `tests/e2e/test_live_harness_offline.py` to eleven sandbox nodes, one read-only node, two offline nodes and fourteen collected nodes overall (`live_e2e` 11, `live_e2e_readonly` 1, disjoint union 14), and verify the collect-only selector commands documented in `specs/011-content-deduplication/quickstart.md`.
- [X] T034 Run the focused feature suites and full default offline suite exactly as documented in `specs/011-content-deduplication/quickstart.md` with live opt-in variables unset and scratch basetemp; record exact commands, pass/fail/deselected counts, legacy test updates and coverage mapping in `specs/011-content-deduplication/verification.md` without claiming baseline counts as feature verification.
- [X] T035 Run configured Black, isort, pylint and mypy checks on changed files in `src/kuper/content_dedup.py`, `src/kuper/gitlab_activity.py`, `src/kuper/cli.py`, `tests/unit/test_content_deduplication.py` and modified test files using settings in `pyproject.toml`, record exact commands/exit statuses and any pre-existing formatting blockers in `specs/011-content-deduplication/verification.md`, and align only newly changed hunks to formatter/linter/type gates.
- [X] T036 Run offline collect-only live-selection checks with dummy opt-in values for `tests/e2e/test_kuper_e2e.py` and verify `live_e2e` 11/14, `live_e2e_readonly` 1/14 and unfiltered 14 collected; record the two new live cases as separately authorized/unverified pending operator execution in `specs/011-content-deduplication/verification.md` and `specs/011-content-deduplication/quickstart.md`, never substituting offline results for the live gate.
- [X] T037 Perform final diff hygiene on `specs/011-content-deduplication/`, `src/kuper/content_dedup.py`, `src/kuper/gitlab_activity.py`, `src/kuper/cli.py`, changed tests and `README.md`: run `git diff --check`, credential/config/generated-report grep across tracked hunks and untracked feature files (`git status --porcelain`), confirm ignored artifacts were not staged and no unrelated working-tree edits were reverted or reformatted; record result in `specs/011-content-deduplication/verification.md`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 Setup**: T001 starts immediately.
- **Phase 2 Foundational**: T002 depends on T001 and blocks all user stories.
- **User Story 1 (Phase 3)**: Depends on Phase 2 (T002); T003–T004 tests precede T005–T006 implementation; T007–T010 follow.
- **User Story 2 (Phase 4)**: Depends on US1 core (T005–T006); T011–T012 tests precede T013–T014 implementation; T015 verifies.
- **User Story 3 (Phase 5)**: Depends on US1/US2 core (T005–T006, T013–T014); T016–T017 tests precede T018–T019 implementation; T020–T021 follow.
- **User Story 4 (Phase 6)**: Depends on US3 fail-closed foundation (T018–T019); T022–T023 tests precede T024 implementation; T025–T026 follow.
- **User Story 5 (Phase 7)**: Depends on US1–US4 implementation (T005–T006, T013–T014, T018–T019, T024); T027–T028 tests precede T029 implementation; T030 verifies.
- **Polish (Phase 8)**: Depends on all stories and both live-case additions (T031–T033 documentation/selection updates; T034–T037 gates and hygiene).

### Within Each User Story

- Tests are written first and must fail before implementation; fix fixture/assertion defects before production edits and never invent red/green evidence.
- Production order: pure `src/kuper/content_dedup.py` before collector `src/kuper/gitlab_activity.py` integration; collector core before legacy test triage and focused verification.
- Live cases T009 are authored and collect-only checked but remain unexecuted until explicit operator authorization recorded at T036.
- Story verification tasks run only after their implementation tasks.

### Parallel Opportunities

- T003 and T004 touch different test files.
- T007 and T008 touch different legacy test files after T006.
- T011 and T012 touch different test files.
- T016 and T017 touch different test files.
- T022 and T023 touch different test files.
- T027 and T028 touch different test files.
- T031, T032 and T033 touch different documentation/test-matrix files after stories are implemented.

### Named Dependency Edges

- T003 tests are made to pass by T005 and T006; T004 tests by T006.
- T007/T008 legacy updates are checked against T006's legitimate diff reads.
- T011 tests are made to pass by T013 and T014; T012 tests by T014.
- T016 tests are made to pass by T018 and T019; T017 tests by T019.
- T020 legacy updates preserve single-commit behavior under T019's fail-closed implementation.
- T022 tests are made to pass by T024; T023 tests by T024.
- T027/T028 safety boundary tests are checked/fixed by T029.
- T009 live cases are authored but remain unexecuted until T036 records explicit authorization.

---

## Parallel Example: User Story 1

```bash
# Write independent US1 failing test slices together:
Task: "Add canonical normalization and collector collapse tests in tests/unit/test_content_deduplication.py"
Task: "Add offline CLI/HTML duplicate-collapse tests in tests/e2e/test_offline_reporting_e2e.py"
```

## Parallel Example: User Story 2

```bash
# Write classification and offline parity tests together:
Task: "Add non-comparable classification tests in tests/unit/test_content_deduplication.py"
Task: "Add offline non-comparable CLI/HTML tests in tests/e2e/test_offline_reporting_e2e.py"
```

## Parallel Example: User Story 3

```bash
# Write failure and e2e fail-closed tests together:
Task: "Add deduplication diff-failure and terminal-stop tests in tests/unit/test_content_deduplication.py"
Task: "Add offline fail-closed CLI/HTML exit-1 tests in tests/e2e/test_offline_reporting_e2e.py"
```

## Parallel Example: User Story 4

```bash
# Write request-budget and report-cache e2e tests together:
Task: "Add zero/one-skip, paginated fetch, cache and report-reuse tests in tests/unit/test_content_deduplication.py"
Task: "Add offline --report cached-detail and zero-request exclusion tests in tests/e2e/test_offline_reporting_e2e.py"
```

## Parallel Example: User Story 5

```bash
# Write CLI/HTML safety and offline boundary tests together:
Task: "Add CLI/HTML advisory parity/redaction tests in tests/unit/test_kuper_unit.py and tests/unit/test_report_html_safety.py"
Task: "Add offline e2e parity, scope-silence and read-only trace tests in tests/e2e/test_offline_reporting_e2e.py"
```

---

## Implementation Strategy

### MVP First (US1 + US2 + US3 Core)

1. Complete Phase 1 and Phase 2.
2. Complete US1 (canonical normalization, dedup trigger, content collapse, representative/date, `duplicate_content_merged`, new live case authoring).
3. Complete US2 (non-comparable classification and `non_comparable_diff` safety).
4. Complete US3 (fail-closed gap/omission, terminal-stop behavior, preserved verified rows, single-commit 002 preservation).
5. Stop and validate offline: rows, dates, representatives, advisories, gaps, coverage status and exit codes across terminal and HTML plus request traces.
6. US4 adds request-budget/cache/report-reuse evidence; US5 locks advisory parity, redaction, 008 structure and read-only boundaries; Polish completes docs, 006 ceiling amendment, selection matrix and static/full/collect-only gates. Live scenarios stay unexecuted until separately authorized.

### Incremental Delivery

1. US1 alone delivers comparable content collapse and duplicate-content advisory with unchanged complete status.
2. US2 adds safe non-comparable handling without false merges or coverage failures.
3. US3 makes deduplication-required diff evidence fail closed with explicit incomplete coverage.
4. US4 bounds and reuses diff reads for HTML details and skips impossible duplicates.
5. US5 verifies non-fatal advisory parity, privacy and read-only boundaries.
6. Polish aligns README/006 contracts/selection matrix, runs full offline/static gates and records unverified live gates.

---

## Notes

- No new runtime dependencies, CLI flags, config keys, endpoint families, output modes or notice text are introduced; standard-library normalization/hashing only.
- All simulated tests use dummy credentials, fake clocks and scratch outputs; live cases require `KUPER_RUN_LIVE_E2E=1` plus explicit operator authorization and are never run during delivery.
- Preserve 005 redaction and 008 notice/scope/refusal behavior; fetched diff payloads stay in memory and never appear in diagnostics, advisories or output.
- Stop at each story checkpoint to validate independent behavior before moving to the next story.
