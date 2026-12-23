---
description: "Implementation tasks for GitLab compatibility and degraded evidence"
---

# Tasks: GitLab Compatibility and Degraded Evidence

**Input**: [Plan](plan.md), [specification](spec.md), [research](research.md), [data model](data-model.md), [GitLab read and result contract](contracts/gitlab-compatibility.md), and [quickstart](quickstart.md).

**Prerequisites**: Existing KUPer checkout, Python 3.9+ compatibility, existing Requests/PyYAML dependencies, and cached pytest and lint tools. Use the existing pytest and injected HTTP/clock seams. No project scaffolding, dependencies, flags, configuration, or live GitLab access is needed for implementation. **Status**: all 40 tasks complete; feature implemented and frozen on branch `develop`.

**Tests**: Required by FR-010 and the [constitution](../../.specify/memory/constitution.md). For each slice run the focused regression before changing production code; demonstrate a failure on the behavior being fixed, then rerun the slice to green before starting the next. Keep existing passing controls. Assert observable results and request traces, not just helper outputs.

## Format: `[ID] [P?] [Story] Description`

`[P]` marks tasks that can start together after the prerequisites in the execution graph; named groups below specify the concurrent write paths. Acceptance IDs R1-R6, E1-E6 and T1-T5 refer to [spec.md](spec.md), not task identifiers.

## Path Conventions

Paths in task descriptions are relative to the repository root. For a focused run, use the offline command in [quickstart.md](quickstart.md) with its test arguments replaced by the named files or pytest node IDs. Tests write only to pytest temporary directories or approved scratch paths; keep tokens, local configuration, and generated reports out of Git.

## Phase 1: Setup (Shared Infrastructure)

- [X] T001 Confirm `pyproject.toml` still excludes `live_e2e` by default, run the exact offline baseline command in `specs/004-gitlab-compatibility/quickstart.md`, and initialize `specs/004-gitlab-compatibility/verification.md` with the checkout ref, tool versions, command and observed results. Compare with the 259-test planning baseline; report and diagnose any drift before behavior work. Do not fetch uncached dependencies or use private configuration.

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Establish transport guarantees used by all three stories without changing the collector's public result shape.

- [X] T002 Add focused `get_json` and `get_paginated` regressions in `tests/unit/test_gitlab_transport.py` for E1: empty/non-JSON/truncated body and a decoder exception with dummy secrets, valid `null` versus `[]`, bad shape versus HTTP/network failure, first/later pages, and a subsequent independent successful read. Assert no latch, retry, or leaked parser text.
- [X] T003 In `src/kuper/gitlab_transport.py`, add typed failures under the existing catchable transport error and fixed safe `invalid JSON response` diagnostics. Enforce object shape for singular reads and list shape for pages without treating `null` as empty. Apply the model constraints verbatim: “Separate HTTP/network, invalid JSON, wrong shape and continuation failures. Do not retain response or parser excerpts in user-facing diagnostics. Only terminal throttling sets the latch.” Keep caller catch compatibility and make T002 pass.
- [X] T004 Add R6 continuation regressions in `tests/unit/test_gitlab_transport.py`: absolute, root- and query-relative targets, configured base subpath, empty first page, sparse next link inheriting filters, explicit matching `ref_name`, and rejected changed bounds/route, duplicate keys, malformed or off-origin targets, redirects and canonical cycles. Assert rejected targets never receive a request and a failed page produces no partial list.
- [X] T005 In `src/kuper/gitlab_transport.py`, validate next links against the original route, origin and fixed filters; resolve relative targets against the supplying page, inherit omitted bounds, use server-supplied page positions, and track canonical visited targets including the initial effective query. Keep timeouts, GET-only, disabled redirects/adapter retries and header-only token handling. Implement: “Continue only on a validated next link. Append only decoded list pages; publish accumulated rows only after the final valid page. An invalid or failed page discards this lookup, not independent completed reads.” Make T004 pass; preserve the sparse-pagination fixtures without weakening scope assertions.
- [X] T006 Add T1-T2 and T5 transport regressions in `tests/unit/test_gitlab_transport.py` with fake wall/monotonic clocks: mixed-case header, trimmed fractional/zero seconds, supported HTTP-date formats, future/equal/past dates, exact and excessive numeric/date cap, missing/empty/whitespace/unparseable/negative/NaN/positive and negative infinity, and second 429 regardless of header. Assert exact attempts, safe terminal reason, first-latch precedence over later URL/page validation, and no further waits. Check the shared page/retry window before, at and after expiry, including the nonpositive-wait recheck without a nonpositive sleep. Test expiry through the public gate with a monotonic fake clock; if eviction makes the defensive branch unreachable through valid clock inputs, review its no-sleep/recheck behavior directly rather than weakening eviction to force a branch hit.
- [X] T007 In `src/kuper/gitlab_transport.py`, implement T006 with the existing injected clocks, finite-value and HTTP-date validation, no clamping, and the first terminal failure checked at both read entry points before resolution or waiting. Return distinct safe causes `unusable retry delay`, `retry delay exceeds cap`, and `repeated throttle`; preserve ordinary non-429 behavior and enforce three starts per rolling second. Apply: “One retry per request/page if its delay is 0-60 seconds inclusive. Terminal state cannot be cleared within a run. At the one-second boundary an old start expires. A nonpositive computed wait causes a fresh eligibility check without sleeping.” Run the entire transport suite.

