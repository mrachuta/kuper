# Tasks: Squash/Merge Fallback and Expanded Branch-Creation Limit

**Input**: Design documents from `/specs/009-squash-fallback-and-branch-limit/`
**Prerequisites**: plan.md (required), spec.md (required for user stories), research.md, data-model.md, contracts/squash-fallback.md, quickstart.md
**Tests**: Included — the project constitution requires deterministic offline tests and regression coverage for behavior changes. Live e2e scenarios are authored here but run only under the separately authorized opt-in gate.

**Organization**: Tasks are grouped by user story to enable independent implementation and testing of each story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (e.g., US1, US2, US3)
- Include exact file paths in descriptions

## Path Conventions

- Single project: `src/kuper/`, `tests/` at repository root; feature artifacts in `specs/009-squash-fallback-and-branch-limit/`.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Confirm the untouched baseline before any edits.

- [X] T001 Record the pre-change baseline by running the focused and full offline commands in `specs/009-squash-fallback-and-branch-limit/quickstart.md` with all live opt-ins unset and confirming `git status` shows no local modifications outside `specs/009-squash-fallback-and-branch-limit/`; record planning counts separately from later feature verification

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Simulated GitLab support for the path-based merge-request detail read shared by the fallback stories.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete

- [X] T002 Extend `FakeGitLab` in `tests/unit/support.py` with a path-based detail route: add a configurable store and helper for `GET /api/v4/projects/<url-encoded-path>/merge_requests/<iid>` that requires the complete `path_with_namespace` percent-encoded with slashes as `%2F`, resolves configured responses through the existing `_resolve` helper so error values, tuples and sequences work, records each detail read (raw project segment, decoded path, `iid`, params) in a new read list for assertions, and leaves every existing route and fixture unchanged

**Checkpoint**: Foundation ready — user story implementation can now begin

---

## Phase 3: User Story 1 - Exclude generated squash/merge commits that GitLab does not associate with the merge request (Priority: P1) 🎯 MVP

**Goal**: A generated squash or merge commit carrying the developer's author identity, with an empty commit-scoped merge-request list and GitLab's default `See merge request <path_with_namespace>!<iid>` reference in its full message, is excluded when a single same-origin merge-request lookup matches its full identifier; a valid non-matching lookup leaves the commit normal, and a message with no valid reference causes no extra read.

**Independent Test**: With simulated commit evidence whose commit-scoped merge-request list is an empty successful list, compare rows, gaps, and requested detail reads for messages with and without the default reference and for valid matching and non-matching lookups against the expected classifications.

### Tests for User Story 1 ⚠️

> **NOTE: Write these tests FIRST, ensure they FAIL before implementation**

- [X] T003 [P] [US1] Add failing reference-recognition, outcome, caching and trigger-isolation unit tests in `tests/unit/test_commit_attribution.py` using the path-based detail route: multiline full-message matching of the case-sensitive literal `See merge request <path_with_namespace>!<iid>` with a non-empty path and no whitespace or `!` and a positive decimal `iid` normalized numerically so leading zeros denote the same merge request; malformed text (empty path, whitespace or `!` in path, no `!`, non-numeric or zero `iid`, prose resembling the wording) produces no reference and no detail read; multiple distinct references in one message are each verified and deduplicated; a valid lookup whose `merge_commit_sha` or `squash_commit_sha` equals the commit's full ID case-insensitively excludes the occurrence with no gap; a valid lookup with neither field matching (including one null plus one different valid identifier) treats the commit as normal; a nested-namespace path is requested percent-encoded with no extra project lookup; two commits referencing the same merge request start one request and reuse the cached result; and trigger isolation (non-matching author even with matching `committer_email`, two or more parents, non-empty list, failed or malformed list, active terminal throttle latch) starts no detail read and keeps baseline behavior
- [X] T004 [P] [US1] Add a failing creation-span fallback regression in `tests/unit/test_push_evidence.py`: a verified creation-push span whose staged commit message carries a matching default merge-request reference and an empty commit-scoped merge-request list is excluded as generated with no gap, while a valid non-matching reference still credits the commit with the creation-push UTC timestamp and existing deduplication stays unchanged

