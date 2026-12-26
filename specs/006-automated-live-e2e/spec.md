# Feature Specification: Automated Live E2E Verification

**Feature Branch**: Unassigned

**Created**: 2026-12-24

**Status**: Draft

**Input**: Formalize KUPer's opt-in live GitLab verification while keeping default tests offline and confining all test writes to a dedicated sandbox.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Keep routine verification offline (Priority: P1)

As a maintainer, I want my usual test command to work without GitLab access or credentials, so I can review changes without touching the service.

**Why this priority**: Live credentials or a selection mistake must not turn a routine test run into live activity.

**Independent Test**: Check test selection and exercise both opt-in guards with simulated transport and dummy credentials.

**Acceptance Scenarios**:

1. **S1.1** Given live credentials and opt-in are present, when plain `pytest` runs with the project's default options, then both live groups are deselected, existing offline tests remain available, and no external GitLab connection is attempted, including during collection and setup.
2. **S1.2** Given either live group is explicitly selected but `KUPER_RUN_LIVE_E2E` is absent or not exactly `1`, when the test run starts, then the selected live cases safely skip before loading credentials, launching a live subprocess, or making a GitLab request. Selecting one live group does not implicitly select the other.
3. **S1.3** Given a development phase from specification through convergence, when verification is performed, then it uses only offline evidence. Missing local tests or configured checks are reported rather than replaced with a live run or described as passing.

---

### User Story 2 - Verify a real report without changing GitLab (Priority: P1)

As an operator, I want one read-only smoke check of the installed command against real GitLab, so I can verify that the report is usable and safe without preparing remote test data.

**Why this priority**: A successful exit alone does not establish that the report was written correctly or that its output is safe to share.

**Independent Test**: After convergence, manually select only `live_e2e_readonly` with the live opt-in, a read-only credential, and a supported UTC period. Check the observed request methods, process result, and newly written report.

**Acceptance Scenarios**:

1. **S2.1** Given an authorized GitLab instance and a period with independently verifiable coverage for the configured account, when the check runs `kuper --report` in a subprocess, then the process exits `0`, prints the expected verified terminal summary and report path, and creates one new valid local HTML report at that path. The report agrees with the terminal on coverage and result, including a verified empty result if applicable. Its rendered notice matches FR-005 character-for-character directly below the title, visible without expanding anything. Neither output stream nor HTML contains any configured live token. Every GitLab request made by the check, including the subprocess's requests, is a GET; no sandbox credential or setup is required.
2. **S2.2** Given missing read-only credentials, a blocked non-GET attempt, or an incomplete collection, when the check runs, then missing credentials cause a safe skip before network activity, a non-GET is blocked before transmission and fails the check, and incomplete coverage fails the smoke check rather than being accepted as verified zero. Diagnostics reveal no token or raw authenticated request or response data.

---

### User Story 3 - Verify real contribution evidence in an isolated sandbox (Priority: P1)

As a maintainer, I want to create controlled push and merge evidence in the dedicated test repository, so I can verify real GitLab behavior without changing shared projects or leaving active test resources behind.

**Why this priority**: These checks need real push and merge evidence, but an incorrect target or failed test must not put existing work at risk.

**Independent Test**: After convergence, manually select only `live_e2e` with the live opt-in, approved sandbox target, and required credentials. Verify the seven pre-010 sandbox cases below (the six baseline 006 scenarios plus the 009 branch-creation/reference-fallback case), the two 010-amended scenarios (force-push history rewrite and rewritten third-party commit), and the two 011-amended content-deduplication scenarios (cherry-pick and shifted-context rebase), eleven sandbox cases total, using independently recorded evidence for this run. Verify rejected targets, failure cleanup, and failure-output hygiene offline.

**Acceptance Scenarios**:

