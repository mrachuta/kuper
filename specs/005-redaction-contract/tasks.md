---
description: "Implementation tasks for the credential redaction contract"
---

# Tasks: Credential Redaction Contract

**Input**: [Plan](plan.md), [specification](spec.md), [research](research.md), [data model](data-model.md), [redaction boundary contract](contracts/redaction.md), and [quickstart](quickstart.md).

**Prerequisites**: Existing KUPer checkout on `develop`, Python 3.9+ compatibility, existing Requests/PyYAML dependencies, cached pytest and the configured check tooling. Use the existing package, templates, pytest seams and injected service/transport/YAML-parser doubles. No project scaffolding, runtime dependencies, flags, configuration keys, endpoints or live GitLab access are needed.

**Tests**: Required by FR-011 and the [constitution](../../.specify/memory/constitution.md). For each slice, write the focused failing check first, implement the smallest change that makes it pass, then rerun the slice to green before starting the next slice and keep existing passing controls. Exercise only dummy secrets, temporary files and simulated services. Leave `tests/e2e/test_kuper_e2e.py` `live_e2e` cases unchanged and do not run them.

## Format: `[ID] [P?] [Story] Description`

`[P]` marks tasks that can start together after the named prerequisite; named parallel groups below specify the concurrent write paths. S1.x, S2.x and S3.x refer to [spec.md](spec.md), and FR-001 to FR-011 refer to its functional requirements, not task identifiers.

## Path Conventions

Paths in task descriptions are relative to the repository root. For a focused run, use the offline command in [quickstart.md](quickstart.md) with its test arguments replaced by the named files or pytest node IDs. Tests write only to pytest temporary directories or fresh scratch paths under `/opt/data/cache/scratch`; keep dummy tokens, local configuration, coverage data and generated reports out of Git.

## Phase 1: Setup (Shared Infrastructure)

- [X] T001 Confirm `pyproject.toml` still excludes `live_e2e` by default, run the exact offline baseline command in `specs/005-redaction-contract/quickstart.md` from the repository root, and initialize `specs/005-redaction-contract/verification.md` with the checkout ref, worktree state, Python/pytest/Requests/PyYAML versions, exact command and observed results. Compare with the planning baseline of **511 passed, 6 deselected**; diagnose any drift before behaviour work. Do not fetch uncached dependencies or open private configuration.
- [X] T002 Provision the declared coverage tooling (`coverage[toml]>=7` from the dev extras in `pyproject.toml`) offline from an approved local cache or wheelhouse, and demonstrate `coverage --version` plus branch measurement of a child CLI process using `COVERAGE_PROCESS_START`/sitecustomize under scratch. Record exact commands, tool version and child participation in `specs/005-redaction-contract/verification.md`; if the dependency cannot resolve offline, record the blocker and do not mark the coverage gate passed.
- [X] T003 With coverage tooling available, measure pre-change branch arcs from the unmodified checkout's offline suite over the redaction and output paths in `src/kuper/cli.py`, `src/kuper/gitlab_activity.py` and `src/kuper/gitlab_transport.py`, including subprocess-only arcs, and confirm child processes contributed arcs. Record in `specs/005-redaction-contract/verification.md` an inventory of every currently unexercised redaction and collision-fallback branch in the terminal, configuration/diagnostic, transport and HTML paths with file, function/line, branch condition and the scenario that would exercise it; keep coverage data in scratch, not the checkout (FR-011). If tooling remains unavailable, record the blocker and leave the inventory incomplete rather than claiming coverage.

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Establish one deterministic redaction policy shared by transport, configuration diagnostics, terminal streams and reports.