**Checkpoint**: Typed failures, bounded pagination and a latched transport are proven with simulated HTTP before collector behavior changes.

## Phase 3: User Story 1 - Trust the result when GitLab cannot verify a push (Priority: P1)

**Goal**: Distinguish an empty direct range, unsupported capability, and an unavailable exact push without inventing contributions.

**Independent Test**: After Phase 2, run the real collector and CLI against fake pushes; verify exact range requests, no fallbacks, verified-zero versus incomplete, and retention of independently verified commits.

### Range and Scope Slice

- [X] T008 [P] [US1] Add R1-R4 and collector-side R6 regressions in `tests/unit/test_push_evidence.py`: one compatible probe, multi-page nonempty probe, failed probe at either page with each failure kind, exact divergent/verified-empty range, late range failure with no partial rows, cached failed lookup, no second probe, and no fallback even with MR evidence. Assert exact gaps, scope and trace.
- [X] T009 [P] [US1] Add a CLI boundary regression for R6 in `tests/e2e/test_trustworthy_reporting_offline.py` using actual transport with fake HTTP: reject an unrelated same-origin next target, preserve unaffected rows and scoped incomplete status, issue only same-origin GETs, keep the token header-only, and make no downstream reads for a known excluded project or any fallback for the failed range.
- [X] T010 [US1] In `src/kuper/gitlab_activity.py`, implement explicit capability states `unchecked`, `supported`, `unsupported`, `unavailable` and the FR-002 gap mapping, including the active push when the probe fails terminally. Apply: “Move from unchecked once, according to complete empty list, complete nonempty list, or read failure. Actual equal-tip events never affect probe state.” Key actual results by `(project_id, before_sha, after_sha)` and apply: “Cache success and failure for the run; no union with MR-only evidence. Keep existing per-entry validation on a successfully read list.” Use only direct ranges and make T008-T009 pass.

### Equal-Tip Slice

- [X] T011 [US1] Add R5 and equal-tip R6 cases in `tests/unit/test_push_evidence.py`: case-only tip changes, absent count, integer zero, explicit null/bool/noninteger/positive/negative counts, malformed and zero tips, deletion precedence, and independence from a prior unsupported probe. Include the equal-tip-only complete-zero outcome and no requests from the equal-tip event beyond permitted project resolution.
- [X] T012 [US1] In `src/kuper/gitlab_activity.py`, preserve raw count presence/value and emit `push evidence / contradictory equal-tip evidence` only for otherwise valid equal tips with an invalid declared count. Apply: “Use the existing deletion and invalid-tip rules first. Compare valid full tips case-insensitively. Equal tips + missing count or integer zero produce no rows; otherwise they produce an event gap.” Make T011 pass without touching probe state for either equal-tip outcome.
- [X] T013 [US1] Verify R1-R6 independently with `tests/unit/test_push_evidence.py`, `tests/unit/test_gitlab_transport.py` and the R6 case in `tests/e2e/test_trustworthy_reporting_offline.py`; record exact rows/status/gap types, requests and forbidden fallback checks in `specs/004-gitlab-compatibility/verification.md` (SC-001 and scope portion of SC-003).

## Phase 4: User Story 2 - Understand which evidence is malformed (Priority: P1)

**Goal**: Route malformed input to scoped, safe gaps without crediting unverifiable evidence or losing independent verified rows.

**Independent Test**: After Phase 2 and the US1 range mapping, inject failed reads, malformed discovery/MR inputs and credential-bearing decoder text; verify typed gaps, row retention, terminal/HTML parity and exit behavior without contacting GitLab.

