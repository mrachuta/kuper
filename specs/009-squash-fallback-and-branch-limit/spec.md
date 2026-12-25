# Feature Specification: Squash/Merge Fallback and Expanded Branch-Creation Limit

**Feature Branch**: Unassigned

**Created**: 2026-12-25

**Status**: Draft

**Input**: Increase verifiable branch-creation pushes from 20 to 30 commits, and close the false-positive gap where generated squash/merge commits of third-party work have no association in the commit-scoped merge-request list but are still credited as authored contributions.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Exclude generated squash/merge commits that GitLab does not associate with the merge request (Priority: P1)

As a developer preparing an authorship report, I want a generated squash or merge commit that carries my author identity but only wraps other people's work to be excluded when the commit message points at the merge request that produced it, so my report does not claim third-party code as my own work.

**Why this priority**: Counting third-party work as the developer's own is the most damaging accuracy failure for KUP reporting. GitLab's commit-scoped merge-requests list can be empty for these generated commits, so without this fallback they are falsely credited.

**Independent Test**: Use simulated commit evidence whose commit-scoped merge-request list is an empty successful list, commit messages that do and do not contain GitLab's default merge/squash reference, and simulated single merge-request lookups for those references. Compare the rows, coverage gaps, and requested reads with the independently expected classifications.

**Acceptance Scenarios**:

1. **S1 — Squash fallback match. Given** an eligible non-merge commit authored by the developer whose commit-scoped merge-request list succeeded as empty, whose full message contains `See merge request group/sub/project!42`, and whose looked-up merge request is a valid object with `merge_commit_sha` null and `squash_commit_sha` equal to the commit's full identifier, **when** the report runs, **then** the commit is excluded as a generated squash commit, no coverage gap is recorded for it, and the report can be complete.
2. **S2 — Case-insensitive merge match. Given** the same starting conditions but the valid merge-request object carries `merge_commit_sha` equal to the commit's full identifier in uppercase hex and the message references the merge request, **when** the report runs, **then** the commit is excluded as a generated merge result with no gap.
3. **S3 — Valid lookup without a match. Given** the same starting conditions and a valid merge-request object where both `merge_commit_sha` and `squash_commit_sha` are present but neither equals the commit's full identifier (including one null and one different valid identifier), **when** the report runs, **then** the merge-request reference alone does not exclude the commit and it is treated as a normal eligible commit.
4. **S4 — No reference and no extra lookup. Given** an eligible non-merge commit with an empty commit-scoped merge-request list whose message contains no matching GitLab merge-request reference (including text that only resembles one), **when** the report runs, **then** the commit is treated as a normal eligible commit and no single merge-request lookup is requested.
5. **S5 — Trigger isolation. Given** a commit whose commit-scoped merge-request list is non-empty, or whose commit-scoped merge-request list failed or was malformed, or a commit with two or more parents, **when** the report runs, **then** the fallback is not triggered and existing classification, exclusion, and gap behavior is unchanged.
6. **S6 — Encoded path and repeated references. Given** references to a merge request in a nested namespace and two commits in the same run whose messages reference the same merge request, **when** the report runs, **then** the lookup requests the URL-encoded project path and merge-request number once, the cached result is reused for the second commit, and no second request is started.

---

### User Story 2 - Fail closed when fallback evidence cannot be verified (Priority: P1)

As a developer reviewing my report, I want an inconclusive merge-request lookup for a referenced merge request to make the report incomplete instead of silently counting or silently dropping the commit, while keeping my independently verified work.

**Why this priority**: An unverifiable classification must never be presented as an ordinary verified result, and the report must not guess whether the commit was generated.

**Independent Test**: Use simulated lookups that fail at transport, response-shape, or field-validation stages, alone and alongside an independently verified push. Compare coverage gaps, rows, exit status, and terminal versus HTML output.

**Acceptance Scenarios**:

