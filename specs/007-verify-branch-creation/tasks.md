# Tasks: Verify Branch-Creation Pushes

**Input**: Design documents from `/specs/007-verify-branch-creation/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/branch-creation.md, quickstart.md, `.specify/memory/constitution.md`

**Tests**: Required. The constitution (II, V) and the quickstart require deterministic offline regressions for every membership, boundary, disclosure, and safety rule; the feature explicitly excludes live validation (spec Assumptions, quickstart "Separately authorized live gate"). Live validation is operator-owned and needs separate approval — it is never executed as part of implementation.

**Organization**: Tasks are grouped by user story. All implementation edits stay in `src/kuper/gitlab_activity.py`; test support and regressions in `tests/unit/support.py`, `tests/unit/test_push_evidence.py`, and `tests/e2e/test_offline_reporting_e2e.py`. No new dependency, CLI flag, config key, report field, transport rule, or `tests/e2e/kuper_live_harness.py` change is in scope.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Only where tasks touch different files and share no dependency; tasks editing the same file are intentionally sequential.
- **[Story]**: `[US1]`, `[US2]` for user-story phases only.
- Exact repository-relative file paths are included in every task.
- Quoted field rules are verbatim from `data-model.md` and `contracts/branch-creation.md`.

## Path Conventions

Single project at repository root: `src/kuper/gitlab_activity.py`, `tests/unit/`, `tests/e2e/`, `specs/007-verify-branch-creation/`, `README.md`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Record the unchanged baseline gates before any edit (quickstart, research "Planning evidence").

- [X] T001 From `/workspace/python/kuper`, run the two baseline commands from `specs/007-verify-branch-creation/quickstart.md` (focused `tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py` then full default offline suite, with `env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS` and `--basetemp "$(mktemp -d)"`) and record exit statuses and counts in scratch output only (expected at commit `2e996a8`: 110 passed focused, 747 passed / 7 deselected full); do not modify files

**Checkpoint**: baseline gates confirmed green before edits; no live test, credential, or network call used.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Test-fake support and raw creation-metadata preservation that both stories depend on. No behavior change for existing push handling.

- [X] T002 [P] Extend `tests/unit/support.py`: add `FakeGitLab.add_commit(pid, sha, value)` storage with the existing `_resolve` semantics (dict, `FakeResponse`, `(status, payload)` tuple, exception, callable), a handler route `^/api/v4/projects/(\d+)/repository/commits/([0-9a-fA-F]{40})$` returning the configured single object or `FakeResponse({"message": "404 Not found"}, status_code=404)` when unconfigured, a recorded `commit_reads` list of `{"pid", "sha", "params"}` and path visibility through `paths()`; extend `make_push_event` so a fixture can omit `commit_from` or `commit_count` from `push_data`, pass raw non-integer `commit_count` values (bool, string, `1.0`, negative, `> 20`), set `commit_from=None` explicitly, and override `action_name`; leave existing `add_range`, MR, diff routes and existing fixtures unchanged
- [X] T003 [P] Preserve raw creation metadata in the push dicts built in `KuperService.get_gitlab_commits` (`src/kuper/gitlab_activity.py`, step 1 discovery loop): store `commit_from_present` (`"commit_from" in push_data`) and the unstripped `commit_from_raw` value alongside existing `before`/`after`/`commit_count`/`commit_count_present`/`action`/`action_name`, per data model "Require the creation signal and an explicitly null or full all-zero `commit_from`; distinguish omitted or invalid values before existing normalization"; keep existing normalization, discovery, deletion and tip outcomes byte-for-byte unchanged

**Checkpoint**: single-commit fake route and raw metadata available; existing ordinary push fixtures and assertions still pass unchanged.

---

## Phase 3: User Story 1 - Report work pushed with a new branch (Priority: P1) 🎯 MVP

**Goal**: An eligible branch creation with integer count 0 verifies zero with no reads, and counts 1–20 are verified by an exact single-parent walk from the recorded tip; only fully verified spans enter authorship, classification and occurrence handling (spec A1–A5, FR-001–FR-004, FR-006, SC-001, SC-003).

**Independent Test**: Run the focused collector suite `tests/unit/test_push_evidence.py` with simulated Activity events, fake commit objects and recorded requests, and compare rows, push-based UTC dates, status, gaps and the exact recorded single-commit/classification/range read lists against independently enumerated expectations.

### Tests for User Story 1 (write first, confirm they fail)

- [X] T004 [US1] Add failing collector tests in `tests/unit/test_push_evidence.py` for A1/A5 eligibility and verified zero: eligible `action == "created"` events with (a) explicitly `null` `commit_from` and (b) all-zero 40-hex `commit_from`, valid full nonzero `commit_to`, and raw `commit_count` integer `0` produce a complete report with no rows, no gap, and zero recorded commit-object, classification or `ref_name` range reads (assert via `gitlab.paths()`, `gitlab.commit_reads`, `gitlab.range_calls`); controls keep baseline outcomes — ordinary update, equal tips, deletion, rewrite with null `commit_from` but `action != "created"`, omitted `commit_from`, malformed non-SHA `commit_from`, zero/invalid `commit_to`, excluded project, and out-of-period event
- [X] T005 [US1] Add failing collector tests in `tests/unit/test_push_evidence.py` for A2/A4 exact verified spans: separate fixtures with counts 1, 3 and 20 over a longer linear ancestry (e.g. 25 fake objects) using both previous-commit forms across fixtures assert the candidate set is exactly the declared number of full verified objects starting at the recorded tip; assert the next older object is never requested, the recorded reads are exactly `GET /api/v4/projects/{normalized pid}/repository/commits/{lowercase full sha}` in walk order with `params` equal to `{"stats": "false"}` and no paginated follow-up of this read, the report is complete even with `unsupported_range=True`/no range configured and after the branch is moved or deleted, and no `ref_name`, ref lookup, branch-history or MR search path appears; a fixture whose final required object is a root with explicit `parent_ids: []` is accepted with no extra read, while a root reached before the final required position records `push evidence / <event_label> / unverified branch creation` and credits no row from that event
- [X] T006 [US1] Add failing collector tests in `tests/unit/test_push_evidence.py` for A3/FR-004 qualification, dates and dedup of a verified span: a span containing an eligible original commit, an original commit by a different accepted/earlier author, a commit mapped to a generated merge or squash MR result (including one whose MR result appears on a later page) yields only the eligible original rows; row date equals the creation Activity timestamp in UTC (`%Y-%m-%d %H:%M`) and ignores commit/MR dates; the same full ID seen in another qualifying push appears once dated by the earliest qualifying in-period push, distinct full IDs sharing a displayed short ID stay separate, and eligibility/date decisions apply to qualifying occurrences while count bounds candidates before filtering (span of 3 with 2 ineligible still verified with 1 row and no membership gap)

### Implementation for User Story 1

- [X] T007 [US1] Implement creation eligibility and the verified-zero path in `KuperService.get_gitlab_commits` (`src/kuper/gitlab_activity.py`) after the existing deletion and `commit_to` checks: require `action == "created"`, raw `commit_from` explicitly `None` or full all-zero 40-hex (`is_zero_sha`), and a full nonzero 40-hex `commit_to` ("Full nonzero 40-hex `commit_to`, using existing pushed-tip validation; first requested object"), never treating omitted or malformed `commit_from` as eligible; treat raw count per "An actual integer 0 verifies an empty span" as no reads and no gap (`continue`); route eligible positive/other creations to the bounded walk and count-validation slices implemented in the tasks that follow; makes T004 pass
- [X] T008 [US1] Implement the bounded single-commit verification walk in `src/kuper/gitlab_activity.py` using `transport.get_json(f"/api/v4/projects/{pid}/repository/commits/{sha}", params={"stats": "false"}, context=...)` (contract: `GET /projects/{id}/repository/commits/{sha}` relative to `/api/v4`, `stats=false`, single JSON object, no pagination): start at the recorded tip, stage objects privately, validate per data model "`id`: Full nonzero 40-hex ID matching the requested ID case-insensitively" and "`author_email`: Usable string under the existing author identity rule" and "`parent_ids`: Explicit list of full nonzero IDs", follow only the single verified parent when another position is required, treat an explicit empty `parent_ids` as valid only at the final position, stop immediately once the declared number of positions verifies (never fetch the next older object), and on any failed verification discard the entire staged span and add one `push evidence / event_label / unverified branch creation` scoped gap without occurrences or classification reads; with fixed safe descriptions and no raw payload; makes T005 pass
- [X] T009 [US1] Extract the existing per-entry post-range loop in `KuperService.get_gitlab_commits` (`src/kuper/gitlab_activity.py`, the `for sha, entry, is_merge_commit in valid_entries:` block covering author filter, `classify_commit` gap handling, generated/merge exclusion, source labeling and occurrence append) into a reusable local helper taking `(pid, event_label, branch, push, valid_entries)`; call it unchanged from the ordinary range path so existing range tests stay green with no behavior change
- [X] T010 [US1] Feed a fully verified creation span from T008 into the T009 helper in `src/kuper/gitlab_activity.py`, passing the staged objects as `valid_entries` with the push timestamp, branch and event label (creation timestamp in UTC, existing earliest-push/full-ID dedup rules); derive `is_merge_commit` as `len(parent_ids) >= 2` (always false for verified spans) and keep classification gaps separate from membership; makes T006 pass

**Checkpoint**: User Story 1 works independently — verified zero, exact spans 1–20, final-root spans, push dates, dedup and no substitute reads are proven by `tests/unit/test_push_evidence.py`; US2 (unverified coverage surfaces and failure validation) follows and is required before review.

---

## Phase 4: User Story 2 - See when branch-creation coverage cannot be verified (Priority: P1)

**Goal**: Every unverifiable creation records a scoped `unverified branch creation` gap, credits nothing from that event, keeps independently verified rows, reports incomplete coverage with exit 1 in terminal and HTML, never shows verified zero, and obeys existing classification, throttle, redaction and HTML-safety rules (spec B1–B6, FR-005–FR-007, SC-002–SC-004). Depends on Phase 3 (T007, T008, T009, T010).

**Independent Test**: Run failure fixtures first with the creation alone and then with an independently verified push, asserting rows, scope, coverage, exit status, and recorded read lists; run the E2E CLI with `--report` and compare terminal/HTML status, gaps and rows.

### Tests for User Story 2 (write first, confirm they fail)

- [X] T011 [US2] Add failing collector tests in `tests/unit/test_push_evidence.py` for B1 unsupported counts on an otherwise valid creation (`created`, explicit null or all-zero `commit_from`, valid full tip): `commit_count` omitted, explicitly `null`, `-1`, `True`/`False`, `"3"`, `1.0` and `21` each record one `push evidence / <event_label> / unverified branch creation` gap with zero commit-object reads and zero classification reads; assert integer `20` is accepted and `21` rejected ("integers 1-20 require corroboration. Missing, null, bool, string, decimal, negative, and over-cap values are invalid.")
- [X] T012 [US2] Add failing collector tests in `tests/unit/test_push_evidence.py` for B2 invalid commit evidence with a positive in-cap count: single-object read unavailable (404/transport failure), body `null`/non-object, incomplete/malformed object, returned `id` not matching the requested full ID, missing/unusable `author_email` (including a nonmatching author — "Validate even for a nonmatching author; a valid nonmatching author is filtered only after the walk succeeds."), missing `parent_ids` or an entry that is invalid/non-full/all-zero, and a repeated identifier within the walk ("Compare walked IDs canonically to detect repetition."); each records the scoped gap, credits no row even when earlier staged objects were eligible, makes no classification or MR lookup for that event, and requests no substitute membership evidence
- [X] T013 [P] [US2] Add failing collector tests in `tests/unit/test_push_evidence.py` for B3 multi-parent objects: an object with two or more parents at the tip, in the middle, and at the final required position including count 1 records the scoped gap, credits neither that object nor any other from that push, and requests no alternative parent; a multi-parent object only beyond the declared boundary is never requested and does not invalidate the creation
- [X] T014 [P] [US2] Add failing CLI/HTML E2E tests in `tests/e2e/test_offline_reporting_e2e.py` for B4: a failed creation alone exits 1, shows incomplete coverage and no verified-zero wording, and identifies the affected `path@branch` scope; a failed creation alongside an independently verified push exits 1 and terminal plus `--report` HTML retain the verified row, agree on rows, status, scope and the `unverified branch creation` gap; when the verified push contains one of the failed creation's candidates the row remains dated by verified evidence only
- [X] T015 [US2] Add failing collector tests in `tests/unit/test_push_evidence.py` for B5 classification separation: a fully verified creation span whose commit-scoped classification is unavailable or malformed for one candidate yields the existing `commit classification` gap, does not report that candidate, keeps unrelated independently verified rows, and leaves coverage incomplete; when creation membership verification fails no MR lookup is made, and MRs cannot add commits to or remove commits from the verified candidate set
- [X] T016 [P] [US2] Add failing collector tests in `tests/unit/test_push_evidence.py` for B6 rate/throttle behavior: a bounded walk whose target object reads approach the rolling 3-starts-per-second gate obeys the gate timestamps (existing fake-clock assertions), and a terminal throttle during a required walk read (e.g. a second 429 or over-cap/unusable `Retry-After`) leaves that creation unverified with the scoped gap plus the existing `request limit`/terminal diagnostic, issues no further GitLab reads, and preserves existing rows
- [X] T017 [P] [US2] Add failing E2E tests in `tests/e2e/test_offline_reporting_e2e.py` for B6 diagnostics and rendering: a failed single-object response whose body contains a dummy credential and markup omits the payload and the credential from gaps, terminal output and HTML; a creation gap scope with markup-like text (project path or displayed branch containing characters such as `<b>` or `&`) renders as literal escaped text in generated HTML and never as markup, and a reviewer can identify the project and branch from the report alone

### Implementation for User Story 2

- [X] T018 [US2] Implement raw count validation for eligible creations in `src/kuper/gitlab_activity.py`: accept only `isinstance(value, int) and not isinstance(value, bool)`; `0` → verified zero (T007), `1 <= n <= 20` → walk (T008), everything else (including missing/null/bool/str/decimal/negative/>20) → scoped `unverified branch creation` gap with no commit-object or classification reads; makes T011 pass
- [X] T019 [US2] Implement full single-object validation and atomic discard in `src/kuper/gitlab_activity.py` (`get_gitlab_commits` walk): require an object body, matching canonical full ID, usable `author_email`, explicit `parent_ids` list of full nonzero 40-hex IDs, single parent except final explicit root, and no repeated canonical ID; convert `GitLabTransportError` and wrong-shape results into the fixed safe membership-failure gap without including response bodies or decoder excerpts; discard all staged candidates on any failure; makes T012 pass
- [X] T020 [US2] Enforce the multi-parent rejection in the walk in `src/kuper/gitlab_activity.py` (any required position with `len(parent_ids) >= 2` invalidates the whole event; no alternative parent is followed; parent metadata of the final object is validated but never fetched beyond); makes T013 pass
- [X] T021 [US2] Make the creation-membership gap text fixed and safe in `src/kuper/gitlab_activity.py`: stage `push evidence`, scope `event_label` (`<path>@<branch>` plus `event <id>` or `activity entry <n>` as existing), reason `unverified branch creation`, and a fixed credential-free description with no object payload, raw response, or verified-zero wording; rely on existing terminal/HTML publishing so incomplete runs exit 1 and preserve verified rows; makes T014 pass
- [X] T022 [US2] Ensure the verified-span path in `src/kuper/gitlab_activity.py` keeps classification gaps separate from creation membership (verified span enters T009 helper; classification failure records only the existing `commit classification` gap and no membership gap; failed membership never triggers classification or MR-based recovery); makes T015 pass
- [X] T023 [US2] Ensure the creation walk in `src/kuper/gitlab_activity.py` uses only the shared transport policy: `transport.get_json` for every read, no direct client access, no custom retry or rate handling, stop immediately when `transport.terminal_error` is set (leaving the creation unverified and the existing terminal diagnostic intact), and fixed safe diagnostics; makes T016 pass
- [X] T024 [US2] Close the rendering/redaction portion of B6 after T017: verify the existing credential and HTML-escaping paths cover the new creation gap scope and fixed descriptions; if T017 exposes a failure, repair only the affected scope rendering in `src/kuper/gitlab_activity.py`/existing output code using the existing `redact_secret_text` and escaping mechanisms, with no change to the template, CLI, config or report schema; makes T017 pass

**Checkpoint**: User Story 2 works with US1 — incomplete creation coverage is disclosed with a scoped gap, no partial credit, preserved independent rows, exit 1, terminal/HTML parity and safe diagnostics; no live check has run.

---

## Phase 5: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, static gates, recorded verification, and the operator-owned live gate.

- [X] T025 [P] Update the "Push evidence" bullet in `README.md` to document the revised branch-creation rule: eligibility requires the creation signal plus an explicitly null or all-zero previous commit and valid full tip; integer 0 is verified zero with no reads; integers 1–20 are corroborated by bounded single-object reads with exact traversal, no next-older read, no probe/branch/current-ref/MR fallback and atomic discard on failure; unverifiable creation yields the scoped `unverified branch creation` gap on incomplete coverage; do not claim live validation and do not alter the other README bullets
- [X] T026 [P] Run the static checks from `specs/006-automated-live-e2e/quickstart.md` over `FILES="src/kuper/gitlab_activity.py tests/unit/support.py tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py"` (Black `--check`, isort `--check-only`, pylint `--rcfile=pyproject.toml`, mypy `--config-file pyproject.toml` with scratch `--cache-dir`/`--cobertura-xml-report`), keeping checked-in settings; fix only issues reported for those files and re-run until clean
- [X] T027 Run both offline gates from `specs/007-verify-branch-creation/quickstart.md` from the repository root (focused `tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py`, then full default offline suite with the `env -u ...` prefix and fresh scratch `--basetemp`) and create `specs/007-verify-branch-creation/verification.md` recording scope/files changed, commands, exit statuses and new test counts separately from the frozen planning baseline (110 / 747 / 7 deselected), plus confirmation that `pyproject.toml`, `src/kuper/cli.py`, config behavior, report schema, `gitlab_transport.py` and `tests/e2e/kuper_live_harness.py` are unchanged and no live test ran
- [X] T028 Obtain explicit operator approval before any live validation of the creation path, as required by the quickstart "Separately authorized live gate" and constitution IV; do not create branches or merge requests and use the existing read-only guard, protected credentials, scratch output and request limits if authorized; record the result in `specs/007-verify-branch-creation/verification.md`, or record live coverage as unverified with the blocker if approval or a suitable existing event is unavailable (never as passed)

**Checkpoint**: README, static gates, offline suites and recorded verification are complete; live status is explicitly recorded as passed (only under approval) or unverified.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies; must run before edits for the baseline record.
- **Foundational (Phase 2)**: Depends on T001 only for ordering (T001 does not edit files); T002 and T003 are parallel (different files) and block all user-story work.
- **User Story 1 (Phase 3)**: Depends on Phase 2; tasks are sequential because T004/T005/T006 share `tests/unit/test_push_evidence.py` and T007/T008/T009/T010 share `src/kuper/gitlab_activity.py` (T004→T007; T005→T008; T006 needs T008, T009, T010; T009 precedes T010).
- **User Story 2 (Phase 4)**: Depends on Phase 3 completion (T007, T008, T009, T010); its failure-validation slices extend the walk established there. T011→T018; T012→T019; T013→T020; T014→T021; T015→T022; T016→T023; T017→T024.
- **Polish (Phase 5)**: T025/T026 depend on all `src`/test tasks complete; T027 depends on T025/T026 and all tests; T028 follows T027 (records approval outcome or blocker in the same file).

### User Story Dependencies

- **US1 (P1)**: starts after Phase 2; no dependency on US2.
- **US2 (P1)**: starts after US1 (explicit prerequisite: the creation verification path from T007/T008/T010); not independently implementable ahead of US1, and both P1 stories are required before review because an unverified membership path must never be reported as verified zero (constitution V).

### Within Each User Story

- Focused failing tests precede and drive the matching implementation slice; each test task's implementation makes it pass before the next slice begins.
- Validation and staging before qualification/classification; metadata (T003) before eligibility/walk.
- No substitute membership reads anywhere; the only classification reads happen after full span verification.

### Parallel Opportunities

- Phase 2: T002 (`tests/unit/support.py`) and T003 (`src/kuper/gitlab_activity.py`).
- Phase 4: T013 (`test_push_evidence.py`) with T014 (`test_offline_reporting_e2e.py`); T016 (`test_push_evidence.py`) with T017 (`test_offline_reporting_e2e.py`).
- Phase 5: T025 (`README.md`) and T026 (static checks on changed Python files) can run concurrently; both must finish before T027.

---

## Parallel Example: Phase 2, Phase 4 Tests and Polish

```bash
# Phase 2 — different files, no shared dependency:
Task: "Extend tests/unit/support.py fake single-commit route and raw push-event builder (T002)"
Task: "Preserve raw creation metadata in src/kuper/gitlab_activity.py discovery loop (T003)"