- [X] T004 Add focused unit regressions in `tests/unit/test_redaction_policy.py` for FR-001 and FR-002 through the existing seams `redact_secret_value` and `redaction_marker` in `src/kuper/gitlab_transport.py` and `redact_secret_text` and `_redact_config_text` in `src/kuper/gitlab_activity.py`: absent, empty, whitespace-only and non-string secrets leave text unchanged with no marker and no stringification; nonblank one- and two-character strings and values with surrounding whitespace are matched exactly and case-sensitively without trimming; text without the token is unchanged; the first eligible named marker follows the order `***`, `[REDACTED]`, `REDACTED`, `###`, `HIDDEN`, `MASKED`, `xxxx`, `____`, `%%%%`; skip `***` for any token containing `*` and skip any marker containing a protected value; reject a substitution that re-creates a protected value in its retained context at either boundary; after named choices are exhausted, choose three repetitions of the first usable character in ascending order over U+E000 through U+F8FF, skipping characters present in active credentials and checking the resulting text again; when no replacement is safe, produce an explicit exhaustion/withheld result instead of an unchecked default marker; with multiple active candidates, verify every active value after replacement. Drive exhaustion by injecting the marker and private-use candidate sequences where occupying the whole range is impractical. Run the file against the current source and confirm its new cases fail.
- [X] T005 Create the single internal redaction policy in `src/kuper/redaction.py` accepting the active credential iterable and the actual output context, implementing FR-001/FR-002 eligibility, ordered named markers, contextual re-creation checks, ascending private-use fallback and an explicit exhaustion result. Make `redaction_marker` and `redact_secret_value` in `src/kuper/gitlab_transport.py`, `redact_secret_text` and `_redact_config_text` in `src/kuper/gitlab_activity.py`, and the stream state in `src/kuper/cli.py` delegate to it without changing successful-marker output or public signatures. Apply verbatim: "Nonblank string only; never stringify other input or trim an eligible value for matching." and "First proposal that leaves no complete protected value in the output or relevant joins wins. Exhaustion is distinct from a successful no-op." On exhaustion, text helpers withhold the whole affected text (`""`); callers that need surrounding context must use the policy's explicit exhaustion result. Run T004 and the existing transport, activity and stream unit tests to green.

**Checkpoint**: One verified policy exists and no surface can fall back to an unchecked default marker.

## Phase 3: User Story 1 - Read terminal output without exposing a credential (Priority: P1)

**Goal**: Keep the configured token out of normal output, stream boundaries, exit text, tracebacks and transport diagnostics while preserving channel routing and exit semantics.

**Independent Test**: After Phase 2, exercise `_StreamRedactionState`, `_RedactingTextStream`, `_redacted_streams`, CLI diagnostics and the transport with synthetic tokens, recording sinks and offline subprocesses using simulated services and failures.

### Stream Matching Slice

- [X] T006 [US1] Add deterministic unit regressions in `tests/unit/test_stream_redaction.py` against `_StreamRedactionState`, `_RedactingTextStream` and `_redacted_streams` in `src/kuper/cli.py`, using recording sinks and an ordered emission log: absent, empty, whitespace-only and non-string secrets leave `sys.stdout` and `sys.stderr` as the original objects and do not wrap them; a valid secret absent from the input leaves text unchanged; repeated occurrences and one- and two-character tokens are matched exactly and case-sensitively; a token split over two writes on one channel is redacted; chunks split over more than two alternating stdout/stderr writes in both starting-channel orders, overlapping matches, and a completion followed by more text or another token in the same write never disclose the full token in either channel or in the emission sequence; a proper prefix at the end of one channel plus unrelated text on the other channel and later completion keeps the unrelated text on its own channel and redacts the completion; safe text stays on its original channel in channel order. Assert accepted text writes return the original input length.
- [X] T007 [US1] In `src/kuper/cli.py`, rework `_StreamRedactionState.write` and its tracking to retain bounded suffixes per destination and one bounded suffix for application emission order, inspect each next write against both relevant suffixes, resolve overlapping matches before forwarding any completion, verify each proposed emitted chunk and its joins against the active credential before advancing state, stream definitely safe text while retaining proper-prefix state, keep safe text on its original channel in channel order, redact a matched span or the still-unemitted portion when a safe prefix was already delivered, and return the original input length for accepted text writes. Apply verbatim: "Advance tracking only for accepted emission." and "First proposal that leaves no complete protected value in the output or relevant joins wins." Make T006 pass.

### Lifecycle Slice