### Implementation for User Story 1

- [X] T005 [US1] Implement the message merge-request reference parser in `src/kuper/gitlab_activity.py`: inspect the full decoded commit message including multiline bodies for the case-sensitive literal wording `See merge request ` immediately followed by a `path_with_namespace` that is non-empty with no whitespace or `!` and a positive decimal `iid`, normalize the `iid` numerically so leading zeros denote the same merge request, return all distinct references deduplicated per commit, and treat zero, non-numeric or malformed references as no reference with no gap and no read
- [X] T006 [US1] Extend `classify_commit` in `src/kuper/gitlab_activity.py` to keep the existing commit-scoped merge-request list fetch and its `(pid, sha)` cache independent of the commit message while exposing whether the decoded successful list was empty, preserving existing pagination, list-shape, strict `merge_commit_sha`/`squash_commit_sha` validation, generated-match, source/target branch and failure behavior unchanged
- [X] T007 [US1] Implement the per-run merge-request detail lookup in `src/kuper/gitlab_activity.py`: for each distinct referenced merge request issue at most one same-origin `GET /projects/<url-encoded-path>/merge_requests/<iid>` through `transport.get_json` with the complete `path_with_namespace` percent-encoded by `urllib.parse.quote(path, safe="")` (slashes as `%2F`) and no extra project lookup, cache both valid and failed outcomes under the run key `(path_with_namespace, normalized iid)` so cached outcomes start no request, require one JSON object whose `merge_commit_sha` and `squash_commit_sha` keys are both present with each value explicit null or a full 40-character case-insensitive hex identifier (a missing key is never treated as null), and compare either value case-insensitively to the commit's full ID
- [X] T008 [US1] Wire the fallback gate and outcomes into `record_valid_entries` in `src/kuper/gitlab_activity.py`: trigger only when the commit matched an accepted `author_email` (never `committer_email`), has fewer than two parents, the commit-scoped merge-request list request succeeded with a completely fetched decoded empty list `[]`, no terminal throttle latch is active, and the full message contains at least one valid reference; exclude the occurrence as generated with no gap when every referenced lookup is valid and any has either required field matching the commit's full ID, fail closed through the classification-gap path when any referenced lookup cannot be verified even if another reference matches, leave it normal when all referenced lookups are valid and none matches, and preserve existing reporting, date and full-ID deduplication rules

**Checkpoint**: User Story 1 works and is independently testable

---

## Phase 4: User Story 2 - Fail closed when fallback evidence cannot be verified (Priority: P1)

**Goal**: A failed or malformed merge-request lookup leaves the affected occurrence uncredited, records a scoped commit-classification coverage gap with fixed safe diagnostics, preserves independently verified rows, and reports incomplete coverage with exit 1 in terminal and HTML.

**Independent Test**: Use simulated lookups that fail at transport, response-shape and field-validation stages, alone and alongside an independently verified push, and compare coverage gaps, rows, exit status, and terminal versus HTML output.

### Tests for User Story 2 ⚠️

> **NOTE: Write these tests FIRST, ensure they FAIL before implementation**

- [X] T009 [US2] Add failing fail-closed, strict-field, caching and throttle unit tests in `tests/unit/test_commit_attribution.py`: HTTP error, network/decode error and non-object response map to `commit classification` / `commit classification unavailable`; an object missing `merge_commit_sha` or `squash_commit_sha`, or carrying a blank, abbreviated, non-hex, non-string or wrong-type value for either field, maps to `malformed classification response` with a diagnostic naming the affected field without echoing its raw value; the occurrence is uncredited and neither reported as normal nor silently dropped; a failed lookup cached for the run is reused for a second commit referencing the same merge request with the same gap and no second request; multiple references fail closed on the first failing lookup with no further uncached lookup, exclude only when every referenced lookup is valid and any valid lookup matches, and otherwise stay normal; and a terminal throttle during the detail lookup leaves the commit uncredited, starts no further reads, and preserves the triggering gap plus existing terminal-stop reporting
- [X] T010 [P] [US2] Add failing parity, preserved-row and redaction acceptance tests in `tests/e2e/test_offline_reporting_e2e.py`: a failed fallback lookup plus an independently verified qualifying push keeps the verified row and the same scoped commit-classification gap in terminal and requested HTML, shows incomplete coverage with exit 1 and never the verified-zero wording; with no verified rows the report stays incomplete and never claims verified zero; and a failed response containing a dummy credential and markup does not expose the payload or credential in either output while HTML renders scope text literally as text

