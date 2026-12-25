# Feature Specification: Report Advisories and Rewrite Detection

**Feature Branch**: Unassigned

**Created**: 2026-12-25

**Status**: Draft

**Input**: Add non-fatal informational advisories for non-fast-forward history rewrites and rewritten third-party commits across terminal and HTML reports, with bounded read-only detection that preserves `complete` coverage status and existing reporting guarantees.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Read informational advisories without disturbing coverage status (Priority: P1)

As a developer preparing an authorship report, I want verified non-fatal audit notices shown in a dedicated Advisories section in both terminal and HTML output, while the report's rows, coverage status and exit code remain governed only by required evidence, so I can disclose rewrite events without turning a complete report into an incomplete one.

**Why this priority**: Advisories carry audit meaning only if they are trustworthy, consistently rendered, and strictly separated from coverage gaps that fail a report.

**Independent Test**: Use simulated runs with zero, one, and several advisories across projects and branches, including verified-zero and complete runs, and compare terminal and HTML advisory entries, ordering, counts, section presence, coverage status and exit codes.

**Acceptance Scenarios**:

1. **Given** a verified complete run with advisories and no coverage gaps, **when** terminal and requested HTML output are produced, **then** both display a dedicated `Advisories` informational section with the advisory type, repository path, branch and integer occurrence count, both report complete coverage, and the run exits 0.
2. **Given** a verified-zero run with 0 included commits, 0 coverage gaps and at least one advisory, **when** both outputs are produced, **then** the report remains complete with exit 0, retains the verified-zero wording, and displays the Advisories section in both outputs.
3. **Given** any run with zero advisories, **when** terminal and HTML output are produced, **then** no Advisories section or advisory placeholder appears in either output.
4. **Given** repeated rewrite observations for the same `(advisory_type, path_with_namespace, branch)`, **when** advisories are aggregated, **then** they collapse into one entry with an integer count: confirmed non-fast-forward rewrite pushes increment `history_rewrite` by one per push, and `rewritten_third_party_commits` counts unique rewritten third-party commit identifiers per project and branch.
5. **Given** advisories across multiple projects, branches and types, **when** they are displayed, **then** both outputs use the same deterministic ascending order by `(path_with_namespace, branch, advisory_type)` and agree on every advisory type, path, branch, count and position.
6. **Given** a run with verified commit rows and advisories, **when** the report completes, **then** the commit set, dates, deduplication, coverage status and exit status are the same as they would be without advisories; an advisory never changes `complete` to `incomplete` or exit 0 to 1.

---

### User Story 2 - Detect non-fast-forward history rewrites and fail closed when unverifiable (Priority: P1)

As a developer, I want KUPer to confirm a force-push by checking whether the pushed tip's previous range still contains the old tip, and to report a coverage gap rather than a clean result when that evidence cannot be verified, so rewrite detection is auditable without degrading already complete coverage.

**Why this priority**: A missed rewrite hides an auditable event, while an unverified reverse check presented as a fast-forward would misstate coverage.

**Independent Test**: Use simulated pushes with distinct tips, the range probe outcome, forward-range outcomes, reverse-range responses (non-empty, empty, failed, malformed), throttling, and repeated sightings, and compare advisories, gaps, coverage, exit status, requested reads and caching.

**Acceptance Scenarios**:

1. **Given** a qualifying push with distinct, valid, non-zero tips whose project is included, whose single range probe succeeded and whose forward `before..after` range succeeded, **when** the bounded reverse-range response is a valid non-empty list, **then** KUPer records one `history_rewrite` advisory occurrence for the repository path and branch, keeps the report complete and exits 0.
2. **Given** the same starting conditions, **when** the reverse-range response is a valid fully paginated empty list, **then** the push is treated as fast-forward and no advisory or gap is recorded for it.
3. **Given** the same starting conditions, **when** the reverse-range read fails with a transport, HTTP or decode error or returns a non-list JSON value, **then** KUPer fails closed with the existing range-verification coverage gap scoped to the affected push, credits nothing from the reverse check, preserves independently verified rows, marks coverage incomplete and exits 1.
4. **Given** a push whose project is excluded, whose metadata failed, whose capability probe failed or was unsupported, whose forward range failed, or for which a terminal throttling stop has been triggered, **when** the run evaluates that push, **then** no reverse-range request is made for it; when the forward range failed, only its existing gap is recorded.
5. **Given** equal-tip pushes, branch deletions, branch-creation pushes or invalid/zero tips, **when** evaluated, **then** no reverse-range check is made and existing rules for those events remain unchanged.
6. **Given** repeated identical reverse-range checks with the same project and `(after, before)` tips within one run, **when** another matching check is reached, **then** the cached outcome is reused without starting another request; a cached failure records the same coverage gap and remains incomplete.
7. **Given** the reverse-range read encounters throttling, **when** the existing retry policy accepts or terminates it, **then** the shared 3-requests-per-second gate, `Retry-After` handling, terminal throttling stop and sequential request rules apply unchanged; a terminal stop leaves the report incomplete, records the existing stopping evidence and starts no further request.