1. **A1 — Lookup failure fails closed. Given** an otherwise eligible commit with an empty successful commit-scoped merge-request list and a matching merge-request reference whose single merge-request lookup fails due to an HTTP error, a network or decode error, a non-object response, a missing `merge_commit_sha` or `squash_commit_sha` key, or a blank, abbreviated, non-hex, or wrong-type value for either field, **when** the report runs, **then** the occurrence is not credited, a commit-classification coverage gap identifies the affected project, push branch, and commit, the report is incomplete and exits 1, and the commit is neither reported as a normal commit nor silently dropped as generated.
2. **A2 — Preserve verified rows and parity. Given** a failed fallback lookup and an independently verified qualifying push, **when** terminal and requested HTML output are produced, **then** both retain the independently verified row, agree on the affected scope and gap, and show incomplete coverage with exit 1; if no independently verified rows exist, the report is still incomplete and never shows the verified-zero message.
3. **A3 — Terminal throttle. Given** the fallback lookup encounters a terminal throttle decision under the existing retry policy, **when** collection reaches that outcome, **then** the existing request-limit outcome is recorded, no further reads are started, and the affected commit is not credited and the report is incomplete.
4. **A4 — Cached failure. Given** two commits in the same run that reference the same merge request and the run's single lookup for it fails, **when** the second commit is evaluated, **then** it records the same gap without starting another lookup and remains uncredited.
5. **A5 — Safe diagnostics. Given** a failed lookup response containing a dummy credential and markup, **when** the gap is reported in terminal and HTML, **then** the response payload and credential do not appear, and scope text is rendered safely as literal text.

---

### User Story 3 - Verify branch-creation pushes up to 30 commits (Priority: P2)

As a developer who creates a branch with a larger batch of new work, I want that push verified instead of being reported as unverifiable solely because it exceeds 20 commits, while keeping the same verification guarantees.

**Why this priority**: It restores coverage for legitimate larger branch creations without weakening accuracy; the existing 20-commit ceiling was a conservative bound, not a correctness rule.

**Independent Test**: Use simulated branch-creation pushes with declared counts 20, 21, 30, and 31 and longer linear ancestry. Compare rows, gaps, and the number of commit objects inspected with the expected results.

**Acceptance Scenarios**:

1. **B1 — Extended bounds. Given** otherwise valid branch-creation pushes with declared counts 20, 21, and 30 in separate fixtures, **when** they are evaluated, **then** each is verified with exactly the declared number of commit objects and its eligible original commits are reported with the creation push timestamp, with no gap.
2. **B2 — Ceiling enforced. Given** an otherwise valid branch-creation push with declared count 31, **when** it is evaluated, **then** an `unverified branch creation` gap is recorded, no commit object is read for that event, and no commit from it is credited.
3. **B3 — Existing invariants preserved. Given** a creation with count within 1–30 whose walk hits an unreadable or malformed object, a mismatched or repeated identifier, a multi-parent object at any required position, a premature root, an invalid parent identifier, or a walk that otherwise cannot complete, **when** verification reaches that failure, **then** it records `unverified branch creation` and credits nothing from that event.
4. **B4 — Zero count unchanged. Given** a valid creation with integer count 0, **when** it is evaluated, **then** it remains verified zero with no gap, commit read, or classification read for that event.

---

### Edge Cases