### Implementation for User Story 2

- [X] T011 [US2] Map fallback lookup failures to the existing classification gaps in `src/kuper/gitlab_activity.py`: transport, HTTP, network, JSON decode and non-object failures report `commit classification unavailable`; a present object with missing or invalid required fields reports `malformed classification response` using fixed safe diagnostics that name the field without echoing raw values; fail closed by leaving the occurrence uncredited and routing through the existing `record_valid_entries` gap branch scoped to the affected project, push and commit; cache failed outcomes per `(path_with_namespace, normalized iid)`; and short-circuit remaining uncached lookups for that commit on the first failure while still applying cached outcomes
- [X] T012 [US2] Verify and, where needed, fix the fallback path in `src/kuper/gitlab_activity.py` so the detail read stays under the shared rolling maximum of three request starts per second including retries, honors `Retry-After` and the terminal-stop latch, starts no request or rate-gate consumption for cached outcomes, preserves independently verified rows, keeps terminal and requested HTML agreement on rows, coverage, scope and exit status, and never shows verified-zero wording on an incomplete result

**Checkpoint**: User Stories 1 and 2 both work independently

---

## Phase 5: User Story 3 - Verify branch-creation pushes up to 30 commits (Priority: P2)

**Goal**: Branch-creation pushes declaring integer commit counts 20, 21 and 30 are verified by the existing bounded walk, count 31 and malformed counts are rejected without reads, and every existing 007 creation invariant is preserved.

**Independent Test**: Use simulated branch-creation pushes with declared counts 20, 21, 30 and 31 and longer linear ancestry; compare rows, gaps and the number of commit objects inspected with expected results.

### Tests for User Story 3 ⚠️

> **NOTE: Write these tests FIRST, ensure they FAIL before implementation**

- [X] T013 [US3] Update and add failing branch-creation count tests in `tests/unit/test_push_evidence.py`: accepted integer counts 20, 21 and 30 each verify exactly the declared number of commit objects with no read beyond the final required position, report eligible original commits with the creation-push UTC timestamp and record no gap; integer count 31 records the scoped `unverified branch creation` gap for project/branch/event with zero commit reads and no credited commit; a multi-parent object at the 30th required position invalidates the whole creation while the next older object beyond the span is never requested; integer count 0 stays verified zero with no commit or classification read; and missing, null, negative, boolean, decimal `1.0` and string counts are rejected with `unverified branch creation` and no reads

### Implementation for User Story 3

- [X] T014 [US3] Raise the branch-creation count window in `src/kuper/gitlab_activity.py` to accept integer counts from 1 through 30 inclusive, replacing the 20 maximum in the count check and the fixed unverified-creation diagnostic wording; keep integer 0 as verified zero, reject 31 and all missing, null, negative, boolean, decimal and string counts before any walk, preserve every existing 007 single-parent walk, staging, no-read-past-the-span and atomic-discard invariant, and leave the shared rate-limit, retry and terminal-stop policy unchanged
- [X] T015 [US3] Update `README.md` push-evidence wording to replace the documented creation count range 1-20 with 1-30 and state that count 31 is rejected without commit reads, leaving the other 007 creation guarantees described as unchanged

**Checkpoint**: All user stories are independently functional

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, live-harness support, verification gates and contract audit across stories.