- [X] T008 [US1] Add lifecycle and delegation unit regressions in `tests/unit/test_stream_redaction.py`: `writelines` with empty and non-empty items behaves as individual writes without inserted separators and empty writes add nothing and return zero; `flush` between chunks of a credential forwards safe text without resetting matching; an unmatched proper prefix is delivered exactly once on its original channel without a spurious marker; closing one guarded channel forwards `close` when supported, does not fail when `close` is absent and does not clear state needed by, or expose a later completion on, the other channel; context-manager exit delivers remaining safe unmatched text exactly once with no loss or duplication and restores the original `sys.stdout` and `sys.stderr`; a non-string write forwards the original object unchanged, preserves the underlying return value or `TypeError` without rendering the object, and an underlying rejection does not discard tracking for a later valid text write.
- [X] T009 [US1] In `src/kuper/cli.py`, implement the lifecycle in `_RedactingTextStream` and `_redacted_streams`: route `writelines` through individual writes without separators, forward `flush` without resetting matching context, make `close` seal only its own sink while preserving the other channel and emission-order state, finalize on context exit to deliver remaining safe unmatched text once and restore the original streams, forward `close` only when callable, and leave non-string delegation to the underlying stream without advancing text-matching state. Apply verbatim: "Flush preserves matching context; close seals one sink without losing the state needed by the other; context exit finishes the guard and restores streams." Make T008 pass.

### Diagnostics and Exit Slice

- [X] T010 [P] [US1] Add unit regressions in `tests/unit/test_cli_diagnostics.py` using monkeypatched `KuperService`, `sys.argv` and captured streams for `_display_status`, `_incomplete_footer`, `_gap_lines`, the no-safe-wording exits and `main()`'s `SystemExit` and exception routing in `src/kuper/cli.py`: status and footer wording that collides with a synthetic token chooses safe alternate wording preserving status, reason and next action; when no alternative wording is safe the CLI exits 1 without emitting the unsafe message; a string-valued `SystemExit` raised inside the guarded run is written once through the guarded stream including its terminating newline and exits with numeric status 1 without a duplicate interpreter message, while integer and `None` codes are preserved; an unexpected exception traceback is written through the guarded stream rather than pre-redacted outside it and exits 1; a token split across stdout/stderr diagnostics during `main()` is not disclosed; a valid secret absent from diagnostics leaves them unchanged and non-redactable secrets do not wrap streams.
- [X] T011 [P] [US1] Add offline subprocess regressions in `tests/e2e/test_trustworthy_reporting_offline.py` using the existing `_run_cli_script` pattern for S1.2 and S1.4-S1.7: startup, normal output, gap lines, service/transport errors and unexpected exceptions containing repeated synthetic tokens and one-/two-character tokens retain safe surrounding text and exit status; a credential split across alternating stdout/stderr multi-chunk writes is absent from both captured streams; a proper prefix on one channel plus unrelated output on the other channel and later completion keeps the output on each original channel; a text-valued `SystemExit` is printed once including its terminating newline with exit status 1 and no duplicate interpreter message; flush, close and context exit in a real subprocess lose or duplicate no pending text; with no eligible credential the CLI behaves as before. Report failing cases for T012 rather than weakening assertions.
- [X] T012 [US1] In `src/kuper/cli.py`, route post-configuration diagnostics through the guard and safe wording: status, footer and gap wording must verify the complete assembled message against the active credential and withhold the message while exiting 1 when no safe wording remains; handle a string-valued `SystemExit` code by writing its verified text once through the guarded stderr/stdout stream including a terminating newline and exiting 1 numerically, re-raise integer and `None` codes, route unexpected traceback text through the guarded stream instead of pre-redacting outside it, and keep startup, period, service, transport and report-success/failure outcomes unchanged. Keep the guard absent when there is no eligible credential. Make T010 and T011 pass.

### Transport Diagnostics Slice

