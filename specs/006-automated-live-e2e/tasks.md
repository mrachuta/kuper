# Tasks: Automated Live E2E Verification

**Input**: Design documents from `/specs/006-automated-live-e2e/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/live-e2e.md, quickstart.md, `.specify/memory/constitution.md`

**Tests**: Required. The constitution and spec demand deterministic offline tests for every safety boundary (selection, opt-in, credential handling, GET-only guard, authorization, uncertain writes, cleanup, leak hygiene). Live-marked cases are implemented but NEVER executed during implementation; execution is operator-owned after convergence and requires explicit approval (FR-002, constitution IV).

**Organization**: Tasks are grouped by user story. All edits stay inside `pyproject.toml`, `tests/e2e/test_kuper_e2e.py`, `tests/e2e/kuper_live_harness.py`, `tests/e2e/test_live_harness_offline.py`, and E2E documentation. Do not modify `src/kuper/`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Only where tasks touch different files and share no dependency; tasks editing the same file are intentionally sequential.
- **[Story]**: `[US1]`, `[US2]`, `[US3]` for user-story phases only.
- Exact repository-relative file paths are included in every task.

## Path Conventions

Single project at repository root: `pyproject.toml`, `tests/e2e/`, `specs/006-automated-live-e2e/`, `README.md`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Marker and default-selection contract in pytest configuration (FR-001, S1.1).

- [X] T001 Update `pyproject.toml` `[tool.pytest.ini_options]` to declare exactly `e2e`, `live_e2e_readonly`, and `live_e2e` markers and set `addopts = '-m "not live_e2e_readonly and not live_e2e"'`; keep the existing `e2e` marker description offline and document that a case has at most one live marker and both live markers independently require `KUPER_RUN_LIVE_E2E=1`

**Checkpoint**: default pytest configuration deselects both live markers; existing offline tests remain collected.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Safety-critical primitives in `tests/e2e/kuper_live_harness.py` shared by every live group: opt-in gate, credential boundary, leak scan. Each slice is test-first (write the failing offline regression, then make it pass).

- [X] T002 Write failing offline regression tests in `tests/e2e/test_live_harness_offline.py` importing `tests/e2e/kuper_live_harness.py` that prove the opt-in gate accepts only the exact process-environment string `KUPER_RUN_LIVE_E2E=1`, denies absent/other values for both `live_e2e_readonly` and `live_e2e` before any `.env` read, credential load, client init, or subprocess, and check process environment only (never untrusted dotenv contents)
- [X] T003 Implement the run-authorization record and opt-in gate in `tests/e2e/kuper_live_harness.py` (fields: mode, exact opt-in, allowed origin, sandbox path and "expected positive numeric project ID" for writes, effective UTC period; "Missing or invalid authorization never advances to mutation.") — makes T002 pass
- [X] T004 Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for the credential boundary: process-environment precedence over project-root `.env`, `.env` parsed as data after gating, a present blank override treated as missing with no fallback, a private non-printable secret interface whose `str`/`repr` never shows values, and secrets never stored in evidence or pytest parameters; assert no raw token appears in assertion output or tracebacks
- [X] T005 Implement credential loading and the non-printable secret wrapper in `tests/e2e/kuper_live_harness.py` (read only named keys `API_TEST_TOKEN` and `API_E2E_TEST_SA_TOKEN` after gating, send tokens only in `PRIVATE-TOKEN`, never place tokens in arguments, URLs, or persisted logs) — makes T004 pass
- [X] T006 Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for the token leak scan over subprocess stdout, stderr, and HTML: assert zero raw occurrences of every configured live token, failure message without quoting the matching value or captured material, and safe behavior under pytest local-variable/assertion introspection
- [X] T007 Implement the leak-scan helper in `tests/e2e/kuper_live_harness.py` used by live output checks — makes T006 pass

**Checkpoint**: gate, credential boundary, and leak scan are proven offline; no live GitLab call has been made.

---

## Phase 3: User Story 1 - Keep routine verification offline (Priority: P1) 🎯 MVP

**Goal**: Plain `pytest` selects zero live tests, remains offline, and both live groups skip safely before credentials, subprocesses, or requests (S1.1–S1.3, SC-001).

**Independent Test**: Run the collect-only selection matrix and guard regressions with dummy credentials and simulated transport; no live-marked case runs and no external connection is attempted.

- [X] T008 [US1] Write offline selection-matrix tests in `tests/e2e/test_live_harness_offline.py` that launch `pytest --collect-only -q -p no:cacheprovider -o addopts= -m "<selector>" tests/e2e/test_kuper_e2e.py` with dummy `KUPER_RUN_LIVE_E2E=1` credentials env for selectors `not live_e2e and not live_e2e_readonly`, `live_e2e_readonly`, and `live_e2e`; assert zero live nodes in default selection, exactly one read-only node, exactly six sandbox nodes, no overlap between groups, and that the existing offline `e2e` subprocess case remains selected by the offline expression (fails until US2/US3 live cases exist)
- [X] T009 [US1] Write offline guard regressions in `tests/e2e/test_live_harness_offline.py` selecting each live marker in a pytest subprocess without `KUPER_RUN_LIVE_E2E=1` (with dummy credentials env present) and asserting: the case skips, `.env` is never read (sentinel read hook), no credential fixture runs, no `kuper` child starts, and selecting one live group does not implicitly select the other
- [X] T010 [US1] Replace the `live_e2e`-only autouse guard in `tests/e2e/test_kuper_e2e.py` with a gate fixture covering both `live_e2e_readonly` and `live_e2e` via `tests/e2e/kuper_live_harness.py`; ensure collection and setup perform no `.env` read, client initialization, or subprocess spawn, and that live credential fixtures refuse to load unless the gate passed — makes T008/T009 pass once live cases exist
- [X] T011 [US1] Add a controlled loopback HTTP server fixture to `tests/e2e/kuper_live_harness.py` (ephemeral port, bounded responses, closed in teardown) and update `test_cli_accepts_end_date_in_real_subprocess` in `tests/e2e/test_kuper_e2e.py` to use it instead of the arbitrary `http://127.0.0.1:9` port while preserving the existing offline assertions

