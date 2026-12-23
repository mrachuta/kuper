# Phase 0 Research: Trustworthy GitLab Commit Reporting

## Remote introduction and reporting scope

**Decision:** GitLab's documented read APIs do not establish the first-ever introduction of a commit across an instance. The product owner selected observable qualifying pushes within the reporting period and per-report deduplication. Use event timestamps and bounded evidence of push membership; no first-ever proof is required.

**Rationale:** Activity gives the time and, for ordinary pushes, the project/ref and before/after commit identifiers. Bulk pushes can omit the ref and both identifiers. An observed push proves neither that the commit was absent before the push nor that it was absent in another project. A branch comparison can establish a commit-set difference, not first arrival on the instance. Commit `created_at` is the committer timestamp, not a remote arrival timestamp. Current refs and merge request timestamps cannot repair this distinction.

**Alternatives considered:** (1) Report the earliest qualifying push observable in the authenticated developer's Activity evidence, deduplicating by full commit ID per report and disclosing unresolved pushes. This is feasible in principle but can report the same commit in separate periods if it was pushed again. (2) Require independently authoritative historical evidence for first-ever introduction. Without it, report unresolved coverage; a useful complete production report cannot be promised. (3) Use author date, commit date, or current branch membership as a proxy: rejected because these do not show when a push happened. An unbounded scan is also rejected.

## Resolving individual pushes

**Decision:** For ordinary updates with known before and after commit IDs, prefer bounded range evidence for the commits reachable from the new tip and not the old tip; verify that the deployed compare semantics and response completeness support this interpretation. Cache exact repeated range lookups per project within the run but keep distinct event timestamps. Treat a confirmed branch deletion as a scope event carrying no added commits. For branch creation, missing anchors, rewrites, contradictory metadata, or inaccessible commits, require bounded corroboration (for example a known base or exact associated MR evidence); otherwise mark the affected push unresolved. Do not interpret a new branch as a push of its entire ancestry. Do not use MR timestamps or commit-date filters as push dates.

**Rationale:** Immutable endpoints avoid substituting a later branch tip. A known compare timeout or other version-specific limitation must not be interpreted as proof of completeness unless the commit list is independently known to be complete; diffs are not needed to establish that list.

**Alternatives considered:** Derive membership only from the current branch or include only the tip: both can silently lose qualifying commits or include unrelated history.

## Activity windows and transport

**Decision:** Keep UTC cutoff filtering separate from Events API date filters. Follow the next-page link even if a page is empty. Detect unresolved bulk events, missing history, partial responses, and access failures; report gaps rather than treating them as zero matches. Verify that server-version behavior supports the design before release.

**Rationale:** User-event date filters exclude the named day and use the instance time zone. Exact UTC filtering must use event timestamps after requesting an adequately padded window. Visibility filtering can leave an empty page with a next link.

**Alternatives considered:** Raw `before`/`after` bounds without padding, or stop at the first empty page: both can silently omit required evidence.

## Rate cap and offline validation

**Decision:** Retain Requests and pytest. Propose one per-run read transport with a monotonic rolling window for all request starts, including profile, pages, retries and optional diffs. Block off-origin pagination links and redirects; if a same-origin redirect is followed, count it explicitly rather than hiding it inside Requests. Disable implicit retries, honor a valid `Retry-After`, and stop safely when retrying is not possible. Fetch optional diffs only after commit coverage has been assessed.

**Rationale:** The existing collector makes direct calls for profile, pages and project metadata. Rate-limiting only the commit collector would miss requests outside it. One sequential run is the supported first-release scope; no shared scheduler, database or production instrumentation is needed for deterministic transport tests.

**Alternatives considered:** Per-endpoint limits and average pacing: neither enforces the combined rolling ceiling. Production benchmarking: unnecessary and not authorized. A new audit ingestion service is outside the current CLI scope.

## Evidence and gate

Public documentation checked: [Events API](https://docs.gitlab.com/api/events/), [Commits API](https://docs.gitlab.com/api/commits/), and [Repositories API: Compare](https://docs.gitlab.com/api/repositories/#compare-branches-tags-or-commits). No live instance capability probe or end-to-end execution was performed. Any later capability or impact validation requires a separate approval and must verify that the deployed version can provide the evidence needed for ordinary and incomplete cases.