1. **S3.1 — Ordinary push.** Given a prepared branch and a standard push advancing it from a known nonzero tip to a distinct nonzero tip, with a pre-existing control commit and an authored date distinct from the UTC push date, when KUPer reports this period, then it discovers the push from Activity and verifies actual push membership via the exact `before..after` range. The eligible run commit appears once even when qualifying evidence repeats, the control commit is not counted merely because it is in branch history, and the reported date corresponds to the earliest qualifying observed push's UTC timestamp, not the author date. The timestamp is checked against the GitLab event at the precision the relevant evidence or output exposes.
2. **S3.2 — Regular merge.** Given a completed MR on temporary sandbox branches with a confirmed multi-parent merge result, when KUPer reports the attributable original contributions and evaluates the merge result, then eligible originals appear exactly once and the generated multi-parent commit receives no contribution credit, including for the merger.
3. **S3.3 — Squash merge.** Given a completed squash MR for which the single-parent squash result would otherwise be an author candidate with verified push evidence, when KUPer evaluates it, then the commit-scoped MR lookup identifies it by the MR's squash commit identifier. Eligible originals remain attributed to their actual authors and the generated squash result receives no credit. Absence of the squash row without evidence of this classification is not a pass.
4. **S3.4 — Branch deletion.** Given a known push followed by deletion of that temporary branch, when KUPer reports on the resulting Activity, then it finishes without crashing and does not credit the deletion as a push. A confirmed deletion adds no rows; independently verifiable earlier push evidence remains eligible. If deletion metadata is contradictory or insufficient, or required earlier evidence is unavailable, the result records the applicable scoped gap, uses the baseline incomplete exit/report behavior, and neither broadens the scan nor claims verified zero. Compare the outcome against the actual recorded evidence, not just the fact that the branch disappeared.
5. **S3.5 — Explicit configuration.** Given a test commit with a confirmed author alias distinct from the account's primary email and a reporting window isolated to the sandbox, when the CLI runs with temporary explicit configs, then the alias-authored commit is found with `author_emails` and without the sandbox exclusion, and is not credited without the alias. With the alias retained and the sandbox path in `excludes`, the command exits `0`, shows verified zero in the terminal, and writes a valid HTML report with no commit rows and the exact `002` empty-result message. An incomplete result or unrelated project activity is not a passing empty result.
6. **S3.6 — Sandbox subprocess output.** Given an authorized sandbox run with a known qualifying commit and the live credentials configured for that run, when the installed CLI subprocess requests a report, then it exits `0` with the expected terminal summary and a report containing the known commit; the configured tokens have zero raw occurrences in stdout, stderr, and the HTML. A leak check must fail without quoting the matching value or captured material.
7. **S3.7 — Write authorization.** Given missing required credentials, an absent or blank target, a target identifying a different host or repository, or a target whose identity cannot be verified against the approved sandbox, when the mutating group starts, then it skips or fails with a safe reason before any remote write. A lookalike path, a redirect, or a token with broad permissions cannot authorize a different target. A write aimed at a default, protected, or pre-existing branch is likewise rejected before transmission.
8. **S3.8 — Failure cleanup.** Given a failure during partial setup, after a write whose result is uncertain, or during assertions, when the case unwinds, then `finally` cleanup accounts for resources owned by that run, closes still-open test MRs and removes all associated temporary remote branches, including merge targets. Already-closed/merged MRs and already-removed branches satisfy the corresponding cleanup condition. Cleanup failure must be visible and must not prevent attempts on remaining resources; unresolved resources fail the run with safe identifiers for follow-up. Neither cleanup nor its diagnostics may affect an unrelated resource or disclose credentials, including in pytest tracebacks, assertion output, or local-variable displays.

### Edge Cases