---

### User Story 3 - Detect third-party commits rewritten by the developer (Priority: P1)

As a developer, I want KUPer to notice when I have rewritten someone else's commit while preserving their author identity and my committer identity, so those rewrites are disclosed as advisories without those commits ever being counted as my authored work.

**Why this priority**: Committer-based rewriting is an auditable event, but committer identity must never become an authorship qualification route.

**Independent Test**: Use simulated verified ranges and verified 1–30 branch-creation walks containing author-matched, third-party and malformed-committer commits, and compare included rows, advisories, gaps and exit status.

**Acceptance Scenarios**:

1. **Given** a verified `before..after` range containing a valid third-party commit whose `author_email` does not match the accepted author identities and whose `committer_email` matches one case-insensitively, **when** inspected, **then** the commit remains excluded, one `rewritten_third_party_commits` advisory occurrence is recorded for its repository path and branch, and the report remains complete.
2. **Given** a verified 1–30 branch-creation walk containing such a third-party rewritten commit, **when** the walk is verified and inspected, **then** the commit is excluded and counted in the same advisory deduplicated by `(path_with_namespace, branch)` using unique third-party commit identifiers.
3. **Given** a third-party commit whose `committer_email` is missing, null, a non-string, blank or lacks `@`, **when** inspected, **then** advisory detection is skipped for that commit with no coverage gap and no advisory; existing strict `author_email` validation for every inspected commit is unchanged.
4. **Given** a commit whose `author_email` matches the accepted author identities, **when** its committer differs or matches, **then** existing inclusion rules apply and no third-party-rewrite advisory is recorded for it; a matching `committer_email` never qualifies a commit for inclusion.
5. **Given** a branch-creation walk that fails validation, **when** evaluated, **then** only the existing `unverified branch creation` gap is emitted, no commit from that event is credited and no advisory is recorded from that failed event.
6. **Given** repeated sightings of the same rewritten third-party commit identifier within the same project and branch, **when** aggregated, **then** it is counted once; the same identifier on a different branch produces a separate advisory entry for that branch.

---

### User Story 4 - Keep earlier verified work, scope privacy and operational boundaries intact (Priority: P2)

As a developer reviewing a report after a force-push, I want commits already pushed earlier in the period to remain counted and dated by their earliest qualifying push, and I want the Advisories section to disclose only affected repository paths and branches without reintroducing excluded scope or credential leakage.

**Why this priority**: Rewrite accounting must not erase prior proof of work or weaken the 008 scope-privacy and 005 redaction guarantees.

**Independent Test**: Simulate an earlier qualifying push followed by a force-push that rewrites the branch, plus advisory content with dummy credentials and markup on a repository with no included commits; inspect retained rows, dates, advisory-only scope fields, exclusion silence and both outputs.

**Acceptance Scenarios**:

1. **Given** commits already verified and pushed earlier in the same reporting period, **when** a later force-push rewrites the branch, **then** those earlier commits remain in the report with their earliest qualifying push date, unchanged by the `history_rewrite` advisory; commit content deduplication is out of scope.
2. **Given** a repository with an advisory but zero included commit rows, **when** HTML is rendered, **then** the Advisories section displays that repository's `path_with_namespace`, `branch`, advisory type and occurrence count as permitted by the 008 amendment, while the report still never displays `excludes`, the full list of discovered projects or branches, or configured `author_emails` aliases.
3. **Given** advisory path, branch or type text containing markup-like characters, Polish characters and a dummy credential, **when** terminal and HTML outputs are rendered, **then** dynamic advisory fields are redacted under the 005 token-redaction rules, untrusted text renders literally in HTML, and no credential, raw commit message, author or committer email address appears.
4. **Given** an excluded project with qualifying-looking pushes, **when** the run executes, **then** the project produces zero reverse-range, range or commit requests, zero advisories and zero coverage gaps.
5. **Given** any run without `--report`, **when** collection completes, **then** no diff requests are made and advisory behavior does not broaden collection, endpoints or request counts.

---

### Edge Cases

