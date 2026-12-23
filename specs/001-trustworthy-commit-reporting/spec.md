# Feature Specification: Trustworthy GitLab Commit Reporting

**Feature Branch**: `develop` (frozen)

**Created**: 2026-12-22

**Status**: Implemented / frozen

**Input**: The user needs all of their qualifying GitLab commits for a specified period, without duplicates or noticeable load on the shared GitLab instance. See [KUPer discovery and first feature input](../../KUPer-Spec-Kit-Input.md) for current behavior and background, not approved requirements.

## Clarifications

### Session 2026-12-22

- Q: Can KUPer use the GitLab Activity timeline? A: Yes, use it as the primary discovery source. Use push events to identify repository and branch pairs, then scan those branches for qualifying commits. Repositories and branches without a discovered push are not scanned by default.
- Q: How should one full commit identifier appearing in multiple projects or forks be counted? A: Once per GitLab instance per report.
- Q: What maximum request pace applies? A: At most 3 requests per second to the GitLab instance. The administrator approved this as the only numerical load limit.
- Q: What maximum lookback applies to the report start date? A: Keep 32 calendar days.
- Q: Which date places a commit in a reporting period? A: Use observed qualifying pushes within the reporting period, not the commit author date or first-ever arrival. Deduplicate within each report; a qualifying re-push may be counted in another period.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find my commits for a reporting period (Priority: P1)

As a developer preparing an activity report, I want all my qualifying commits for the period so I do not have to reconcile repositories and merge requests by hand.

**Why this priority**: Missing work or overstating coverage makes the report unreliable.

**Independent Test**: Run a report against a fixed dataset whose expected push-derived repository and branch pairs and qualifying commits were enumerated independently. Compare both the scan scope and the output to their expected sets, and repeat with missing required evidence.

**Acceptance Scenarios**:

1. **Given** a supported period and a reference set with qualifying pushes at the start, during the final day, and at the start of the next day, **When** I run the report, **Then** I receive all qualifying commits inside the period and none outside it. A same-day range is valid; when the end is omitted, the cutoff is the time the run started.
2. **Given** repeated pushes to the same repository and branch, a push to another non-default branch, and activity unrelated to pushes, **When** I run the report, **Then** it inspects each distinct, non-excluded repository and branch pair indicated by those pushes and does not scan unrelated repositories or branches. It includes all qualifying commits that can be attributed to an observed in-period push, not just push tips. A commit merely present in the branch history is not sufficient.
3. **Given** that the report verifies all required sources and finds no qualifying commits, **When** the run finishes, **Then** it explicitly reports zero matches. If a required source is missing or fails partway through retrieval, the run instead reports incomplete coverage and explains the known gap.
4. **Given** the same successful run with terminal and local HTML output, **When** I compare them, **Then** both identify the same qualifying commit set and coverage status. Both identify the period and reporting scope, and neither discloses the access credential.
5. **Given** a start date 32 UTC calendar days before today, **When** I submit an otherwise valid range, **Then** the tool accepts it. A start date 33 days before today is rejected before commit collection with a message explaining the 32-day limit.
6. **Given** a push entry that lacks branch information or points to a branch that is no longer available, **When** KUPer cannot resolve the required evidence within the load limits, **Then** the report marks the affected coverage incomplete and does not broaden the scan.
7. **Given** a commit authored on November 30 and first pushed on December 2, **When** I run reports for November 30 and December 2 after that push, **Then** it is absent from November and appears once in December if otherwise eligible. A qualifying push containing the same commit in a later period may appear in that later report, but each report contains at most one row per full identifier.

---

### User Story 2 - Count each contribution once (Priority: P1)

As a developer, I want repeated sightings of the same commit to count once and my original work to remain attributable to me when someone else merges it.

**Why this priority**: Duplicate rows overstate activity, and crediting generated merge entries distorts whose work the report describes.

**Independent Test**: Use a fixed set with duplicate sightings, squash merges, a merge by another user, an excluded namespace, and distinct commits sharing a shortened identifier. Compare the commit rows to the agreed identity and branch-label rules.