- [X] T016 [P] Update `README.md` push-evidence and coverage text to describe the message-reference merge/squash fallback (trigger gates, literal default reference, one cached same-origin merge-request detail read per distinct reference, strict field validation and fail-closed classification gaps) and explicitly name all three residual limitations: Activity-only discovery of pushes made by the developer, undetectable local `git merge --squash` without a merge request, and undetectable generated squash/merge commits whose messages were manually edited to omit the merge-request reference
- [X] T017 [P] Extend `tests/e2e/kuper_live_harness.py` and `tests/e2e/test_live_harness_offline.py` for the new detail read: classify the path-encoded `GET /projects/<percent-encoded path>/merge_requests/<iid>` route as its own endpoint kind while keeping numeric project routes unchanged, record only allowlisted fields, add an offline guard test for the encoded detail request, and update the selection-matrix regression in `tests/e2e/test_live_harness_offline.py` to expect seven `live_e2e` sandbox nodes and ten collected nodes overall (two offline, one read-only, seven sandbox)
- [X] T018 Add the seventh `live_e2e` sandbox case in `tests/e2e/test_kuper_e2e.py` for a 21-30 commit branch creation (verifying creation walk rows and startup dates against independently read evidence and confirming the count above 20 is accepted) that also references a run-owned merge request via `See merge request <path>!<iid>` and confirms at most one merge-request detail read per distinct IID and none for non-referenced commits, and extend `test_live_e2e_squash_merge_uses_commit_scoped_lookup` only for assertions its existing setup supports; observe the actual commit-scoped association, never force the trigger or change project settings, and treat live fallback exclusion as unverified rather than passed when GitLab associates the squash commit directly
- [X] T019 Run the focused collector/CLI/HTML suites and the full default offline suite commands from `specs/009-squash-fallback-and-branch-limit/quickstart.md` with live opt-ins unset, fix regressions, and record actual pass, fail and deselected counts separately from the planning baseline
- [X] T020 Run the configured Black, isort, pylint and mypy checks for the changed Python files using the verification guide referenced by `specs/009-squash-fallback-and-branch-limit/quickstart.md` and the settings in `pyproject.toml`, putting reports in scratch, and record commands, exit statuses or environmental blockers without claiming a pass
- [X] T021 Audit the final diff in `src/kuper/gitlab_activity.py` against `specs/009-squash-fallback-and-branch-limit/contracts/squash-fallback.md`: confirm read-only same-origin GET only with no cross-origin redirect following, `PRIVATE-TOKEN`-only credential, `committer_email` never used for qualification, no new CLI flag, config key, gap type, report field or output mode, no merge-request-only or repository-history discovery, no diff fetch without `--report`, and fixed safe diagnostics under existing redaction; record the outcome or any approved exception

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — can start immediately
- **Foundational (Phase 2)**: Depends on Setup completion — BLOCKS all user stories
- **User Stories (Phases 3–5)**: Each depends on Phase 2 completion; execute sequentially in priority order (US1 → US2 → US3) because US1 and US2 change the same classification path in `src/kuper/gitlab_activity.py` and all three touch `README.md` in places
- **Polish (Phase 6)**: Depends on all user story phases being complete; T016 and T017 can proceed in parallel once user stories finish, T018 follows T017, and T019–T021 follow code/test stabilization

### User Story Dependencies

- **User Story 1 (P1)**: Can start after Foundational (Phase 2) — no dependency on other stories
- **User Story 2 (P1)**: Can start after Foundational (Phase 2) — adds failure mapping to the fallback path introduced by US1, so in practice runs after US1; independently testable once the fallback exists
- **User Story 3 (P2)**: Can start after Foundational (Phase 2) — independent of US1/US2 except for non-conflicting attention to shared files

### Within Each User Story

- Tests (if included) MUST be written and FAIL before implementation
- Reference parsing/helpers before lookup and wiring
- Classification/list evidence before fallback wiring
- Core implementation before integration/parity checks
- Story complete before moving to next priority

### Parallel Opportunities

- T003 and T004 (both P1 test slices in different files) can run in parallel
- T009 and T010 (US2 unit and e2e tests in different files) can run in parallel
- T016 (README documentation) and T017 (live-harness classification and offline harness tests) can run in parallel after user stories
- Different user stories can be worked on in parallel by different developers where they touch separate files; within US1/US2 the shared `src/kuper/gitlab_activity.py` edits are sequential