- [X] T013 [US1] Add transport-facing regressions in `tests/unit/test_gitlab_transport.py` for `GitLabTransport._sanitize` and generated request/continuation diagnostics: messages containing the active credential (single, repeated, one-/two-character and marker-overlapping tokens) are sanitized through the shared policy with a safe marker; when named, contextual and private-use choices are exhausted the transport emits fixed credential-free wording preserving failure kind/status instead of the unchecked message or an unredacted replay; absent, blank and non-string tokens leave text unchanged; the token remains only in the `PRIVATE-TOKEN` header and existing request policy is unchanged. Drive exhaustion by injecting policy candidate sequences instead of occupying the whole private-use range.
- [X] T014 [US1] In `src/kuper/gitlab_transport.py`, route `_sanitize` and generated request/continuation diagnostics through the shared policy, prefer fixed safe wording that preserves status, reason and next action, and withhold unsafe text rather than using an unchecked marker; never retain raw exception or response text containing a credential; keep read-only requests, rate limits, origin checks and header-only token handling. Make T013 pass.

- [X] T015 [US1] Verify S1.1-S1.7 independently with `tests/unit/test_stream_redaction.py`, `tests/unit/test_cli_diagnostics.py`, `tests/unit/test_redaction_policy.py`, `tests/unit/test_gitlab_transport.py` and the CLI boundary cases in `tests/e2e/test_trustworthy_reporting_offline.py`; record synthetic-token outcomes, channel routing, exit status codes, safe wording and the guard-absence case in `specs/005-redaction-contract/verification.md` (SC-001).

## Phase 4: User Story 2 - Diagnose a rejected configuration safely (Priority: P1)

**Goal**: Recover every candidate credential spelling, keep rejected-configuration diagnostics useful only when safe, and preserve exit 1, zero requests and no artifacts.

**Independent Test**: After Phase 2 and the US1 verification, use temporary local configurations with synthetic tokens and injected parser failures while forbidding transport creation; verify recovery, safe position or positionless wording, suppression, exit status and absence of requests or reports.

### Candidate Recovery Slice

- [X] T016 [US2] Add deterministic unit regressions in `tests/unit/test_config_diagnostics.py` for `_config_secret_candidates`, `_decode_quoted_scalar`, `_raw_scalar_values`, `_raw_token_key_candidates`, `_raw_document_candidates` and `_redact_config_text` in `src/kuper/gitlab_activity.py`: recover token spellings from plain, single-quoted, double-quoted and escaped token keys and from plain, quoted, literal-block and folded-block values including doubled quotes, escaped punctuation and nonblank multiline portions; include both encoded and decoded forms; cover block and flow mappings, explicit keys, anchors/aliases, duplicate keys, and failures before and after the token is scanned; cover a broken or unterminated quoted scalar, decoding failure fallback, and missing or block-only inline values; unrelated quoted keys must not be mistaken for token keys; standalone block indicators (`|`, `>`, `|-`, `>-`, `|+`, `>+`) are never scalar candidates; when token association is unreliable after a parse failure, recoverable document scalars are also candidates; deduplicate and process longer candidates first with discovery-order ties. Run the file against the current source and confirm its new cases fail.
- [X] T017 [US2] In `src/kuper/gitlab_activity.py`, harden configuration candidate recovery: retain scanner tokens obtained before a failure, handle quoted-scalar decoding failures conservatively, include raw and decoded spellings and nonblank multiline components, fall back to recoverable document scalar candidates when token association is unreliable, deduplicate and order longer-first with discovery-order ties, never treat block indicators alone as scalars, and keep recovery separate from config validation. Apply verbatim: "Longer first, ties by discovery order; retain available scanner results on failure; ignore standalone block indicators." and "Does not become accepted configuration." Make T016 pass.

### Diagnostic Assembly Slice