**Acceptance Scenarios**:

1. **Given** the same qualifying commit in a source branch, its non-default target branch, and a merge request in one project, **When** I run the report, **Then** it appears once under the target branch. If that same full identifier also appears in an included fork, it still produces exactly one row in the report. A distinct eligible commit with the same displayed short identifier is not suppressed.
2. **Given** a squash merge performed by someone other than the original author and evidence of eligible original commits, **When** either author or merger prepares a report, **Then** the originals appear only for their own author and the generated merge and squash entries do not count as contributions.
3. **Given** an excluded project or namespace and an included sibling with a similar name, **When** I run the report, **Then** no matching excluded-path commit appears through any discovery route, and qualifying commits on the sibling path remain eligible.

---

### User Story 3 - Protect normal GitLab work (Priority: P1)

As a GitLab operator, I want reporting to stay within the approved load limits so colleagues can continue using the shared service without noticeable disruption.

**Why this priority**: The shared instance is business-critical. Collection must not trade away GitLab stability to reach completeness.

**Independent Test**: Exercise a representative high-fan-out dataset, a throttling response, and an exhausted budget using simulated GitLab responses. Inspect all requests and run outcomes against the approved limits. Assess service impact separately using operator-approved evidence.

**Acceptance Scenarios**:

1. **Given** a representative workload with many projects, branches, merge requests, and response pages, **When** reporting runs with optional details on and off, **Then** no rolling one-second window contains more than 3 request starts to the instance, counting pagination, retries, and optional detail requests, even if the workload requires many pages. Commit collection without optional details requests no diffs.
2. **Given** GitLab throttles a request and specifies a wait, **When** the tool can retry without violating the rate ceiling, **Then** it waits at least as long as GitLab specifies. Otherwise it stops without exceeding a limit.
3. **Given** that the next request needed to verify coverage would exceed a hard limit, or GitLab requires a wait the run cannot honor, **When** KUPer would otherwise proceed, **Then** it makes no disallowed request and explains why it cannot produce a complete result. It does not report zero matches in place of unknown coverage.
4. **Given** complete commit coverage but an unavailable or intentionally skipped optional diff, **When** the report is produced, **Then** the commit remains in the list and the artifact distinguishes omitted or unavailable details from incomplete commit coverage.

### Edge Cases

- A deleted or rewritten branch can leave required history unavailable. Targeted evidence associated with the discovered branch, such as a related merge request, may recover original commits without a broad scan. If the required history cannot be verified because of deletion, retention, permissions, or missing push metadata, report the gap rather than assuming no activity occurred.
- An early page of results does not establish completeness when a later required page fails.
- A date range can span midnight or finish on the current day. No push after the run's start is eligible when no end date was supplied.
- If the run cannot honor a throttle delay, stop with incomplete coverage; no early retry or unrestricted fallback is permitted.
- Exclusions match whole repository paths and namespace descendants, not similarly named sibling paths.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: KUPer MUST collect every verifiable, qualifying original commit for the authenticated developer, one GitLab instance, and the requested supported period. It MUST use push events in the authenticated developer's Activity timeline to identify distinct repository and branch pairs, apply exclusions, and scan those branch histories for qualifying commits in the requested period. Use in-period push activity to decide where to look. Require evidence that each reported commit belongs to an observed in-period push, not merely that the commit is present in the branch. Use the earliest qualifying observed push within the period for the displayed reporting date. Targeted follow-up may verify evidence associated with a discovered pair, but MUST NOT trigger a general scan of undiscovered repositories or branches. If required activity or branch evidence cannot be verified, report the coverage gap.
- **FR-002**: KUPer MUST validate the requested period before collection. It MUST include the start date from midnight UTC and, when supplied, the whole end date in UTC. Without an explicit end date, use the run's start time as the cutoff. Apply the period to observed push timestamps; a push after the cutoff cannot add a commit to the earlier report. It MUST reject reversed or invalid ranges and start dates more than 32 UTC calendar days before the run date, with the relevant reason.
- **FR-003**: KUPer MUST apply the same authorship and date rules to every source. It MUST retain eligible original commits when another user merges or squash-merges them and MUST NOT count generated merge or squash results as authored contributions.
- **FR-004**: KUPer MUST report a full commit identifier no more than once per report across the GitLab instance, including across projects and forks, and MUST NOT collapse distinct commits based on their displayed short identifiers. Choose a representative occurrence consistently from included sources; prefer a known merge target that contains the commit over its source branch.
- **FR-005**: KUPer MUST apply configured project and namespace exclusions consistently, including to commits found through merge requests. It MUST NOT fetch branch histories, merge-request details, or diffs for projects already known to be excluded.
- **FR-006**: KUPer MUST distinguish a verified non-empty result, a verified zero-match result, and a result whose required coverage was not verified. For the last case, it MUST explain the cause and identify affected scopes where known; it MUST NOT present an ordinary complete report.
- **FR-007**: KUPer MUST start no more than 3 requests to the GitLab instance in any rolling one-second window, including pagination, retries, and optional detail requests. This is the only separate numerical load limit for this feature; it applies to all request types combined. The supported workload is one active KUPer reporting run per instance; simultaneous runs are outside the first release scope.
- **FR-008**: KUPer MUST respect GitLab's stated retry delay, count retries toward the same rate ceiling, and stop if collection cannot proceed safely. It MUST NOT fall back to an unrestricted scan.
- **FR-009**: Terminal output and local HTML from the same run MUST agree on the reported commit set, period, scope and coverage status. Optional diffs MUST NOT determine the commit set or completeness. The report MUST distinguish requested but unavailable details from intentionally omitted ones.
- **FR-010**: KUPer MUST use GitLab only for read operations and MUST NOT expose access credentials in output, diagnostics, or report artifacts.