- Declared counts: 0 is verified zero; 1 and 30 are inclusive bounds; 31 is rejected; missing, null, negative, boolean, decimal (including `1.0`), and string counts are rejected with no commit read.
- A merge commit at the 30th required position invalidates the whole creation; a merge just beyond the 30th position is never examined.
- A merge-request reference split across lines of the full commit message is still recognized; a reference embedded in unrelated prose is not. Text matching the wording but carrying an empty path, whitespace inside the path, no `!`, or a non-numeric or zero merge-request number is not a matching reference.
- A message may contain several matching references; KUPer verifies at most the first five distinct references in message order and stops once a valid lookup matches the commit's full identifier. The commit is excluded on that match; a failure before any match fails closed; valid lookups that do not match do not by themselves exclude it; references after the fifth or after a match are not verified.
- A merge request URL-encoding includes nested group paths and characters that require escaping; the request must target the same origin and configured API base, and any redirect must not be followed.
- A commit with a reference but with a non-empty or failed commit-scoped merge-request list never reaches the fallback, even if the referenced merge request would match.
- The merge-request number in a message is normalized as a positive decimal number; leading zeros in the message reference do not create a distinct merge request from the same number.
- Report dates and deduplication are unaffected by the fallback; excluding a commit as generated leaves other occurrences under existing rules unchanged.
- A local `git merge --squash` without a merge request, or a squash commit whose message was manually edited to remove the reference, has no association the API or message can reveal and remains undetectable.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 — Branch-creation count window**: KUPer MUST accept integer branch-creation `commit_count` values from 1 through 30 inclusive for bounded ancestry verification, replacing the previous maximum of 20. It MUST retain integer 0 as verified no additions without reading commit evidence or classification. Any count that is missing, null, negative, non-integer (including booleans, decimal numbers such as `1.0`, and numeric strings), or greater than 30 MUST produce a scoped `unverified branch creation` gap without starting a walk and MUST credit zero commits from that event.
- **FR-002 — Preserved creation invariants**: For counts 1 through 30, KUPer MUST retain all existing branch-creation verification rules: strictly valid `created` action, `commit_from` present and null or all-zero 40-hex, valid non-zero 40-hex `commit_to`, a single-parent chain walk of exactly the declared length using individual commit objects with statistics disabled, root (`parent_ids == []`) allowed only at the final required position, no repeated identifiers, valid `author_email` containing `@`, strict parent-list validation, and no reads beyond the final required position. Any walk failure, mismatch, or multi-parent object inside the chain MUST produce `unverified branch creation` and credit no commit from the event.
- **FR-003 — Fallback trigger**: KUPer MUST apply the message-based merge/squash fallback only to a commit that has matched an accepted developer `author_email`, is not a merge commit (fewer than two parents), and whose commit-scoped merge-request list request succeeded with an empty list. Non-author commits, merge commits, commits with a non-empty merge-request list, and commits whose merge-request list failed or was malformed MUST NOT trigger the fallback and MUST retain existing behavior.
- **FR-004 — Reference recognition**: For a triggering commit, KUPer MUST inspect the commit's full decoded string `message` for GitLab's default merge/squash merge-request reference format `See merge request <path_with_namespace>!<iid>`, where `<path_with_namespace>` is a non-empty project path without whitespace and `<iid>` is a positive decimal merge-request number. A message with no matching reference MUST be treated as a normal non-generated commit with no additional request. Matching is literal and case-sensitive on the fixed wording; a reference's numeric part is compared numerically so leading zeros do not denote a different merge request.
- **FR-005 — Merge-request lookup**: For each of the first up to five distinct referenced merge requests in message order (stopping at the first valid matching lookup), KUPer MUST issue at most one same-origin read-only GET to `/projects/<url-encoded-path>/merge_requests/<iid>` under the configured API base, subject to the existing shared three-starts-per-second request limit, `Retry-After` and terminal-throttling stop policy, same-origin and no-cross-origin-redirect transport rules, validated pagination rules where applicable, and per-run caching. A valid or failed lookup result MUST be cached per distinct project path and merge-request number for the remainder of the run, and cached results MUST NOT start new requests.
- **FR-006 — Strict lookup schema validation**: The looked-up response MUST be a single object that contains both `merge_commit_sha` and `squash_commit_sha`. Each field MUST be either null or a full 40-character hexadecimal identifier (case-insensitive). Missing keys, blank values, abbreviated identifiers, non-hex values, non-string types, or a non-object response MUST fail validation; no missing key may be treated as null.
- **FR-007 — Fallback outcomes**: For a valid lookup, if either `merge_commit_sha` or `squash_commit_sha` equals the commit's full identifier (case-insensitive), KUPer MUST exclude that commit occurrence as a generated merge/squash commit with no coverage gap. If the lookup is valid and neither field matches, KUPer MUST treat the commit as a normal commit regardless of the message reference. If any referenced merge-request lookup fails validation or cannot be completed (HTTP error, network or decode error, non-object response, missing or invalid required field), KUPer MUST fail closed: it MUST NOT credit that occurrence, MUST record a commit-classification coverage gap scoped to the affected project and push with the commit identified, and MUST mark the report incomplete with exit 1. When a message contains several references, KUPer MUST verify at most the first five distinct references in message order, MUST stop at the first valid lookup that matches the commit's full identifier, MUST exclude the commit on that match, MUST fail closed if a verified lookup fails before any match, and otherwise MUST treat the commit as normal. A fallback-eligible commit whose `message` field is missing or is not a string MUST fail closed with the existing `commit classification / malformed classification response` gap naming the `message` field without echoing its value, MUST leave the occurrence uncredited, MUST preserve independently verified rows, and MUST mark the report incomplete with exit 1.
- **FR-008 — Coverage gap mapping**: A lookup that fails logically (HTTP error, network or decode error, or a wrong top-level response shape) MUST be reported with the existing `commit classification / commit classification unavailable` gap; a lookup object that is present but has missing or invalid required fields MUST be reported with the existing `commit classification / malformed classification response` gap. Required-field diagnostics MUST identify the affected field without echoing its raw value.
- **FR-009 — Preserve reporting contract**: An excluded generated commit or a fail-closed fallback MUST NOT remove independently verified rows. Terminal and HTML outputs MUST continue to agree on rows, coverage, scope, and exit status per the existing report contract; an incomplete report MUST exit 1 and MUST NOT present the verified-zero message. A fallback failure is a classification gap, not a failure of branch-creation membership.
- **FR-010 — Authorship boundary**: Ownership qualification MUST remain `author_email`-only; `committer_email` MUST NOT be used to qualify commits as the developer's work. No behavior of this feature may introduce committer-based qualification.
- **FR-011 — Strictness and discovery boundaries**: KUPer MUST retain strict fail-closed validation of both generated-result fields, including for commit-scoped merge-request list records, with no relaxation of missing keys. Discovery MUST remain Activity-only with observed-push date semantics; merge-request-only scans or repository history scans MUST NOT be added. Commits authored by the developer but pushed exclusively by another person, bot, or continuous-integration system remain undiscovered and MUST be documented as a limitation.
- **FR-012 — Documented residual limitations**: Project documentation MUST state that squash merges produced locally without a merge request, and squash or merge commits whose messages were manually edited so that no merge-request association exists in the API or in the message, cannot be detected and may still be treated as normal commits. It MUST also state the Activity-only discovery limitation from FR-011.
- **FR-013 — Operational and compatibility constraints**: All added access MUST be read-only GET requests on the same origin without cross-origin redirect following; pagination handling MUST remain validated; requests MUST execute sequentially within the shared rate limit. Existing token-redaction protections MUST cover all new outputs, gaps, and diagnostics. Existing terminal/HTML parity rules MUST hold, diffs MUST NOT be fetched without the report-detail flag, and the project MUST remain compatible with the declared minimum Python version using no unnecessary new dependencies. Compatibility targets GitLab.com and self-managed GitLab 16 and later.
- **FR-014 — Verification**: Deterministic offline tests on a simulated GitLab transport MUST cover branch-creation counts 20, 21, 30, and 31; fallback match, fallback valid non-match, fallback failure at HTTP and malformed-response stages, trigger isolation, URL encoding, caching, rate-limit compliance, and redaction. Opt-in live end-to-end scenarios MUST cover a 21–30 commit branch creation and an merge-request-referenced squash fallback, gated by the existing live opt-in setting.