- [X] T018 [P] [US2] Add unit regressions in `tests/unit/test_config_diagnostics.py` for controlled diagnostic assembly through `_safe_config_message`, `_with_position` and `KuperService.get_config` in `src/kuper/gitlab_activity.py`, injecting `yaml_module` parser failures where marks are absent or unusable: one-based line and column wording is used when safe; a mark whose position text collides with a candidate, or whose prefix or separator boundary reintroduces a candidate, falls back to a verified positionless variant; absent or unusable marks use positionless wording; parser exception text, excerpts and raw source never appear; preferred wording, prefix and separator collisions are checked against every active candidate; when no wording or substitution is safe the helper returns a suppressed result rather than an unchecked last substitution; missing token, blank or non-string token and a valid token with another invalid field keep the 003 action and exit behaviour.
- [X] T019 [P] [US2] Add offline subprocess regressions in `tests/e2e/test_trustworthy_reporting_offline.py` using the existing `_run_cli_script` and forbidden-transport pattern for S2.1-S2.4: rejected documents with plain, quoted and escaped token keys and plain, quoted, literal-block and folded-block values; broken quoted scalars and decoding fallback; block and flow mappings, explicit keys, anchors and duplicates; missing token, blank and non-string token values; a valid token with invalid `excludes` or `author_emails`; and candidates that overlap diagnostic wording or exhaust available wording. Assert exit status 1, no credential candidate or parser excerpt in stdout or stderr, zero GitLab requests through a forbidden transport, no report, temporary or announced artifact even with `--report`, and that ordinary diagnostics still identify the configuration problem when safe wording exists.
- [X] T020 [US2] In `src/kuper/gitlab_activity.py`, update `_safe_config_message`, `_with_position` and every `KuperService.get_config` failure path to build complete controlled diagnostics verified against all recovered source and decoded candidates, emit one-based line and column wording only when safe and otherwise a verified positionless variant, never include parser exception text or raw configuration material, and suppress the message when no wording stays safe while still exiting 1 (never `sys.exit(None)`); preserve the 003 exit, no-request and no-report behaviour for schema-invalid documents. Apply verbatim: "Check the complete emitted text before release. Never attach raw document text or parser excerpts. Suppression does not change the failure outcome." Make T018 and T019 pass.
- [X] T021 [US2] Verify S2.1-S2.4 independently with `tests/unit/test_config_diagnostics.py` and the rejected-configuration cases in `tests/e2e/test_trustworthy_reporting_offline.py`; record exit statuses, zero-request and zero-artifact evidence, candidate/parser-excerpt absence, position or positionless wording and diagnostic actionability in `specs/005-redaction-contract/verification.md` (SC-002).

## Phase 5: User Story 3 - Receive a safe report or no new artifact (Priority: P1)

**Goal**: Render every dynamic report value safely, verify the assembled and decoded document before staging, preserve the exact notice and refuse collisions without changing any destination.

**Independent Test**: After Phase 2, T020 and T023, generate local reports from synthetic results, inspect source and parsed rendered content offline with an isolated output directory, and verify refusal and cleanup with empty and pre-existing destinations.

### Field Rendering Slice

- [X] T022 [US3] Add unit regressions in `tests/unit/test_report_html_safety.py` for `KuperOutput.generate_report` in `src/kuper/gitlab_activity.py` using synthetic commits and dummy credentials: each dynamic field is redacted before escaping for its context and rendered literally, covering report title, repository name, branch, date, short SHA, message subject, commit URL, diff and detail fields, and every `report_meta` value including status, period, scope, gaps, detail summary and generation date; markup-like values (`<script>`, `&`, quotes) stay literal in rendered text while escaped in source; no credential appears in HTML source or in rendered text or `href` attributes; non-http(s) URLs still fall back to `#`; distinct commits whose display values become equal after redaction remain separate summary entries; coverage status, verified-zero and incomplete semantics from 001-004 are unchanged. Run the file against the current source and confirm its new cases fail.
- [X] T023 [US3] In `src/kuper/gitlab_activity.py`, adjust `KuperOutput.generate_report` only where T022 exposes gaps so every dynamic value is redacted through the shared policy before escaping for its context, including report metadata and optional detail, while preserving raw row identity, safe link validation and 001-004 coverage semantics. Make T022 pass.

### Verification and Refusal Slice