### Key Entities

- **Reporting period**: The start and end cutoffs used to determine whether a commit is in scope.
- **Reporting scope**: One instance, one developer's accepted author identities, the repository and branch pairs discovered from the developer's push activity, and configured exclusions.
- **Commit contribution**: An eligible original authored commit, identified by its full identifier and associated with project, reporting date, displayed branch, and source link.
- **Coverage result**: A complete result with or without matches, or an incomplete result with a reason and known gaps. Optional detail availability is separate.
- **Load policy**: The operator-approved request-rate ceiling for the supported one-run workload.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Across the representative workload cases with independently verifiable complete coverage, reports contain 100% of the independently enumerated in-scope commits and zero unexpected or duplicate entries under the agreed identity rule.
- **SC-002**: In all acceptance cases where required coverage cannot be verified, zero results are labeled complete or presented as verified zero-match results. In all supported and verified empty cases, the report explicitly indicates zero matches.
- **SC-003**: The representative workload and throttle tests produce zero rolling one-second windows with more than 3 request starts. Simulated responses verify this guardrail, not production impact; record any observed service impact separately using operator-approved evidence if available.
- **SC-004**: In a representative report review, the reviewer correctly identifies the period, scope, coverage status, and a selected commit's source link on the first attempt without access to the terminal or underlying collection logs.

## Assumptions

- The first release is for one authenticated developer at a time, using existing terminal and local HTML outputs. Team reporting, scheduling, dashboards, other providers, new export formats, and visual redesign are out of scope.
- Use UTC calendar days and the observed push timestamp, not the author or merge date. Use the authenticated account's primary email and any explicitly confirmed aliases for authorship. If commit membership in a required push cannot be established, report the coverage gap instead of substituting the author date. No proof of first-ever arrival is required. A rewritten commit with a new full identifier is a distinct commit unless amended during clarification.
- Activity coverage is bounded by the events GitLab makes available to the authenticated developer. Do not assume every push includes a usable branch reference or that the feed is a complete audit log.
- The 32-day limit applies to the report start date, not the age of an authored commit. Use a representative fixture with repeated pushes, multiple branches, pagination, and optional details.
- Passing the fixture is not evidence that production load is negligible. The rate ceiling is operator-approved, but it does not by itself prove negligible impact. Production load testing is not a default acceptance activity.