### Key Entities *(include if feature involves data)*

- **Branch-creation push**: Existing observed event with project, branch, creation signal, previous commit, pushed tip, declared integer commit count, and Activity timestamp; the verifiable count window changes to 1–30.
- **Triggering commit**: A commit occurrence that matched the developer's author identity, has fewer than two parents, and whose commit-scoped merge-request list succeeded as empty.
- **Message merge-request reference**: A project path and positive merge-request number parsed from the default generated reference wording in a commit's full message.
- **Merge-request object**: A single merge-request record with required generated-result identifiers (`merge_commit_sha`, `squash_commit_sha`) used only to confirm or reject generated-commit status.
- **Classification gap**: Existing commit-classification coverage gap recording that a claimed generated-commit classification could not be verified.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Across all valid creation fixtures, including counts 0, 1, 20, 21, and 30, reports contain 100% of independently expected eligible rows with creation-push dates and zero extra or duplicate rows; count 31 and all other invalid counts produce the scoped gap and inspect zero commit objects from that event.
- **SC-002**: In 100% of fallback fixtures, commits confirmed as generated by a referenced merge request are excluded with no gap, valid non-matching lookups leave the commit eligible, and messages without a reference produce no extra lookup.
- **SC-003**: In 100% of failed or malformed fallback lookup fixtures, the affected occurrence is not credited, a commit-scoped classification gap is reported without exposing payload contents or credentials, independently verified rows are preserved, and both terminal and HTML output report incomplete coverage with exit 1.
- **SC-004**: Across simulated fixtures, no non-triggering commit causes a merge-request lookup, no distinct merge request is requested more than once per run, and zero requests breach the established shared request limit or redirect/no-cross-origin rules.
- **SC-005**: In a review of one complete and one incomplete fallback-affected report, a reviewer distinguishes the two and identifies the affected project, branch, and commit in the incomplete case on the first attempt without consulting collection logs.
- **SC-006**: Project documentation explicitly names all three limitations: Activity-only discovery of pushes by the developer, undetectable local squash merges without a merge request, and undetectable generated commits whose messages were manually edited to omit the merge-request reference.