**Checkpoint**: User Story 1 is complete; default verification is offline and opt-in denial avoids live setup and credential loading.

---

## Phase 4: User Story 2 - Verify a real report without changing GitLab (Priority: P1)

**Goal**: One read-only smoke case of the installed CLI that enforces GET-only traffic end-to-end and verifies exit, verified summary, fresh HTML report, and exact notice (S2.1–S2.2, SC-002, FR-003, FR-005).

**Independent Test**: After convergence, an operator with approval selects only `live_e2e_readonly` with live opt-in, a read-only credential, and a supported UTC date; expects one passing case with observed GET-only requests, verified summary, one new matching report and the exact notice. Never executed during implementation.

- [X] T012 [US2] Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for the subprocess child bootstrap and Requests send guard: fail closed before CLI entry if the guard cannot be installed; deny non-GET and off-origin requests before send and fail the case on any denial even if KUPer catches the exception; keep permitted real responses unmodified; record only allowlisted fields (method, endpoint kind, project/commit/range IDs) plus an inert violation flag, never URLs with arbitrary query parameters, headers, or bodies; allow only the designated loopback origin for the offline regression and prove a denied method cannot reach the fake server
- [X] T013 [US2] Implement the in-child bootstrap plus Requests send guard and a fake loopback server fixture in `tests/e2e/kuper_live_harness.py` (no `sitecustomize` fail-open, no TLS proxy, no production change) — makes T012 pass
- [X] T014 [US2] Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for read-only window resolution: `KUPER_E2E_READONLY_DATE` is environment-only UTC `YYYY-MM-DD` used as both start and end; defaults to the previous UTC day from one clock snapshot; rejects invalid, future, or out-of-lookback input (beyond the existing 32-day limit) before network activity; ignored in sandbox mode
- [X] T015 [US2] Implement read-only window resolution in `tests/e2e/kuper_live_harness.py` — makes T014 pass
- [X] T016 [US2] Add the single `@pytest.mark.live_e2e_readonly` case in `tests/e2e/test_kuper_e2e.py` using the harness: gate, then load only `API_TEST_TOKEN` (safe skip if missing/blank before network), resolve the UTC window, invoke the installed `kuper` entry point with `--instance https://gitlab.com`, explicit UTC dates, a private temporary `--config`, and `--report` in a fresh run directory under the child guard, assert nonempty GET-only trace, exit `0`, explicit verified terminal summary (incomplete coverage fails), and one newly announced report path; assert `API_E2E_TEST_SA_TOKEN` is not passed to the child. Implementation only; live execution is operator-owned after convergence with explicit approval (record result or blocker)
- [X] T017 [US2] Extend the read-only case in `tests/e2e/test_kuper_e2e.py` to validate the resulting HTML report: fresh valid report at the announced path, rows and coverage agree with the terminal including verified empty, no unresolved template placeholders, the [FR-005 notice](../../../specs/006-automated-live-e2e/spec.md#functional-requirements) rendered character-for-character directly below the title and visible without expanding any disclosure, and zero raw occurrences of every configured token in stdout, stderr, and HTML via the leak scan; keep only the verification-result fields (process exit, verified/incomplete status, safe selected rows, report-written flag/path, exact-notice and secret-scan booleans, narrow request evidence) in diagnostics
- [X] T018 [US2] Add offline acceptance regressions in `tests/e2e/test_live_harness_offline.py` for S2.2 using the public harness fixture and fake server: missing or blank read-only credentials cause a safe skip before network activity; a blocked non-GET fails the check before transmission and fails it even if caught; incomplete coverage is not accepted as verified zero; diagnostics contain no token or raw authenticated request/response data

**Checkpoint**: User Story 2 implementation is ready; the live read-only case remains deselected unless selected and opted in.

---

## Phase 5: User Story 3 - Verify real contribution evidence in an isolated sandbox (Priority: P1)

**Goal**: Six sandbox live cases in the dedicated project, with guarded authorization, single-submission writes, verified ownership, and read-back cleanup (S3.1–S3.8, SC-003–SC-005, FR-004, FR-006–FR-008).

**Independent Test**: After convergence, an operator with explicit approval selects only `live_e2e` with live opt-in, approved sandbox target and identity, and required credentials; independently recorded evidence verifies each of the six cases (S3.1–S3.6) and zero open test MRs/temporary branches remain. Rejected targets, uncertain outcomes, cleanup failures, and output hygiene are verified offline. Never executed during implementation.

- [X] T019 [US3] Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for sandbox authorization preflight: `KUPER_E2E_SANDBOX_PROJECT` must be the exact literal `mrachuta-public/kuper-e2e` on `https://gitlab.com` (no URL, normalization, redirect, alternate host, or other path); `KUPER_E2E_SANDBOX_PROJECT_ID` must be a positive decimal whose exact-path and numeric-ID lookups agree on ID and `path_with_namespace`; missing/blank credentials, absent/blank target, wrong host/path, lookalike path, redirect, or unverified identity fails or skips with a safe reason before any remote write; `KUPER_E2E_AUTHOR_EMAIL` is required for the alias case and must be distinct from the primary email
- [X] T020 [US3] Implement sandbox authorization and identity preflight in `tests/e2e/kuper_live_harness.py` (preflight both credentials and sandbox identity before any write, even if a case does not use all privileges; apply the same target restrictions to setup, test actions, and teardown) — makes T019 pass
- [X] T021 [US3] Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for literal Git pushes: require operator-managed SSH host aliases `kuper-e2e-primary` and `kuper-e2e-setup` tied to the designated accounts with pinned GitLab.com host keys and host-key verification, no proxy/URL rewriting or inherited Git hooks, explicit run-owned branch refspecs, no force, and no API tokens in Git or remote URLs; reject wrong or unsafe destination/identity before any write; pending/absent SSH prerequisites are reported as skipped or failed, never passing live evidence
- [X] T022 [US3] Implement the constrained SSH Git command wrapper in `tests/e2e/kuper_live_harness.py` (enforce alias/effective destination, host-key verification, ignore global hooks/proxy config, explicit refspecs, reject `--force` and token-bearing URLs) — makes T021 pass
- [X] T023 [US3] Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for the sandbox intent/ownership ledger and per-case fixture ordering: record intent before submission (unique run and case IDs; operation; numeric project ID; "exact temporary ref(s) or MR source/target pair; expected prior tip or MR state; expected resulting tip or unique write marker"); "A new ref must have been absent, and a ref updated or removed later must be owned by this case and not default or protected."; "Unique to the case; never infer ownership from a name prefix alone."; enter `finally` before the first mutating intent; "Unknown ownership never authorizes cleanup"; a new run uses a new ID and never resumes an interrupted run
- [X] T024 [US3] Implement the intent/ownership ledger and context-managed per-case fixture in `tests/e2e/kuper_live_harness.py` — makes T023 pass
- [X] T025 [US3] Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for uncertain write outcomes using a fake server that accepts a create or merge then drops the reply: prove one submission (response/exit is acknowledgment only), no replay on repeated callbacks or fresh runs, reconciliation by narrow fresh GET polling by project and exact ref/marker/IID within a bounded deadline, abort with sanitized project and run-resource references if the expected result cannot be established or reconciliation is unavailable, and no speculative retry when a late write cannot be ruled out
- [X] T026 [US3] Implement single-submission write and fresh-GET reconciliation helpers in `tests/e2e/kuper_live_harness.py` — makes T025 pass
- [X] T027 [US3] Write failing offline tests in `tests/e2e/test_live_harness_offline.py` for `finally` cleanup sequencing: reconcile pending actions, close each owned open MR, then remove each owned temporary ref (including merge targets); confirm MR terminal state and ref absence by fresh reads; already-closed/merged MRs and already-removed branches satisfy cleanup; inject a failing cleanup step to prove remaining resources are still attempted, the original failure is preserved, unresolved resources fail the run with safe follow-up identifiers, unrelated resources are untouched, and no credentials appear in pytest tracebacks, assertion output, local-variable displays, or cleanup diagnostics
- [X] T028 [US3] Implement cleanup sequencing and sanitized unresolved-resource reporting in `tests/e2e/kuper_live_harness.py` — makes T027 pass
- [X] T029 [US3] Retire the legacy sandbox flows in `tests/e2e/test_kuper_e2e.py` (remove the five old `live_e2e` cases, `env_tokens`/`api_token`/`sa_token` eager fixtures, token-bearing remote URLs, `main` merges, best-effort cleanup, and `kuper-cli.py` subprocess helpers) so the file contains only the offline `e2e` case plus the live cases built from the harness, with `live_e2e` collecting exactly six cases and no more than seven live cases total in the file (one read-only, six sandbox)
- [X] T030 [US3] Add offline acceptance regressions in `tests/e2e/test_live_harness_offline.py` for S3.7 and S3.8 using the harness fixtures: every rejected target/identity/write-to-default-protected-preexisting-ref performs zero writes; partial setup, uncertain write acknowledgment, and assertion-failure unwind paths close owned open MRs and delete owned temporary remote branches, report unresolved cleanup as failure with safe identifiers, and disclose no configured token

### Implementation for User Story 3 - live cases

> Each case below is implementation only. Execution requires operator approval after convergence; record pass/fail/blocker per case without raw credentials.

- [X] T031 [US3] Implement S3.1 ordinary push in `tests/e2e/test_kuper_e2e.py`: setup actor creates a run-owned branch via SSH with a pre-existing control commit, pushes from a known nonzero tip to a distinct nonzero tip with an authored date distinct from the UTC push date, repeats a qualifying push on a distinct temporary ref; run KUPer for the isolated window and assert Activity discovery requests the exact `before..after` range, the eligible run commit appears once, the control commit is not counted from branch history, the reported date matches the earliest qualifying observed push's UTC timestamp ("Compare full IDs (from evidence and report source links); compare displayed date at UTC minute precision."), all against independently recorded GitLab evidence; clean up in the guaranteed `finally`
- [X] T032 [US3] Implement S3.2 regular merge in `tests/e2e/test_kuper_e2e.py`: temporary sandbox branches and MR completed to a temporary target with a confirmed multi-parent merge result verified from commit parent IDs; assert eligible originals appear exactly once and the generated multi-parent commit receives no contribution credit, including for the merger; clean up the MR and all associated temporary branches in `finally`
- [X] T033 [US3] Implement S3.3 squash merge in `tests/e2e/test_kuper_e2e.py`: squash MR created by the collection account so the single-parent squash result would otherwise be an author candidate with verified push evidence; assert the commit-scoped MR lookup identifies the result by the MR's squash commit identifier, eligible originals stay attributed to their actual authors, the generated squash result receives no credit, and failure results when the squash row is absent without evidence of that classification; clean up in `finally`
- [X] T034 [US3] Implement S3.4 branch deletion in `tests/e2e/test_kuper_e2e.py`: known push then deletion of that temporary branch; assert KUPer exits without crashing, does not credit the deletion as a push, keeps independently verifiable earlier push evidence eligible, and when deletion metadata is contradictory/insufficient or earlier evidence is unavailable, records the scoped gap with baseline incomplete exit/report behavior rather than verifying zero or broadening the scan; compare the outcome with the actually recorded evidence; clean up in `finally`
- [X] T035 [US3] Implement S3.5 explicit configuration in `tests/e2e/test_kuper_e2e.py`: commit authored with the confirmed `KUPER_E2E_AUTHOR_EMAIL` alias distinct from the primary email in an isolated reporting window; temporary explicit configs prove the alias commit is found with `author_emails` and without the sandbox exclusion and is not credited without the alias; with the alias retained and the sandbox path in `excludes`, assert exit `0`, verified zero in terminal, valid HTML with no commit rows, and the exact `002` empty-result message, failing on incomplete results or unrelated project activity; remove the private temporary config after use
- [X] T036 [US3] Implement S3.6 sandbox subprocess output in `tests/e2e/test_kuper_e2e.py`: run the installed `kuper` entry point via the child guard with a known qualifying commit and run credentials; assert exit `0`, expected terminal summary, report containing the known commit, and zero raw occurrences of every configured token in stdout, stderr, and HTML via the leak scan, failing without quoting the matching value or captured material

**Checkpoint**: User Stories 1–3 implemented; only offline checks may have been executed during delivery.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, configured offline gates, and closeout evidence.

- [X] T037 [P] Update E2E documentation in `README.md` (new concise section on offline default selection, `live_e2e_readonly` / `live_e2e` markers, `KUPER_RUN_LIVE_E2E=1` opt-in, required env inputs, and operator-only live commands) and in `specs/006-automated-live-e2e/quickstart.md` (final lint/type-gate file lists including `tests/e2e/kuper_live_harness.py` and `tests/e2e/test_live_harness_offline.py`); state clearly that agents must not run live groups during delivery
- [X] T038 [P] Run the quickstart offline pytest gate with cached packages and fresh scratch output (`env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"`) plus the collect-only selector matrix from `specs/006-automated-live-e2e/quickstart.md` covering `tests/e2e/test_kuper_e2e.py` and `tests/e2e/test_live_harness_offline.py`; require all offline tests to pass and one read-only + six sandbox live nodes deselected; record commands and results, reporting failures or unavailable checks as not passing
- [X] T039 [P] Run the configured lint and type gates from `specs/006-automated-live-e2e/quickstart.md` against `tests/e2e/test_kuper_e2e.py`, `tests/e2e/kuper_live_harness.py`, and `tests/e2e/test_live_harness_offline.py` (Black check, isort check, pylint with `--rcfile=pyproject.toml`, mypy with `--config-file pyproject.toml` and scratch cache/cobertura output); require exit 0 from each and report any failure or unavailable gate
- [X] T040 Closeout check: run `.specify/scripts/bash/check-prerequisites.sh --json --require-spec --require-tasks --include-tasks` from the repo root and confirm it resolves `specs/006-automated-live-e2e` with `tasks.md` listed; confirm `git status`/diff shows no `src/kuper/` changes and no secrets, `.env`, scratch caches, or generated reports staged; confirm no live-marked case was executed and record operator-owned live gates (S2.1, S3.1–S3.6) as pending explicit approval after convergence

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies; must complete before any selection work validates.
- **Foundational (Phase 2)**: depends on T001 only for import/selection context; blocks all live story work (T002–T007 cannot be skipped).
- **US1 (Phase 3)**: depends on Foundational; selection tests T008/T009 fail until US2/US3 add the live cases. T011 is independent within the story.
- **US2 (Phase 4)**: depends on Foundational and US1 gate fixture (T010).
- **US3 (Phase 5)**: depends on Foundational, US1 gate (T010), and US2 subprocess guard (T013/T015) for T036's child execution.
- **Polish (Phase 6)**: depends on all story phases; T037/T038/T039 are parallel-safe; T040 depends on all.

### Story Completion Order

1. US1 (P1) — offline routine verification and opt-in gate
2. US2 (P1) — read-only smoke (requires US1 gate + Foundational credential/leak primitives; adds subprocess guard)
3. US3 (P1) — sandbox evidence (requires US1 gate + US2 subprocess guard; adds authorization/ownership/cleanup)

Equally ranked P1 stories are ordered by prerequisites; their `[USn]` labels are retained.

### Parallel Opportunities

- T037, T038, and T039 touch disjoint or read-only surfaces (documentation files vs test/lint commands with separate scratch dirs) and may run together after T001–T036.
- All other tasks edit `tests/e2e/kuper_live_harness.py`, `tests/e2e/test_live_harness_offline.py`, or `tests/e2e/test_kuper_e2e.py` in a test-first pair, so they are intentionally sequential; no `[P]` markers were placed across shared write paths.

### Parallel Example: Polish Phase

```bash
Task: "Update README.md and specs/006-automated-live-e2e/quickstart.md E2E documentation"   # T037
Task: "Run offline pytest gate and collect-only matrix"                                      # T038
Task: "Run Black/isort/pylint/mypy on the three E2E files"                                   # T039
```

---

## Implementation Strategy

### MVP First (User Story 1 + Setup + Foundational)

1. Complete Phase 1 (T001) and Phase 2 (T002–T007).
2. Complete Phase 3 US1 (T008–T011) and validate offline: default collection excludes all live nodes; guards skip before credentials.
3. Stop and review offline evidence; this is the minimum safe deliverable.

### Incremental Delivery

1. Gate + credentials + leak scan → US1 offline guarantees.
2. Add US2 read-only smoke (T012–T018) → safe GET-only live report verification interface, no writes.
3. Add US3 harness (T019–T030) and six sandbox cases (T031–T036) → full live matrix.
4. Polish docs and offline gates (T037–T040). Live execution remains operator-owned after convergence with explicit approval.

### Test-First Pairing

Each safety slice is a pair: failing offline regression (T002→T003, T004→T005, T006→T007, T008/T009→T010, T012→T013, T014→T015, T019→T020, T021→T022, T023→T024, T025→T026, T027→T028) followed by its implementation before the next slice. Live cases (T016–T017, T031–T036) are verified by offline tests and never executed during implementation.

---

## Notes

- [P] tasks = different files, no dependencies.
- Every task stays within `pyproject.toml`, `tests/e2e/test_kuper_e2e.py`, `tests/e2e/kuper_live_harness.py`, `tests/e2e/test_live_harness_offline.py`, or E2E documentation; `src/kuper/` is untouched.
- Keep credential-bearing temporary configs private, untracked, and removed after use; never commit reports, scratch dirs, or `.env`.
- Commit after each task or logical group; stop at checkpoints to validate each story offline.

---

## Phase 7: Convergence

- [X] T041 Fix report-mode terminal-summary verification in `tests/e2e/kuper_live_harness.py`: `kuper --report` prints commit URL lines instead of the table row format, so `parse_terminal_summary` yields zero rows and `_check_report_artifact`/S3.4/S3.6 row assertions fail against a valid report; parse or reconcile report-mode terminal output with the HTML commit blocks and add offline regressions for table and report modes (per S2.1, S3.4, S3.6) (contradicts)
- [X] T042 Reject oversized `KUPER_E2E_SANDBOX_PROJECT_ID` values and remote pagination page values without uncaught `ValueError` in `tests/e2e/kuper_live_harness.py`: validate/canonicalize decimal IDs with bounded string checks and raise typed `AuthorizationError` or safe handling before `int()` conversion in `authorize_sandbox` and `GitLabRest` pagination, with offline regressions for oversized inputs (per S3.7) (partial)
- [X] T043 Add separately paced harness requests in `tests/e2e/kuper_live_harness.py` so `GitLabRest` traffic obeys the plan's harness rate ceiling without overlapping collector requests, with an offline pacing regression and KUPer's own rate limit unchanged (per plan: Performance Goals request pacing) (missing)
- [X] T044 Strengthen `test_live_e2e_squash_merge_uses_commit_scoped_lookup` in `tests/e2e/test_kuper_e2e.py` to assert the guarded collector trace actually requested the commit-scoped MR lookup for the generated squash SHA in the sandbox project before accepting the absent squash row, alongside the independent API evidence (per S3.3, plan: observed squash lookup) (partial)
- [X] T045 Add offline acceptance regressions in `tests/e2e/test_live_harness_offline.py` proving sandbox write helpers reject writes aimed at default, protected, or pre-existing refs before transmission (default/existing branch checks, protected checks in advance/delete helpers, pre-existing-ref ledger rejection) with zero write API calls (per T030, FR-002) (partial)
- [X] T046 Make `resolve_read_only_window` in `tests/e2e/kuper_live_harness.py` validate explicit `KUPER_E2E_READONLY_DATE` input against the same single clock snapshot used for today/future/lookback checks instead of a fresh wall-clock read, and make the explicit-date regression deterministic for any clock date (per plan: read-only UTC window) (partial)
- [X] T047 Add an offline regression asserting `run_guarded_kuper` never passes `API_TEST_TOKEN` or `API_E2E_TEST_SA_TOKEN` to the child process even when inherited or extra env carries them, and that the read-only smoke child receives no sandbox credential (per T016, FR-002, S2.1) (partial)