- [X] T024 [P] [US3] Add unit regressions in `tests/unit/test_report_html_safety.py` for assembled-report verification and publication: decode the completed HTML with the standard-library `html.parser` with entity handling and check both source and rendered text and attribute values including `href`; detect a credential remaining in required markup or the fixed notice and one re-created only after escaping or document assembly, such as across slot boundaries or entities; on any conflict the refusal raises `KuperReportError` without editing template content, creates no final or temporary file in the output directory, leaves a pre-existing destination byte-for-byte unchanged and keeps the notice unchanged; a successful report still stages atomically and returns its path only after publication; template read and write failures surface credential-free failure wording or suppression. Run the file against the current source and confirm its new cases fail.
- [X] T025 [P] [US3] Add offline subprocess regressions in `tests/e2e/test_trustworthy_reporting_offline.py` for S3.2 and S3.3: generate reports for verified-match, verified-zero and incomplete results from synthetic fixtures; parse the saved HTML offline and assert the FR-010 Polish notice matches character-for-character directly below the `<h1>` title without expanding any section, remains distinct from the author's reporting note and that no commit is classified as creative work; keep 001-004 coverage, status and exit expectations; then drive a required-markup or fixed-notice collision and an escaping or assembly-only re-creation with both an empty output directory and a pre-existing destination: exit nonzero, print only credential-free failure indication when safe wording exists and suppress unsafe text when none is safe, print no `Report generated:` success path, create no final or temporary report file and leave the pre-existing destination unchanged.
- [X] T026 [US3] In `src/kuper/gitlab_activity.py` and `src/kuper/cli.py`, verify the completed HTML source and decoded rendered values (text and attributes, with entity handling) in `generate_report` before opening a destination or temporary file; on any remaining protected value in required markup, the fixed notice or an escaped/assembled field, refuse with safe `KuperReportError` wording without altering template content, keep the destination and directory untouched and retain atomic publication on success; make the CLI report-failure path exit nonzero with credential-free wording and no success announcement, redacting or withholding unsafe template-read or `OSError` wording. Apply verbatim: "Construct in memory. Verify before filesystem staging. On conflict discard candidate and leave destination untouched; on success retain atomic publication." Make T024 and T025 pass.
- [X] T027 [US3] Verify S3.1-S3.3 independently with `tests/unit/test_report_html_safety.py` and the report cases in `tests/e2e/test_trustworthy_reporting_offline.py`; record rendered-field redaction, distinct-row parity, exact notice placement, refusal with no announcement or artifact and unchanged pre-existing destination in `specs/005-redaction-contract/verification.md` (SC-003).

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T028 [P] Update `README.md` to state the redaction contract: exact nonblank token matching across terminal, transport, rejected-configuration diagnostics and HTML reports, deterministic markers with explicit exhaustion and withholding, report refusal that preserves existing destinations, and unchanged 001-004 collection, coverage, request policy and notice. Use `specs/005-redaction-contract/contracts/redaction.md` as the source and make no live-instance or acceptance claims.
- [X] T029 [P] Rerun branch measurement with the provisioned coverage tooling over the final offline suite including subprocess children, assert child participation, and add the final in-scope branch-to-test mapping to `specs/005-redaction-contract/verification.md`: every branch inventoried in T003 has a passing offline regression named by test, or a documented removal with verified replacement behaviour; keep coverage data in scratch and record zero live runs and unchanged `live_e2e` tests (FR-011, SC-004).
- [X] T030 Run the full offline suite using the exact command in `specs/005-redaction-contract/quickstart.md` and the configured Black, isort, pylint and mypy gates from `pyproject.toml`, using the project's recorded check commands in `specs/004-gitlab-compatibility/verification.md`, with mypy and coverage output under a fresh scratch directory. Record exact commands, counts and results in `specs/005-redaction-contract/verification.md`; report any unavailable gate or failure as not passed rather than waiving it (constitution II, quickstart review gate).
- [X] T031 Confirm `git diff --check`, intended file set, and no credentials, scratch files, coverage data or generated reports in the checkout; verify `tests/e2e/test_kuper_e2e.py` `live_e2e` tests are unchanged and were not run; reconcile SC-001 to SC-004 and the 001-004 contracts against recorded evidence in `specs/005-redaction-contract/verification.md`; record live validation as not requested and unverified, and do not commit.

---

## Dependencies & Execution Order

### Phase Dependencies

- Setup starts immediately; the shared-policy foundation follows the measured inventory and blocks all three stories. All three stories are P1; US2 follows US1 so the shared CLI boundary is stable, and US3 follows US2 because refusal wording uses the verified message helper and its boundary tests extend the same offline E2E file.

### Dependency Graph