- A reverse-range empty list is evidence of fast-forward only after its pagination is complete; an empty first page with a continuation is not yet verified empty. A non-empty valid first page confirms a rewrite.
- Reverse-range checks are never triggered by an equal-tip event (including case-only tip differences), deletion, branch creation, missing base, invalid or zero tip, excluded project, failed metadata, failed/unsupported probe, failed forward range, or after a terminal throttling stop.
- Repeated identical `(project, after, before)` reverse-range checks reuse the first outcome, success or failure, without another request; the cache does not merge advisories from different branches.
- A force-push after earlier qualifying pushes never removes or re-dates earlier verified rows; a rewritten commit with a new full identifier is a distinct commit under existing rules.
- `committer_email` values that are absent, null, non-string, blank or without `@` on a third-party commit are skipped silently with no gap and no advisory; malformed or missing `author_email` keeps its existing strict validation behavior.
- Only commits reached through a fully verified forward range or verified 1–30 creation walk are inspected; a failed creation walk contributes no commits and no advisories even if a partial walk contained a matching committer.
- Advisory text with markup, Polish characters, or a dummy credential is rendered literally and redacted under 005 in terminal and HTML alike; advisory types and counts cannot be confused with coverage gaps or verified-zero wording.
- Zero advisories omit the section entirely; a verified-zero report with advisories remains complete, exits 0, keeps its verified-zero wording and shows no commit detail controls.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 — Informational advisory collection**: KUPer MUST maintain a structured `advisories` collection strictly separate from coverage `gaps`. Each advisory record MUST contain an advisory type (`history_rewrite` or `rewritten_third_party_commits`), `path_with_namespace`, `branch` and a positive integer occurrence count. Records MUST deduplicate by `(advisory_type, path_with_namespace, branch)`, sort deterministically ascending by `(path_with_namespace, branch, advisory_type)`, and exclude raw commit messages, author or committer email addresses, payloads and secrets. A run with zero advisories MUST omit the Advisories section entirely from both outputs.
- **FR-002 — Non-fatal reporting contract**: Advisories MUST NEVER change coverage status from `complete` to `incomplete`, change exit code from 0 to 1, remove or alter verified commit rows, change reporting dates or deduplication, or be counted as coverage gaps. A run with 0 included commits, 0 coverage gaps and one or more advisories MUST remain complete with exit 0 and MUST retain the verified-zero wording where applicable.
- **FR-003 — Rendering and terminal-HTML parity**: Both terminal output and the 008 HTML report MUST render advisories in a dedicated informational section labelled `Advisories`, visually distinct from incomplete-coverage gap alerts. Terminal and HTML outputs MUST agree on identical advisory types, repository paths, branches, occurrence counts and ordering, and MUST both omit the section when no advisories exist. Advisory rendering MUST apply the 005 token-redaction rules to all advisory fields and text and MUST render collected scope text literally in HTML.
- **FR-004 — 008 scope-visibility amendment**: For the Advisories section only, displaying `path_with_namespace`, `branch`, advisory type and occurrence count is permitted even when that repository has zero included commit rows in the main commit table. The report MUST still never display `excludes`, the full list of discovered projects or branches, or configured `author_emails` aliases; the former Scope section MUST remain absent and all other 008 report guarantees remain unchanged.
- **FR-005 — History-rewrite trigger conditions**: KUPer MUST execute reverse-range detection only for qualifying push events with distinct, valid, non-zero 40-hex tips (`before != after`) when all of the following hold: the project is not excluded and its metadata succeeded; the run's single range-API probe succeeded (range API supported); the forward `before..after` range for that push succeeded; and no terminal throttling stop has been triggered. It MUST skip reverse-range checks for equal-tip pushes, branch deletions, branch-creation pushes, invalid or zero tips, excluded projects, failed metadata, failed or unsupported probes, failed forward ranges (recording only their existing gap) and after a terminal stop.
- **FR-006 — Bounded reverse-range read and outcomes**: For a triggered check, KUPer MUST issue at most one same-origin, read-only GET to `/projects/:id/repository/commits` with `ref_name=<after>..<before>` and `per_page=1`, using only the existing commit-list endpoint family, the existing same-origin/no-cross-origin-redirect/header-only-token transport rules, existing pagination validation, the shared global limit of 3 request starts per rolling one-second window, `Retry-After` and terminal-throttling-stop policy, sequential execution, and per-run in-memory caching keyed by `(project_id, after, before)`. A valid non-empty JSON list confirms a non-fast-forward history rewrite and records one `history_rewrite` occurrence for the repository path and branch. A valid fully paginated empty JSON list confirms a fast-forward push with no advisory. A transport, HTTP or decode error, non-list JSON response or incomplete/unusable pagination MUST fail closed: record the existing range-verification coverage gap (`push evidence / unverified push range`, scoped to the affected push), mark coverage incomplete and exit 1. Cached success and failure outcomes MUST be reused without starting another request.
- **FR-007 — Retain previously pushed commits**: Commits already verified and pushed earlier in the same reporting period MUST remain counted with their earliest qualifying push timestamp even if a later force-push rewrites the branch. Reverse-range detection and its advisory MUST NOT remove, suppress or re-date previously verified commits; content-level deduplication is out of scope and deferred to 011.
- **FR-008 — Authorship qualification boundary**: Ownership qualification MUST remain strictly `author_email`-only, matching accepted author identities (the authenticated user's primary email and configured `author_emails` aliases) case-insensitively. `committer_email` MUST NEVER qualify a commit for inclusion in report rows, and existing strict `author_email` validation for every commit inspected in verified ranges and verified 1–30 branch-creation walks MUST remain unchanged.
- **FR-009 — Rewritten third-party commit detection**: During inspection of commits in verified `before..after` ranges and verified 1–30 branch-creation walks, for each valid commit entry whose `author_email` does NOT match an accepted author identity, KUPer MUST check `committer_email` when present as a string containing `@`: if it matches an accepted author identity case-insensitively, the commit MUST remain excluded and KUPer MUST record a `rewritten_third_party_commits` advisory occurrence for its `(path_with_namespace, branch)`, counting unique third-party commit identifiers per `(path_with_namespace, branch)`. Missing, null, non-string or malformed `committer_email` on such a third-party commit MUST NOT raise a coverage gap and MUST simply skip advisory detection for that commit. A commit whose `author_email` matches an accepted identity MUST NOT receive this advisory. A branch-creation walk that fails validation MUST emit only the existing `unverified branch creation` gap and zero commits and zero advisories from that failed event.
- **FR-010 — Exclusion and scope boundaries**: Projects matching `excludes` MUST remain skipped before any range, reverse-range or commit read, producing zero API requests, zero advisories and zero gaps. Detection MUST use no new endpoint families beyond `/projects/:id/repository/commits`, no repository or branch scans, no merge-request-only discovery, no cross-origin redirect following and no diff fetches without `--report`.
- **FR-011 — Verification coverage**: A comprehensive deterministic offline pytest suite on simulated GitLab transport MUST cover fast-forward push (no advisory), non-fast-forward rewrite push (advisory, complete, exit 0), cached reverse-range reuse, reverse-range API failure leading to a gap (incomplete, exit 1), skipped reverse-range checks after failed probe, failed forward range or terminal throttling stop, rewritten third-party commits in both a verified range and a branch-creation walk (excluded plus advisory, deduplicated per project and branch), missing or malformed `committer_email` on a third-party commit (excluded, no gap, no advisory), verified-zero report with advisories (complete, exit 0), excluded project producing zero advisories and requests, terminal-HTML parity, and 005 token redaction in advisory fields and rendered output. Opt-in live end-to-end scenarios added to 006 under the existing exact `KUPER_RUN_LIVE_E2E=1` setting, excluded by default, MUST cover force-push history-rewrite detection and rewritten third-party commit detection.
- **FR-012 — Compatibility and operational constraints**: KUPer MUST target GitLab.com and Self-Managed GitLab 16+ with Python 3.9 or later and no unnecessary new dependencies. All added access MUST be read-only same-origin GET requests without cross-origin redirect following, sequential within the shared 3-starts-per-second limit, and existing CLI flags, configuration keys, notice text, report layout, exit codes and request-timeout behavior MUST remain intact except for the advisory section and 008 amendment explicitly allowed here.

### Key Entities *(include if feature involves data)*

- **Advisory record**: A verified non-fatal audit notice with type (`history_rewrite` or `rewritten_third_party_commits`), repository `path_with_namespace`, `branch`, deduplicated occurrence count and deterministic ordering key; separate from coverage gaps and rendered in its own section.
- **Reverse-range check outcome**: The per-run cached result of comparing the pushed tip's previous range for one `(project_id, after, before)` pair: confirmed rewrite, confirmed fast-forward, or fail-closed range-verification gap contributing to incomplete coverage.
- **Accepted author identity**: The case-insensitive set of the authenticated user's primary email and configured `author_emails` aliases used to qualify authorship and to recognize rewritten third-party committers without ever qualifying by committer.
- **Rewritten third-party commit occurrence**: A valid inspected commit whose non-matching `author_email` is paired with an accepted-identity `committer_email`; excluded from report inclusion and counted once per unique commit identifier within a project and branch.
- **Coverage gap**: Existing required-evidence failure record (`push evidence / unverified push range`, `unverified branch creation`, etc.) that marks coverage incomplete; strictly separate from advisories.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In 100% of advisory fixtures, terminal and HTML output show identical advisory types, repository paths, branches, occurrence counts and deterministic order; runs with zero advisories show no Advisories section; advisories never change coverage status or exit code for a complete run.
- **SC-002**: In 100% of force-push fixtures, fast-forward pushes produce no advisory, non-fast-forward pushes produce a `history_rewrite` advisory while remaining complete with exit 0, repeated identical reverse-range checks start at most one request per `(project_id, after, before)`, skipped conditions start zero reverse-range requests, and reverse-range failures produce the existing gap with incomplete coverage and exit 1.
- **SC-003**: In 100% of rewritten third-party commit fixtures, a matching committer never causes inclusion, each unique third-party commit identifier is counted once per project and branch, missing or malformed `committer_email` produces no gap and no advisory, failed branch-creation walks produce zero advisories, and existing `author_email` validation outcomes remain unchanged.
- **SC-004**: In 100% of report-output fixtures, advisories expose no raw commit messages, author or committer email addresses, payloads or credentials; markup renders literally; excluded projects generate zero requests, advisories and gaps; and the report never displays `excludes`, the full discovered project or branch list, or `author_emails` aliases.
- **SC-005**: In 100% of verified-zero runs with advisories, the report remains complete with exit 0 and retains verified-zero wording, and in 100% of force-push fixtures, commits pushed earlier in the period remain present with their earliest qualifying push date.
- **SC-006**: Across all simulated request traces, 100% of added requests are same-origin read-only GETs with no redirects followed, no window exceeds 3 request starts per second, no request starts after a terminal stop, no new endpoint family or diff without `--report` is used, and opt-in live scenarios run only with `KUPER_RUN_LIVE_E2E=1`.

## Assumptions

- Existing behavior is governed by the [001 CLI and report contract](../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML contract](../002-html-commit-report/contracts/cli.md), [004 GitLab read and result contract](../004-gitlab-compatibility/contracts/gitlab-compatibility.md), [005 redaction contract](../005-redaction-contract/contracts/redaction.md), [007 branch-creation contract](../007-verify-branch-creation/contracts/branch-creation.md), [008 report contract](../008-report-template-redesign/contracts/report.md), 009's 1–30 branch-creation ceiling and the [constitution](../../.specify/memory/constitution.md). This feature adds advisories and bounded reverse-range and committer-based advisory detection; all guarantees not explicitly amended remain in force.
- The `history_rewrite` reverse-range failure maps to the existing 004 range-verification gap semantics (`push evidence / unverified push range` scoped to the affected push) with no new gap type, CLI flag, configuration key or output mode. Terminal throttling encountered during a reverse-range read follows the existing 004 latch policy and leaves the report incomplete with no further requests.
- A reverse-range empty result is accepted only when its pagination is complete; a non-empty valid first page is sufficient to confirm divergence. The per-run cache keyed by `(project_id, after, before)` stores success and failure outcomes, and cached failures repeat the same gap without starting a request. Each distinct qualifying push event that confirms a rewrite contributes one occurrence to the `history_rewrite` count.
- Accepted author identities and their case-insensitive matching semantics are those already defined by 001/007/009; no trimming or alias expansion is introduced. `committer_email` is inspected only as provided: a string containing `@` that matches an accepted identity; all other forms are skipped for advisory detection without affecting strict `author_email` validation.
- The 008 amendment is limited to displaying affected advisory repository paths and branches in the Advisories section; it does not reintroduce the removed Scope section or any excluded-project, discovered-scope or alias listing, and does not alter the verified-zero wording or absence of commit detail controls.
- Retention of earlier pushed commits preserves existing 001/004 range and deduplication rules; a rewritten commit with a new full identifier remains a distinct commit, and content-level deduplication is deferred to feature 011.
- The supplied pre-resolved edge-case rules resolve all scope, granularity, validation and compatibility choices, so no `[NEEDS CLARIFICATION]` markers are used. Content deduplication, committer-based authorship qualification, new GitLab endpoints, newly discovered project or branch scans, changes to CLI flags, configuration, the Polish notice, report layout, diffs and live execution without explicit authorization are out of scope.
- Offline verification uses simulated GitLab transport and dummy credentials. Live end-to-end scenarios remain gated behind the exact `KUPER_RUN_LIVE_E2E=1` setting, excluded by default, and require separate authorization to run.