- Missing opt-in or credentials cannot trigger remote activity (S1.1-S1.2, S2.2). Missing or unverified sandbox authorization cannot trigger a write (S3.7).
- A commit may be observed more than once, and its author date is not its reporting date (S3.1). An absent squash row is not by itself proof of correct classification (S3.3).
- Deletion can leave prior evidence available or unavailable; verified zero and incomplete coverage are not interchangeable (S3.4-S3.5).
- A failed assertion, ambiguous write result, or cleanup error must not reveal credentials or strand resources without a visible failure (S3.6, S3.8).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Register exactly two live pytest markers in `pyproject.toml`: `live_e2e_readonly` and `live_e2e`. Default `addopts` MUST deselect both. Both MUST independently require `KUPER_RUN_LIVE_E2E=1` before live setup or credential loading, even when default selection options are overridden. Keep the existing offline `e2e` group and default verification free of external GitLab calls irrespective of environment settings.
- **FR-002**: Live execution MUST be manually initiated by the user after convergence. Specification, planning, task generation, implementation, and convergence MUST NOT make live GitLab calls or run either live group. Verify safety guards and failure handling deterministically offline and preserve applicable local regression and configured lint/type review gates from the constitution.
- **FR-003**: The read-only group MUST contain one real `kuper --report` subprocess check. It MUST enforce and verify GET-only traffic for the entire check, including the child process, without depending solely on credential permissions. Use a read-only credential; use no write setup, cleanup, or mutation credentials. Preserve collection scope, request limits, exit codes, and coverage semantics from the baseline. The smoke check MUST verify exit `0`, an expected verified terminal summary, the announced path, and a fresh valid HTML report consistent with that run; incomplete coverage is not a successful smoke result.
- **FR-004**: The sandbox group MUST cover six baseline scenarios (S3.1-S3.6) plus the 009 branch-creation/reference-fallback case (seven pre-010 sandbox cases) in `tests/e2e/test_kuper_e2e.py`, with the [010 amendment](../010-report-advisories-and-rewrite-detection/contracts/advisories-and-rewrite-detection.md#live-e2e-amendment-006) adding the force-push history-rewrite and rewritten third-party commit scenarios and the [011 amendment](../011-content-deduplication/contracts/content-deduplication.md#live-e2e-amendment-006) adding the cherry-pick and shifted-context rebase content-deduplication scenarios for eleven sandbox cases / twelve live cases including the read-only smoke check / fourteen collected nodes in total in that group. Use run-owned evidence, a supported UTC period, and bounded waits for GitLab evidence. Check actual Activity discovery and direct-range use, the earliest qualifying push time, full-identifier deduplication, multi-parent exclusion, and commit-scoped squash classification as described in S3.1-S3.3. Apply the baseline evidence and exit rules after deletion. Verify both alias matching and exclusions through the explicit temporary configuration, including the `002` verified-zero terminal and HTML outcome.
- **FR-005**: Verify the following exact rendered notice on the read-only report, directly below the title and visible without opening any disclosure. The report remains a technical summary: it MUST NOT classify individual commits as creative work or substitute for the author's reporting note.

  > Niniejszy raport ma charakter zestawienia technicznego i może obejmować commity dodatkowe (kontekstowe, porządkowe lub inne niż działalność twórcza). Wykaz commitów zakwalifikowanych jako praca twórcza określa powiązana notatka autora w systemie raportowania — wyłącznie oba dokumenty łącznie (wraz z właściwą akceptacją/ewidencją wg umowy lub regulaminu) stanowią podstawę do dokumentowania honorarium autorskiego.

- **FR-006**: Require a nonblank `KUPER_E2E_SANDBOX_PROJECT` naming the dedicated sandbox project. Before any remote write, verify the approved origin, exact project path and resolved project identity against the dedicated sandbox configuration; the opt-in value alone MUST NOT designate an arbitrary project as safe. Apply the same target restrictions to setup, test actions, and teardown. Only the harness may write, and only to run-owned temporary branches and MRs in the sandbox. Never modify the default branch, protected branches, pre-existing refs, or repository settings. KUPer collection remains read-only in both groups.
- **FR-007**: Enter a guaranteed `finally` cleanup path before any mutating setup. Track ownership through partial or ambiguous writes and attempt cleanup for each run-owned resource even if another cleanup step fails. Verify no open test MR or temporary remote branch remains before reporting success. Report unresolved cleanup as a failure with credential-free recovery details. Historical records of closed or merged MRs may remain; preserving the safety boundary takes precedence over cleanup if ownership cannot be proven.
- **FR-008**: Verify zero raw occurrences of every configured live token in the checked subprocess stdout, stderr, and HTML. Prevent leakage during both successful and failing execution, including test assertion introspection, tracebacks, local-variable displays, request evidence and cleanup diagnostics. Do not expose tokens in command arguments, URLs, or persisted test logs; send GitLab tokens only in the `PRIVATE-TOKEN` header. Keep any credential-bearing temporary config private, untracked, and remove it after use. Report leak detection as a safe failure without reproducing captured data. Do not change the baseline redaction or refusal contract.

### Key Entities *(include if feature involves data)*

- **Live verification run**: The user's explicit selection and authorization, target instance, UTC period, and result.
- **Sandbox resources**: One independently approved GitLab project and the unique temporary refs and MRs owned by a test run.
- **Contribution evidence**: GitLab Activity timestamps, exact push tip pairs, full commit identifiers, parent counts, and commit-scoped MR classification.
- **Verification output**: Subprocess status, terminal summary, local HTML report, and credential-free test and cleanup diagnostics.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Default verification selects zero live tests and makes zero external GitLab requests; 100% of opt-in denial checks avoid live setup and credential loading.
- **SC-002**: In the one read-only smoke case, 100% of outbound GitLab requests are GETs, the verified summary and HTML agree, and the notice matches the published text character-for-character. A reviewer can locate the report and identify its coverage and notice on the first attempt without consulting network logs.
- **SC-003**: In the seven pre-010 sandbox scenarios (six baseline plus the 009 branch-creation/reference-fallback case), the two 010-amended scenarios, and the two 011-amended content-deduplication scenarios, every run-owned result matches the independently established push, attribution, advisory and coverage expectations, with zero duplicate or generated contribution rows. The verified-zero run produces one valid empty report and zero commit rows.
- **SC-004**: Every rejected sandbox target performs zero writes. Every successful teardown leaves zero open test MRs and zero temporary remote branches; every unresolved teardown is reported as a failure with safe follow-up details.
- **SC-005**: Across subprocess output checks and exercised failure paths, zero configured tokens are exposed in terminal streams, HTML, or emitted test diagnostics.

## Assumptions

- The [constitution](../../.specify/memory/constitution.md) governs local gates, operational approval, and secret hygiene. The authorized sandbox harness may create test evidence; this is not permission for KUPer to write or for an agent to run the live tests during delivery.
- [001 reporting](../001-trustworthy-commit-reporting/spec.md), [002 HTML and exit outcomes](../002-html-commit-report/contracts/cli.md), [003 configuration](../003-local-yaml-config/spec.md), [004 GitLab compatibility](../004-gitlab-compatibility/contracts/gitlab-compatibility.md), and [005 redaction](../005-redaction-contract/spec.md) define the behavior under test. In particular, correct squash attribution means crediting eligible originals to their authors, not crediting the generated squash result. `006` adds live verification without changing product contracts or replacing `005`'s offline matrix. The instruction to leave live tests unchanged applied to `005`, not this follow-on feature.
- Reuse the existing `.env` key names `API_TEST_TOKEN` and `API_E2E_TEST_SA_TOKEN`: the primary role is collection, and the sandbox role supplies a separate actor for writes or cross-user checks as needed. For the read-only case, the collection credential must be read-only. Availability and permissions are operator prerequisites, not inferred from key names. A manually authorized sandbox run requires a dedicated project capable of regular and squash merges into temporary targets, controlled test identities, and GitLab evidence sufficient for each assertion. Where setup-only Activity would affect coverage, keep it outside the reporting account or measured window. Missing prerequisites are reported as skipped or failed, not as passing live evidence.
- Scope is the live tests and their selection configuration. Do not change `src/kuper/` for this feature; investigate a genuine defect separately if discovered during later authorized live execution. Do not replicate the offline retry, malformed JSON, redaction-marker collision, or split-stream matrices. The author's reporting note, approval, recordkeeping, and compensation decisions stay out of scope.