### Discovery Slice

- [X] T014 [P] [US2] Add E4-E5 discovery regressions in `tests/unit/test_push_discovery.py` for missing and invalid branches, alternate/nested `refs/` prefixes, valid raw and `refs/heads/` aliases, recognized tags, out-of-period filtering, invalid IDs and event ordinal fallback, equivalent numeric ID spellings, and metadata unavailable versus missing path. Assert gap precedence, unaffected sibling rows and no reads initiated by invalid events.
- [X] T015 [P] [US2] Add the E4 branch-hint control in `tests/unit/test_commit_attribution.py`: an invalid optional target/source label must not outrank a valid target occurrence or add a gap; keep full-ID deduplication and existing target preference. Exercise the real collector with fake HTTP.
- [X] T016 [US2] In `src/kuper/gitlab_activity.py`, normalize and validate project/event/branch references before lookups, share the literal branch validator with optional MR hints, and never invoke Git on API data. Apply: “Ignore known out-of-period events and explicit tags before reference checks. Validate remaining inputs in FR-006 order.” For project identity apply: “Reject booleans, null, non-integers and non-ASCII decimal text. Accept nonblank path from successful metadata before applying exclusions. Failed metadata or unknown path prevents downstream reads; exclusion itself is not a gap.” Use the usable event ID or Activity ordinal and make T014-T015 pass.

### Classification Slice

- [X] T017 [US2] Add E2-E3 cases in `tests/unit/test_commit_attribution.py`: wrong or missing list versus non-object item, late-page error, `[]`, explicitly null fields, missing/blank/abbreviated/non-hex/wrong-type fields, malformed record even when another match exists, and exact case-insensitive generated match. Check scoped cache hits and safe field names without echoing values; preserve multi-parent and independent-occurrence controls.
- [X] T018 [US2] In `src/kuper/gitlab_activity.py`, classify only fully fetched commit-scoped MR lists. Apply: “Unavailable on failed or wrong-shape pages. Malformed if a complete list has a non-object item or either required field is missing or not null/full hex. Only after all records validate, recognize case-insensitive generated-result matches. Optional hints do not determine verification. Cache the evidence result independently of display scope.” Map exact FR-005 reasons, preserve existing exclusions and authorship/parent policy, and make T017 pass.

### Decode and Report Slice

- [X] T019 [US2] Add E1/E6 simulated CLI regressions in `tests/e2e/test_trustworthy_reporting_offline.py` covering the FR-004 read-stage table (first and later pages where applicable), invalid JSON versus valid `null`, known rows and no rows on incomplete runs, optional nonterminal failures, and fatal profile failure. Compare actual terminal, exit code and requested HTML, with dummy-secret and literal-markup checks. Reuse passing baseline cases where they prove the same behavior.
- [X] T020 [US2] In `src/kuper/gitlab_activity.py`, finish FR-004 stage routing with the transport's safe typed cause, preserving fatal profile/no artifact, independent rows and optional-detail isolation; keep the existing result consumer in `src/kuper/cli.py` and change it only if T019 exposes an integration defect. Apply: “Deduplicate by `(stage, scope, reason)`, retain stable event/project scope and credential-safe descriptions. Required gaps cause incomplete status; optional detail failures do not add gaps.” Make T019 pass without changing the 001-003 output or exit contract.
- [X] T021 [US2] Verify E1-E6 independently in `tests/unit/test_gitlab_transport.py`, `tests/unit/test_push_discovery.py`, `tests/unit/test_commit_attribution.py` and the relevant cases in `tests/e2e/test_trustworthy_reporting_offline.py`; record stage/scope/reason, absence of leaked parser excerpts/credentials, first-review readability and actual terminal/HTML agreement in `specs/004-gitlab-compatibility/verification.md` (SC-002).

## Phase 5: User Story 3 - Respect GitLab throttling without abandoning verified work (Priority: P1)

**Goal**: Prove the existing request limit and the new retry/latch behavior carry through all required and optional collection paths.

**Independent Test**: After Phase 2 and the US1/US2 evidence routing, simulate 429 responses and time at each path. Verify that verified rows survive, optional detail status stays separate, and no starts or waits occur after a terminal decision.

### Run-Wide Stop Slice