# Phase 4 — separate test files for independent failure slices:
Task: "Multi-parent collector regressions in tests/unit/test_push_evidence.py (T013)"
Task: "CLI/HTML incomplete-coverage E2E regressions in tests/e2e/test_offline_reporting_e2e.py (T014)"

# Phase 5 — documentation and static gate:
Task: "Document revised push-evidence rule in README.md (T025)"
Task: "Run Black/isort/pylint/mypy over changed files (T026)"
```

---

## Implementation Strategy

### MVP First (US1 + prerequisites + mandatory gates)

1. Complete Phase 1 (T001 baseline record) and Phase 2 (T002, T003).
2. Complete Phase 3 (T004–T010): verified zero, exact 1–20 spans, final-root boundary, push-based dates, dedup, no substitute reads.
3. Complete Phase 4 (T011–T024): invalid counts, malformed/multi-parent/repeated evidence, scoped gaps, CLI/HTML parity, classification separation, throttle and redaction safety. Both P1 stories are required before review.
4. Complete Phase 5 mandatory gates (T025 README, T026 static checks, T027 offline suites and `verification.md`).
5. **STOP and VALIDATE**: re-run the focused suite, confirm every spec acceptance scenario A1–A5 and B1–B6 maps to a passing named test, and confirm the live gate remains unverified unless separately approved (T028).

### Incremental Delivery

1. T001–T003 → fake support and raw metadata ready; baseline still green.
2. T004–T010 → verified branch-creation work appears with push dates (US1 deliverable).
3. T011–T024 → unverified creation coverage is disclosed safely in collector and CLI/HTML (US2 deliverable).
4. T025–T028 → documentation, static/offline gates recorded, live status recorded.

---

## Notes

- Every new failure path uses fixed safe descriptions; no raw response body, decoder excerpt or credential may enter gaps, terminal output, or HTML.
- Recorded read assertions must show: no read for count 0 or invalid counts; at most the declared count (≤ 20) of single-object reads per creation; no read beyond the last required position; zero range/`ref_name`, current-ref, branch-history, project-history or MR-membership reads for creation membership; classification reads only after full verification.
- Ordinary updates, equal tips, deletions, exclusions, out-of-period events, invalid-tip handling and classification-gap semantics keep their existing tests green unchanged.
- Do not commit scratch output, generated reports, credentials, or the planning baseline files; `specs/007-verify-branch-creation/verification.md` records only new execution evidence.