`T001 -> T002 -> T003 -> T004 -> T005 -> T006 -> T007 -> T008 -> T009 -> {T010,T011} -> T012 -> T013 -> T014 -> T015 -> T016 -> T017 -> {T018,T019} -> T020 -> T021 -> T022 -> T023 -> {T024,T025} -> T026 -> T027 -> {T028,T029} -> T030 -> T031`.

A brace group means every member shares the incoming prerequisites, may start together and must finish before the next task.

### User Story Dependencies

| Story | Starts after | Independent verification | Acceptance and outcome |
| --- | --- | --- | --- |
| US1 | T005 | T015 | S1.1-S1.7: terminal, stream, exit and transport protection, SC-001 |
| US2 | T015 | T021 | S2.1-S2.4: recovery, safe position wording, suppression, no requests or artifacts, SC-002 |
| US3 | T021 | T027 | S3.1-S3.3: rendered safety, exact notice, refusal without artifacts, SC-003 |
| Cross-cutting | T027 | T029-T031 | FR-011 and SC-004: branch mapping, full offline suite, lint/type gates, unchanged `live_e2e`, 001-004 regressions |

### Within Each User Story

Finish each focused red-to-green slice before proceeding to the next. Test tasks write only the named test files; implementation tasks change only the named source files unless a task explicitly says otherwise. Do not autoformat or update unrelated fixtures during verification commands.

### Parallel Opportunities

- US1 diagnostics slice, after T009: T010 writes `tests/unit/test_cli_diagnostics.py` while T011 writes `tests/e2e/test_trustworthy_reporting_offline.py`; both feed T012.
- US2 diagnostic slice, after T017: T018 writes `tests/unit/test_config_diagnostics.py` while T019 writes `tests/e2e/test_trustworthy_reporting_offline.py`; both feed T020.
- US3 refusal slice, after T023: T024 writes `tests/unit/test_report_html_safety.py` while T025 writes `tests/e2e/test_trustworthy_reporting_offline.py`; both feed T026.
- Polish, after T027: T028 writes `README.md` while T029 writes `specs/005-redaction-contract/verification.md`; T030 then T031 update only the verification record and run read-only checks.

## Parallel Example: User Story 1

```bash
# After T009, launch the two disjoint diagnostic test files together:
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit/test_cli_diagnostics.py
# In another shell:
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k 'subprocess and redact'
```

## Parallel Example: User Story 2

```bash
# After T017, write the unit and subprocess diagnostic regressions concurrently:
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit/test_config_diagnostics.py
# In another shell:
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k 'config'
```

## Parallel Example: User Story 3

```bash
# After T023, write the unit verification and subprocess report regressions concurrently:
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit/test_report_html_safety.py
# In another shell:
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k 'report'
```

## Implementation Strategy

### MVP First (User Story 1)

Complete Setup, Foundation and US1, then pass T015 and the offline regression on that slice. This is the smallest end-to-end increment that protects terminal and transport output in every channel and leave 001-004 result semantics unchanged. It is not a completed 005 release because the three stories are all P1 and FR-011 requires the configuration and report regressions.

### Incremental Delivery

Add US2 and pass T021, then add US3 and pass T027. Finish T028-T031 before review or any completion claim. Unavailable coverage, lint or type gates are recorded as blockers and do not pass; no live test is added, changed or run.

### Parallel Team Strategy

Use one owner for the shared policy and production files, and split only the disjoint test pairs named in Parallel Opportunities. Merge the failing diagnostics tests before changing the shared `src/kuper/cli.py` or `src/kuper/gitlab_activity.py` implementations, then run the paired checks together after the change.

## Notes

- `[P]` tasks are different files with no dependency; the named pairs above are the only parallel edit lanes.
- The quoted constraints are copied from [data-model.md](data-model.md).
- No task checkbox is complete at generation time; the planning baseline and earlier feature records are not evidence for this feature.
- Check `specs/005-redaction-contract/verification.md` for recorded commands, results and branch-to-test mapping as tasks complete.


## Phase 7: Convergence