- [X] T022 [P] [US3] Add T3 CLI cases in `tests/e2e/test_trustworthy_reporting_offline.py` for terminal throttle during profile, Activity continuation, project lookup, probe, exact range and MR classification. Check fatal versus coverage-result behavior, triggering scoped gap(s) plus `terminal throttling stop` where applicable, prior verified rows, no subsequent reads/waits including requested diffs, and new-run reset.
- [X] T023 [P] [US3] Add T4 collector cases in `tests/unit/test_report_details.py` for a terminal stop while reading a diff, unavailable remaining details, nonterminal decode failure followed by a successful later diff, unchanged complete and already-incomplete results, and no diff calls with reporting omitted.
- [X] T024 [US3] In `src/kuper/gitlab_activity.py`, stop required loops at their first latched failure after recording the triggering evidence gap, preserve verified rows, add the run-level gap only for required collection, and finalize coverage before optional reads. Keep optional detail failures local and stop remaining detail fetches only on a terminal latch. Keep a fresh governed transport per CLI run in `src/kuper/cli.py`; alter only if the integration test shows reuse. Make T022-T023 pass.
- [X] T025 [US3] Verify T1-T5 independently with `tests/unit/test_gitlab_transport.py`, `tests/unit/test_report_details.py` and the throttling CLI cases in `tests/e2e/test_trustworthy_reporting_offline.py`; record attempts, header decisions, exact cap and gate boundary evidence, post-latch zero requests/waits and optional-detail states in `specs/004-gitlab-compatibility/verification.md` (SC-003).

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T026 [P] Update `README.md` reporting scope with capability-based support, verified equal-tip versus gap behavior, and the bounded retry/terminal distinction; use `specs/004-gitlab-compatibility/contracts/gitlab-compatibility.md` as the source. Do not claim a minimum GitLab version or live parity and leave frozen feature artifacts unchanged.
- [X] T027 [P] Run the full offline suite from `specs/004-gitlab-compatibility/quickstart.md` and the configured Black, isort, pylint and mypy gates for `src/kuper/` and `tests/` as applicable. Record exact commands, counts, failures/unavailable checks and the R/E/T traceability results in `specs/004-gitlab-compatibility/verification.md`. Route generated mypy output to scratch. Require all applicable gates for review (FR-010, SC-004).
- [X] T028 Confirm `git diff --check`, only intended changes and no credentials/scratch artifacts, and verify 001-003 contracts and all SC outcomes against `specs/004-gitlab-compatibility/verification.md`. For any requested instance-specific support claim, obtain separate operator approval for the read-only smoke check in `specs/004-gitlab-compatibility/quickstart.md` before using a live instance and record its observed result or blocker. Otherwise record live validation as not requested/unverified; offline results do not close that gate.

## Dependencies & Execution Order

### Phase Dependencies

- Setup starts immediately; Foundation blocks stories. US1 establishes the range behavior E1 expects; US2 establishes the stage routing and stable coverage that US3 verifies under throttle. All three are P1; the order follows these prerequisites.
- Use this graph (arrows mean prerequisite to dependent): `T001 -> T002 -> T003 -> T004 -> T005 -> T006 -> T007 -> {T008,T009} -> T010 -> T011 -> T012 -> T013 -> {T014,T015} -> T016 -> T017 -> T018 -> T019 -> T020 -> T021 -> {T022,T023} -> T024 -> T025 -> {T026,T027} -> T028`. A brace group means every member shares the incoming prerequisites and must finish before the next task.

### User Story Dependencies

| Story | Starts after | Independent verification | Acceptance and outcome |
| --- | --- | --- | --- |
| US1 | T007 | T013 | R1-R6: exact range/rows and no broadened scope, SC-001 and trace portion of SC-003 |
| US2 | T013 | T021 | E1-E6: typed stage, safe diagnostics, row/exit/HTML parity, SC-002 |
| US3 | T021 | T025 | T1-T5: accepted and rejected retry, stop and gate traces, SC-003 |
| Cross-cutting | T025 | T027-T028 | FR-010 and SC-004: all 17 scenarios, 001-003 regressions and constitutional gates |

### Within Each User Story

Finish each focused red-to-green slice before proceeding to the next. Parallel work is limited to the named pairs; the collector and transport are shared files, not parallel edit lanes across stories. For verification-only commands, do not autoformat or update unrelated fixtures.

### Parallel Opportunities

- US1, after T007: T008 owns `tests/unit/test_push_evidence.py` while T009 owns `tests/e2e/test_trustworthy_reporting_offline.py`; both feed T010.
- US2, after T013: T014 owns `tests/unit/test_push_discovery.py` while T015 owns `tests/unit/test_commit_attribution.py`; both feed T016.
- US3, after T021: T022 owns `tests/e2e/test_trustworthy_reporting_offline.py` while T023 owns `tests/unit/test_report_details.py`; both feed T024.
- Polish, after T025: T026 writes `README.md`; T027 writes `specs/004-gitlab-compatibility/verification.md` only and runs source/test checks without rewriting code. Both feed T028.

