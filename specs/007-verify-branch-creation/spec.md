# Feature Specification: Verify Branch-Creation Pushes

**Feature Branch**: Unassigned

**Created**: 2026-12-25

**Status**: Implemented / frozen

**Amendment**: Amended by [`009-squash-fallback-and-branch-limit`](../009-squash-fallback-and-branch-limit/spec.md), which raises the branch-creation verified commit-count ceiling from 20 to 30 while leaving the remaining 007 requirements intact. This frozen specification records the original 20-commit ceiling.

**Input**: Verify the commits introduced by a GitLab Activity branch-creation push with a null or all-zero previous commit, using its declared integer commit count and bounded ancestry evidence. Preserve existing reporting rules and disclose unverified coverage rather than guessing.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Report work pushed with a new branch (Priority: P1)

As a developer preparing an activity report, I want my qualifying commits from the push that created a branch to appear on the date I pushed them, without counting older work simply because the new branch contains it.

**Why this priority**: Creating a branch and pushing work in the same action should not leave that work missing from a report.

**Independent Test**: Use simulated Activity events, commit evidence, and classification results with an independently enumerated set of qualifying commits. Compare the rows, timestamps, coverage, and evidence requested with the expected results.

**Acceptance Scenarios**:

1. **A1 - Zero added. Given** an otherwise valid branch creation with a null or all-zero previous commit, integer count 0, and a tip already present in repository history, **when** the creation is the only push in the report, **then** the result is verified zero with no gap or commit, range, or classification read for that event.
2. **A2 - Exact bounds. Given** otherwise valid branch creations with declared counts of 1, 3, and 20 in separate fixtures, each with a longer linear ancestry and with both allowed previous-commit forms represented, **when** the events are evaluated, **then** each candidate set consists of exactly the declared number of full, verified commit objects starting at its recorded tip. The next older commit is neither consulted nor credited. The report remains complete even if the current branch was moved or deleted or ordinary range support is unavailable; no range probe, branch-history lookup, or current-ref lookup is made for the creation.
3. **A3 - Eligibility and time. Given** a fully verified creation chain with an eligible original commit, an original by a different author, and commits identified as generated merge or squash results by existing commit-scoped evidence (including a result found on a later page), **when** the report runs, **then** only the eligible original is reported. Its date comes from the creation's Activity timestamp in UTC, not the commit or merge request dates. If another qualifying push contains the same full ID, the report shows one row dated by the earliest qualifying observed in-period push; a different full ID sharing its displayed short ID remains separate.
4. **A4 - Root boundary. Given** a verified chain whose final required object is a root with an explicit empty parent list, **when** the declared count is met at that root, **then** the root remains eligible and no further object is required. If the count instead requires another object beyond that root, the result records `unverified branch creation` and credits no commit from the event.
5. **A5 - Scope isolation. Given** an excluded project, an out-of-period creation, and non-creation controls (ordinary update, equal tips, deletion, and a rewrite with a null base but no creation signal), plus a creation with the previous-commit field omitted or malformed, **when** the report runs, **then** the new verification is not used for any of them and their baseline outcomes are unchanged. Existing missing or invalid pushed-tip handling is unchanged: a null or all-zero previous commit alone does not establish a verifiable creation.

### User Story 2 - See when branch-creation coverage cannot be verified (Priority: P1)

As a developer reviewing my report, I want it to distinguish an unverified push from a push that contributed nothing, while retaining work verified through other pushes.

**Why this priority**: An incomplete report must not imply that missing work did not happen.

**Independent Test**: Use separate simulated failure fixtures, first with the creation alone and then alongside an independently verified push. Check the report rows, scope, coverage, exit status, and that the report did not request substitute membership evidence.

**Acceptance Scenarios**:

1. **B1 - Unsupported count. Given** an otherwise valid creation with its count omitted or set to null, a negative integer, a boolean, a numeric string, a decimal number (including `1.0`), or an integer above 20, **when** it is evaluated, **then** it records `unverified branch creation` without requesting commit objects or classification for that event.
2. **B2 - Invalid commit evidence. Given** a positive in-cap count but a required object cannot be read, is incomplete or malformed, does not match the requested full ID, lacks required author or parent metadata, has an invalid parent identifier, or repeats an identifier already seen in the walk, **when** verification reaches the failure, **then** it records `unverified branch creation` and credits nothing from that event, even if an earlier object was eligible. No classification or substitute membership search is made for the failed creation.
3. **B3 - Multiple parents. Given** a multi-parent object at the tip, in the middle, or at the last required position (including a count of 1), **when** verifying the creation, **then** it records `unverified branch creation`, credits neither that object nor any other from that push, and follows no alternative parent. A merge found only beyond the declared boundary is not examined and does not invalidate the creation.
4. **B4 - Preserve verified rows and disclose the gap. Given** a failed creation and an independently verified push, **when** terminal and requested HTML output are produced, **then** both retain the independently verified row, agree on the affected scope and `unverified branch creation` gap, and show incomplete coverage with exit 1. This also applies if the verified push contains one of the failed creation's candidates: the row remains, dated by verified evidence only. If there are no independently verified rows, the report is still incomplete and does not show the verified-zero message.
5. **B5 - Classification remains separate. Given** a verified creation chain whose required commit-scoped classification is unavailable or malformed for one candidate, **when** reporting, **then** existing classification-gap handling applies; that candidate is not reported as eligible, unrelated independently verified rows remain, and the report is not complete. Merge requests cannot supply missing creation membership or add other commits to the candidate set.
6. **B6 - Safe limits and diagnostics. Given** simulated reads that approach the existing rate ceiling or trigger a terminal throttle, **when** the bounded walk runs, **then** collection obeys the existing request and retry policy. A terminal stop during the required walk leaves that creation unverified, preserves the existing request-limit outcome, and makes no further reads. Given a failed object response containing a dummy credential and markup, or a gap scope with markup-like text, the report omits the response payload and protects credentials; any displayed scope is rendered as literal text in HTML.