---

## Parallel Example: User Story 1

```bash
# Launch the US1 test slices together (different files, no shared writes):
Task: "Add failing reference-recognition, outcome, caching and trigger-isolation unit tests in tests/unit/test_commit_attribution.py"
Task: "Add a failing creation-span fallback regression in tests/unit/test_push_evidence.py"
```

## Parallel Example: User Story 2

```bash
Task: "Add failing fail-closed, strict-field, caching and throttle unit tests in tests/unit/test_commit_attribution.py"
Task: "Add failing parity, preserved-row and redaction acceptance tests in tests/e2e/test_offline_reporting_e2e.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1: Setup
2. Complete Phase 2: Foundational (CRITICAL — blocks all stories)
3. Complete Phase 3: User Story 1
4. **STOP and VALIDATE**: Test User Story 1 independently with the offline suites
5. Note: US2 is the fail-closed half of the same read path; complete it before relying on the fallback outside offline validation

### Incremental Delivery

1. Complete Setup + Foundational → simulated detail route ready
2. Add User Story 1 → test independently → generated squash/merge exclusion works (MVP increment)
3. Add User Story 2 → test independently → lookup failures fail closed with preserved rows and parity
4. Add User Story 3 → test independently → branch-creation ceiling is 30 without weakening 007
5. Polish: documentation, live-harness support, sanctioned live case, offline/static gates and contract audit

### Parallel Team Strategy

With multiple developers:

1. Team completes Setup + Foundational together
2. Once Foundational is done:
   - Developer A: User Story 1
   - Developer B: User Story 3 (separate code constant and documentation alongside `tests/unit/test_push_evidence.py`)
   - Developer C: User Story 2 tests and e2e parity once US1 lands
3. Stories complete and integrate independently

---

## Notes

- [P] tasks = different files, no dependencies
- [Story] label maps task to specific user story for traceability
- Each user story should be independently completable and testable
- Verify tests fail before implementing
- Commit after each task or logical group
- Stop at any checkpoint to validate story independently
- Do not run live GitLab suites during implementation; the 006 live contract governs the separately authorized live gate


## Phase 7: Convergence

- [X] T022 Enforce strict fail-closed handling for a fallback-eligible commit whose `message` is missing or not a string in `src/kuper/gitlab_activity.py`: record a scoped `commit classification` coverage gap naming the invalid `message` field without echoing its value, leave the occurrence uncredited, keep independently verified rows, and make the report incomplete with exit 1; add offline unit and CLI/HTML regressions for missing, null, numeric and non-string `message` values per FR-007 and US2 (contradicts)
- [X] T023 Bound and short-circuit per-message merge-request reference verification in `src/kuper/gitlab_activity.py`: verify a bounded set of unique `See merge request <path_with_namespace>!<iid>` references in message order (for example up to five) and stop once a valid lookup matches the commit's full SHA rather than continuing past the first match or checking an unbounded number of references; reconcile the FR-005/FR-007 and contract wording if needed and add offline regressions for ordered matching, a later reference after a match, and more than five distinct references per FR-007 and US1/Edge Cases (partial)
- [X] T024 Mark `specs/007-verify-branch-creation/spec.md` as `Implemented / frozen` at its 20-commit ceiling and add a cross-reference noting it is amended by `009-squash-fallback-and-branch-limit`, which raises the branch-creation ceiling to 30, leaving the remaining 007 requirements intact per 009 spec Assumptions (007 amendment) and the convergence brief item 6 (contradicts)
- [X] T025 Add deterministic offline regressions for a `See merge request <path_with_namespace>!<iid>` reference whose project differs from the pushed project and whose path matches configured `excludes`: assert the percent-encoded same-origin detail GET is issued strictly as exclusion evidence, no report rows are created for the referenced project, and cross-origin redirects are refused, using the existing `FakeGitLab` detail route and CLI/HTML outputs per FR-014 (partial)