## Implementation Strategy

### MVP First (User Story 1)

Complete Setup, Foundation and US1, then run T013 and the offline regression/lint gates on that slice for a local demonstration. This is the smallest end-to-end increment that distinguishes a verified empty push from failed evidence while preserving bounded reads. It is not a completed 004 release.

### Incremental Delivery

Add US2 and pass T021, then add US3 and pass T025. Finish T026-T028 before review or any release claim. No instance certification follows from mocks or a passing build.

### Parallel Team Strategy

Use one owner for each production slice and split only the disjoint test files named in Parallel Opportunities. Merge the focused failing checks before changing the shared implementation; run the paired checks together after the fix.

## Notes

The quoted constraints are copied from [data-model.md](data-model.md). Existing README and CLI contracts remain the baseline for unchanged behavior. No checkboxes are complete at task-generation time.


## Phase 7: Convergence

- [X] T029 CRITICAL Reject malformed explicit pagination next entries in src/kuper/gitlab_transport.py and add offline regressions proving incomplete evidence rather than verified empty per Constitution V, FR-001 (contradicts)
- [X] T030 Remove untrusted MR iid values from malformed-field diagnostics in src/kuper/gitlab_activity.py while identifying the required field, and add offline output regressions per FR-005, SC-002 (contradicts)
- [X] T031 Accept valid Git branch names containing an interior refs component in src/kuper/gitlab_activity.py while rejecting nested refs namespaces, with discovery and hint regressions per FR-006 (contradicts)
- [X] T032 Handle arbitrarily long ASCII decimal project identifiers without an uncaught conversion exception in src/kuper/gitlab_activity.py, with a discovery regression per FR-006 (partial)


## Phase 8: Convergence

- [X] T033 CRITICAL Handle oversized numeric pagination positions without uncaught conversion errors in src/kuper/gitlab_transport.py; reject unsafe or unrepresentable positions as typed continuation failures and add offline transport and collector regressions proving incomplete coverage and no further requests per Constitution V, FR-001, FR-004 (contradicts)


## Phase 9: Convergence

- [X] T034 CRITICAL Handle Activity timestamps whose UTC conversion overflows in src/kuper/gitlab_activity.py as unusable timestamps, preserve independently verified siblings, and add offline boundary regressions proving incomplete coverage without a traceback per Constitution V, FR-006 (contradicts)


## Phase 10: Convergence

- [X] T035 CRITICAL Recognize next as a relation token in multi-valued Link rel attributes in src/kuper/gitlab_transport.py, validate and follow its continuation without treating the first page as complete, and add offline real-Response transport and collector regressions including an empty first page and nonempty later page per Constitution V, FR-001, R2 (contradicts)


## Phase 11: Convergence

- [X] T036 CRITICAL Detect ambiguous multiple next relations in raw Link headers before requests.Response.links collapses them in src/kuper/gitlab_transport.py; fail the logical read as a typed continuation error without following an ambiguous target, and add real-response and collector regressions per Constitution V, FR-001 (contradicts)


## Phase 12: Convergence

- [X] T037 CRITICAL Handle quoted semicolons in raw Link header parameters in src/kuper/gitlab_transport.py so a later next relation is followed or safely rejected rather than silently treated as a final page; add real-response and collector regressions with empty first and nonempty later pages per Constitution V, FR-001 (contradicts)


## Phase 13: Convergence

- [X] T038 CRITICAL Validate or reject Link anchor context overrides in src/kuper/gitlab_transport.py before following next relations, so links for an unrelated context cannot supply evidence; add real-response transport and collector regressions proving incomplete coverage and no invalid continuation request per Constitution V, FR-001 (contradicts)


## Phase 14: Convergence

- [X] T039 CRITICAL Validate next-link anchors against the effective supplying request URL including separately passed initial query parameters in src/kuper/gitlab_transport.py; reject different filter contexts and accept matching contexts, with real-response transport and collector regressions per Constitution V, FR-001, T038 (contradicts)


## Phase 15: Convergence

- [X] T040 Compare equivalent percent-encoded unreserved characters in next-link anchor query contexts in src/kuper/gitlab_transport.py without accepting changed filter values; add real-response regressions for matching encoded and mismatched contexts per T039, FR-001 (partial)