- [X] T032 CRITICAL: Handle YAML construction failures including oversized numeric scalars in `src/kuper/gitlab_activity.py` with controlled, actionable candidate-safe diagnostics and exit 1; add real CLI subprocess regressions for colliding credentials, no traceback, no network requests and no report artifacts per Constitution III and FR-007 (contradicts)


## Phase 8: Convergence

- [X] T033 CRITICAL: Sanitize complete transport exception diagnostics in `src/kuper/gitlab_transport.py`, including fixed status wording, context, pagination, origin, JSON and HTTP errors, while preserving error kinds and actionable meaning; prevent exception chaining from exposing raw credentials in interpreter-rendered tracebacks. Add offline direct-transport and subprocess regressions for credentials colliding with fixed wording and context, repeated/short tokens, alternate error paths and marker exhaustion per Constitution III, FR-003 and T013-T014 (contradicts)


## Phase 9: Convergence

- [X] T034 CRITICAL: Address interpreter-rendered direct-transport tracebacks exposing credentials in source lines or traceback scaffolding after T033; define and implement a safe supported boundary and add real subprocess regressions checking complete stderr using environment-provided synthetic credentials colliding with context, exception names and traceback wording per Constitution III and T033 (contradicts)
- [X] T035 Preserve actionable transport failure reasons when credentials collide with diagnostic wording, including unusable retry delay and terminal reason, by preferring verified alternate descriptions before redaction; add offline regressions proving the reason and error kind remain meaningful without revealing the credential per FR-003 and T014 (partial)


## Phase 10: Convergence

- [X] T036 CRITICAL: Catch YAML construction and recursion failures such as `RecursionError` from deeply nested configuration documents in `KuperService.get_config`, emit only controlled, candidate-safe diagnostics without parser exception text or a raw traceback, preserve exit 1 with zero requests and no report artifacts, and add real CLI subprocess regressions including a configured token equal to the parser exception wording per Constitution III and FR-007 (contradicts)
- [X] T037 CRITICAL: Verify the complete direct-transport stderr payload including its terminating newline and emission context against the active credential in `GitLabTransport.protected_tracebacks` before writing, preferring a verified safe summary or withholding when the sanitized summary plus newline would recreate the token; add real subprocess regressions with an environment-provided token equal to the summary-plus-newline boundary and other boundary joins per Constitution III, FR-002, FR-003 and the Direct transport boundary contract (contradicts)
- [X] T038 Evaluate replacement-marker eligibility for stream remainders against the retained per-channel and emission-order tail contexts before forwarding or withholding, so when a marker such as `[REDACTED]` would recreate the token with an already-delivered proper prefix the next eligible marker is chosen and safe trailing text stays on its original channel instead of dropping the whole write; add offline unit and subprocess regressions for tokens overlapping `***` or named markers at a boundary (for example `*[` split as `*` then `*[x`) per S1.3-S1.5, FR-002 and FR-004 (contradicts)
- [X] T039 Stop chaining report read and write failures from raw `OSError` or `UnicodeError` causes in `KuperOutput.generate_report` so interpreter-rendered direct-caller tracebacks cannot expose credential-bearing cause text while the `KuperReportError` message stays credential-free; add offline regressions comparing the complete formatted exception for template-read and write/temp failures per FR-009 (partial)


## Phase 11: Convergence

- [X] T040 CRITICAL: Make `GitLabTransport.protected_tracebacks` report any escaping `Exception` from the guarded transport call, not only `GitLabTransportError`, through a credential-safe stderr summary and exit 1 instead of letting the interpreter render a traceback (for example an unexpected client or response-decoder `RuntimeError` carrying the token); add real subprocess regressions passing the token through the environment and asserting complete stderr contains no token or traceback per Constitution III, FR-003 and the Direct transport boundary contract (partial)
- [X] T041 CRITICAL: Verify guarded direct-transport stderr payloads against emission context shared across all `GitLabTransport` instances (or otherwise across every earlier guarded emission on that stderr stream), so a credential split between newline-terminated payloads from two transports in one process is rejected or withheld rather than disclosed in the combined stderr; add a subprocess regression with two transport instances and an environment-provided token spanning their emission join per Constitution III, FR-004 and the Direct transport boundary contract (partial)