## Assumptions

- Baseline behavior is governed by the [001 CLI and report contract](../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML contract](../002-html-commit-report/contracts/cli.md), [004 GitLab read and result contract](../004-gitlab-compatibility/contracts/gitlab-compatibility.md), [005 redaction contract](../005-redaction-contract/contracts/redaction.md), [007 branch-creation contract](../007-verify-branch-creation/contracts/branch-creation.md), and [008 report redesign](../008-report-template-redesign/spec.md). This feature adds one second-stage read per distinct referenced merge request and raises the branch-creation verification ceiling from 20 to 30; it does not otherwise restate or change those contracts.
- The branch-creation limit change is an amendment to 007: all other 007 guarantees (creation eligibility, exact-length walk, root handling, count validation strictness, rate-limit interaction, gap reporting, and no-substitute-evidence rule) remain in force unchanged; 30 replaces 20 as the inclusive maximum, and 31 becomes the smallest rejected positive count.
- A valid singleton merge-request read is treated as a non-list top-level shape with the same rule spirit as 004: transport, decode, or wrong-shape failures map to classification unavailable, and object-level missing or invalid required fields map to malformed classification response. No new gap type, CLI flag, configuration key, report field, or output mode is introduced.
- Multiple matching references in one message are all verified with conservative fail-closed behavior; the first failure short-circuits further lookups for that commit unless results are already cached. Caching covers both valid and failed outcomes for a distinct project path and merge-request number within a run.
- The default reference pattern is matched literally against the full commit message, including multiline bodies; custom/translated GitLab merge-commit message templates are out of scope and simply fall through as non-matching messages.
- Merge-request details are read without date filtering and are used only to compare the two generated-result identifiers against the commit; optional fields such as source/target branch labels, titles, or state are ignored and are not used as evidence or raised as gaps.
- Existing pagination validation and same-origin/no-redirect transport rules apply to the merge-request lookup; the lookup is a single object read and is not paginated. Cached lookups do not consume the request-rate allowance.
- Testing is offline and deterministic by default using simulated GitLab transport with dummy credentials. Live end-to-end scenarios run only when explicitly enabled with the existing live opt-in setting and remain separately authorized.
- Out of scope: committer-email qualification, relaxing missing-field validation on merge-request records, merge-request-only or repository-history discovery, adding committer-based fallbacks, and changes to CLI flags, configuration, notice text, rendering layout, diffs, or unrelated evidence recovery.