### Edge Cases

- Integer 0 is evidence of no additions, not an instruction to fetch the tip. Integer 20 is inclusive; 21 is not supported. An integer-valued decimal and booleans are not integer counts.
- A root is valid only if no additional walk step is required. The parent structure of the final required object is still verified, even though its parent object is outside the walk.
- A failed creation has no partial membership result; verified sightings of the same commit from other pushes are unaffected.
- A branch name reused after the event does not change the recorded tip or expand the verification scope.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 - Eligible event**: KUPer MUST apply this rule only to an otherwise eligible in-period GitLab Activity push identified as a branch creation (`created`), with an explicitly null previous commit or a full all-zero previous identifier, and a valid full nonzero pushed-tip identifier. A missing base alone MUST NOT qualify another push type. Existing discovery, exclusions, deletion precedence, tip validation, and other push handling MUST remain unchanged.
- **FR-002 - Declared count**: KUPer MUST accept integer 0 as verified no additions without reading commit evidence or classification for that event. A positive integer from 1 through 20 MUST be corroborated by the bounded walk. Missing, null, negative, non-integer (including booleans, numeric strings, and decimals), and over-cap counts MUST leave an `unverified branch creation` gap without starting a walk.
- **FR-003 - Verify exactly the declared span**: KUPer MUST start at the pushed tip recorded in the event and follow only each verified object's sole parent when another object is required. For each of the declared number of positions, KUPer MUST verify a full commit object with the matching full nonzero identifier, required reporting and authorship metadata, and explicit valid parent information. Every object in the span MUST have exactly one valid parent, except that an explicit zero-parent root is allowed at the final position. A multi-parent object at any required position, a premature root, a repeated object identifier, or unavailable, mismatched, or malformed required evidence MUST invalidate the whole event's membership. KUPer MUST NOT inspect the next older object once the declared span has been verified.
- **FR-004 - Qualify and date commits**: Only after the entire span is verified, KUPer MUST apply the existing authorship, commit-scoped merge/squash classification, and merge-commit exclusion rules. The count bounds candidate membership before filtering and does not guarantee that many report rows. Classification failures retain their existing gap behavior. Each qualifying occurrence MUST use the creation push timestamp in UTC and participate in the existing earliest-qualifying-push and full-ID deduplication rules.
- **FR-005 - Report incomplete coverage**: When this rule cannot verify membership, KUPer MUST record a scoped `push evidence / unverified branch creation` gap and credit no commit from that event. The existing reporting contract MUST keep independently verified rows, show incomplete coverage in the terminal and any produced HTML, return exit 1 for an incomplete result, and never describe that result as verified zero. Diagnostics MUST use safe descriptions without raw response payloads, and new scope and diagnostic values MUST follow existing credential and HTML protections.
- **FR-006 - Do not substitute evidence**: A branch creation under this rule MUST NOT trigger a synthetic range probe, a range read, a current-ref lookup, a full branch or project history scan, or a merge-request search to infer membership. Only the event and its bounded commit evidence establish membership; existing commit-scoped classification may be applied to verified candidates, not used to recover failed membership.
- **FR-007 - Preserve operational limits**: All required evidence reads MUST be read-only and use the existing shared request-rate, retry, and terminal-stop policy. A terminal stop during required ancestry verification MUST leave the affected creation unverified under FR-005 and preserve the existing request-limit diagnostic; no further reads may follow the stop.

### Key Entities *(include if feature involves data)*

- **Branch-creation push**: The observed event's project, branch, creation signal, previous commit, pushed tip, declared commit count, and Activity timestamp.
- **Bounded commit evidence**: The ordered sequence of verified commit objects needed to corroborate a positive count, before contribution filtering.
- **Coverage gap**: An event-scoped explanation that membership could not be verified and did not add evidence to the report.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In all valid creation fixtures, including counts 0, 1, and 20, reports contain 100% of the independently expected eligible rows, with the expected push-based dates and zero extra or duplicate rows.
- **SC-002**: In 100% of unverified creation fixtures, reports disclose the scoped gap, credit zero rows from the failed event, preserve all independently verified rows, and never present the result as complete or verified zero.
- **SC-003**: Across the simulated fixtures, no creation examines more commit objects than its accepted count or 20 in total; zero-count and rejected-count events examine none. There are zero substitute membership lookups and zero breaches of the established request limits.
- **SC-004**: In a review of one verified report and one incomplete report, the reviewer correctly distinguishes the two and identifies the affected project and branch in the incomplete case on the first attempt, without consulting collection logs.

## Assumptions

- The baseline consists of the [001 CLI and report contract](../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML contract](../002-html-commit-report/contracts/cli.md), [004 GitLab read and result contract](../004-gitlab-compatibility/contracts/gitlab-compatibility.md), and [005 redaction contract](../005-redaction-contract/contracts/redaction.md). These govern existing report scope, authorship, dates, classification, request limits, status, outputs, and redaction. This feature changes only the handling of an eligible creation from an unconditional unverified gap to a verified zero, a corroborated span, or a scoped gap. It explicitly extends the baseline set of permitted reads to obtain individual full commit objects for that bounded verification, not to discover other history.
- The 20-object cap applies to the required ancestry positions for one creation; it does not replace the shared request policy or change how reads, retries, or classification are charged under that policy.
- CLI flags, configuration, notice text, rendering, ordinary updates, deletion and equal-tip handling, and unrelated evidence recovery are out of scope. Verification uses deterministic simulated evidence; live validation is not part of this specification.
