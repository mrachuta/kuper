# Contract: Content-Based Commit Deduplication

This extends the [001 CLI contract](../../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML contract](../../002-html-commit-report/contracts/cli.md), [004 GitLab read/result contract](../../004-gitlab-compatibility/contracts/gitlab-compatibility.md), [005 redaction contract](../../005-redaction-contract/contracts/redaction.md), [006 live contract](../../006-automated-live-e2e/contracts/live-e2e.md), [007 branch-creation contract](../../007-verify-branch-creation/contracts/branch-creation.md), [008 report contract](../../008-report-template-redesign/contracts/report.md), [009 squash/fallback contract](../../009-squash-fallback-and-branch-limit/contracts/squash-fallback.md) and the [010 advisories contract](../../010-report-advisories-and-rewrite-detection/contracts/advisories-and-rewrite-detection.md). It intentionally amends the earlier no-diff-without-`--report`, diff-does-not-affect-membership and diff-route-restriction guarantees only for deduplication of qualified commits when two or more unique qualified full identifiers remain in a run, expands the allowed advisory types with two non-fatal types, and raises the 006 opt-in sandbox ceiling for two new cases. No new CLI flag, configuration key, output mode, notice text or endpoint family is introduced.

## Order of Operations and Amendment Boundary

1. Full qualification runs first: `author_email` match, fewer-than-two-parents rule and merge-request/squash generated-commit exclusion including 009's default-reference fallback.
2. Existing exact full-identifier deduplication runs next across the entire instance including forks, reducing occurrences to unique qualified full identifiers with their representative `(project_id, sha)`, earliest qualifying push timestamp and source priority.
3. If zero or one unique qualified full identifier exists, deduplication makes **zero** diff requests. If `--report` is enabled, optional HTML detail retrieval follows 002 under the existing rules. Excluded projects never reach this phase.
4. If two or more unique qualified full identifiers exist, the deduplication diff phase reads each unique commit's complete diff once using its representative `(project_id, sha)`, caches successful payloads in memory per `(project_id, sha)` for the run, classifies each payload, and applies the rules below.
5. Deduplication does not persist state, read prior runs or couple different reporting periods. It never changes qualification, MR/squash classification, 001/004/009/010 push/range/advisory collection, scan scope or endpoint families.

The only newly authorized purpose of `GET /projects/:id/repository/commits/:sha/diff` outside `--report` is content deduplication of qualified commits under rule 4. The diff read is never used for discovery, membership proof for commit ranges, classification, branch creation walks or any excluded/failed/malformed qualification path. All pre-existing `--report` optional-detail behavior remains unchanged where deduplication did not require a diff.

## Diff Retrieval, Pagination and Cache

- Request: `GET /api/v4/projects/{project_id}/repository/commits/{sha}/diff` with `per_page=100`, once per unique qualified full identifier when the trigger in rule 4 holds, using the representative `(project_id, sha)`.
- Follow all validated same-origin pagination pages using the existing 004 transport rules: `PRIVATE-TOKEN` header-only, GET only, no cross-origin redirects followed, original origin/route/filter preservation and advancing server position, rejection of malformed/cyclic/conflicting continuations, JSON list shape validation, shared rolling maximum of 3 request starts per second, `Retry-After` handling, terminal-stop latch, timeouts and sequential execution.
- Successful complete payloads are cached in memory keyed `(project_id, sha)` for the run. No persistent/cross-run cache exists.
- When `--report` is enabled, HTML detail rendering MUST reuse the cached payload for any row whose representative `(project_id, sha)` was fetched for deduplication and MUST NOT start a second diff request for that key.
- Entry validation requires every list item to be a JSON object: `old_path`/`new_path` strings; `a_mode`/`b_mode` null or strings; `new_file`/`deleted_file`/`renamed_file`/`too_large`/`collapsed` booleans with absent/null treated as false; `diff` string when present with missing/null/empty treated as empty text. Wrong entry/field types fail closed as an invalid entry structure. Other fields are ignored.

| Situation | Required result |
| --- | --- |
| Zero or one unique qualified full identifier | Zero deduplication diff requests; existing optional-detail behavior only if `--report`. |
| Two or more unique qualified full identifiers | One paginated diff sequence per unique qualified identifier at its representative `(project_id, sha)`, cached in memory; no second request for the same `(project_id, sha)`. |
| Same full identifier observed in other projects/forks | Already collapsed by exact-ID dedup; its non-representative project does not cause a diff fetch. |
| `--report` after deduplication fetched a row's diff | Cached payload reused for HTML details; zero additional request for that key. |
| Single-commit run with `--report`, dedup skipped | 002 optional detail fetch and failure semantics unchanged (`detail unavailable`, coverage complete). |
| Excluded project or unqualified commit | Never produces a diff request, gap or advisory from this feature. |

## Canonical Content Fingerprint

- Ignore commit metadata completely: full SHA, parent SHAs, author/committer timestamps and identities, commit message.
- Sort file entries deterministically by `(old_path, new_path, new_file, deleted_file, renamed_file)`, with canonical entry serialization as the tie-breaker for identical tuples.
- Include normalized path/status metadata (`old_path`, `new_path`, `new_file`, `deleted_file`, `renamed_file`, `a_mode`, `b_mode`) and normalized textual diff content.
- Convert CRLF (`\r\n`) to LF (`\n`); strip unified-diff hunk coordinate headers (`@@ ... @@`, optional trailing context); preserve every other character, line, blank line and leading indentation exactly.
- Serialize the canonical entry list with compact deterministic JSON using standard-library JSON and compute a lowercase SHA-256 hex digest over its UTF-8 bytes using standard-library hashing only. No Git executable, patch-id command, external dependency, persistent stash or cross-run cache is used.

## Non-Comparable and Incomplete Payload Outcomes

| Payload / entry condition | Required result |
| --- | --- |
| Empty diff list `[]` (for example allow-empty commit) | Non-comparable; keep as own row by full SHA; no advisory; coverage unaffected. |
| Any entry `too_large == true` or `collapsed == true` | Non-comparable; keep as own row; contribute unique SHA to `non_comparable_diff`; complete/exit 0. |
| Non-metadata entry with missing or empty `diff` text | Non-comparable; keep as own row; contribute to `non_comparable_diff`; complete/exit 0. |
| Entry with normalized textual diff lacking hunk/content lines and carrying a binary-difference notice (`Binary files ... differ`) | Non-comparable; keep as own row; contribute to `non_comparable_diff`; complete/exit 0. |
| Pure metadata-only entry: empty/missing diff and at least one of rename, new file, deleted file, or mode change, with neither flag true | Comparable via canonical path/status/mode/flag metadata; may merge with an identical metadata fingerprint. |
| Two non-comparable commits including identical binary/flag evidence | NEVER merged; each remains its own row by full SHA. |
| Comparable duplicate fingerprints | Grouped and collapsed to one row under merge rules below. |

A non-comparable commit is never merged with any other commit. A commit whose diff fetch or entry validation failed is not a non-comparable row: it is omitted with a coverage gap as specified below.

## Content Merge, Representative and Date Rules

- Collapse all unique qualified full identifiers sharing one comparable fingerprint across branches, repositories and forks into a single report row.
- Merged row displayed date = earliest qualifying push timestamp UTC across all occurrences of all merged full identifiers, formatted with the existing row date format.
- Representative selection preserves 001 priority `target_branch` over regular over `source_branch`, then deterministic tie-breakers `repo_name` (lowercased as existing code does), `branch`, `project_id` (string form as existing code does), `url`, and finally lowercase full `sha`. Representative fields determine displayed repository, branch, project ID, source link, short identifier and subject.
- Existing exact full-identifier deduplication remains in force inside each full identifier before content grouping.
- Suppressed duplicate full identifiers are not rendered as rows or listed; only the advisory count discloses suppression.

## Advisories (010 Collection Reuse)

- Reuse `advisories` as a collection strictly separate from `gaps`, with schema fields `advisory_type`, `path_with_namespace`, `branch` and positive integer `occurrence_count` (the supplied integer count), sorted ascending by `(path_with_namespace, branch, advisory_type)`.
- `duplicate_content_merged`: grouped by the kept representative row's `(path_with_namespace, branch)`; `occurrence_count` equals the number of suppressed duplicate unique qualified full identifiers merged into representative rows on that key (sum of `group_size - 1` for groups with that representative key).
- `non_comparable_diff`: grouped by the commit's representative `(path_with_namespace, branch)` after exact-ID dedup; `occurrence_count` equals the number of unique lowercase qualified SHAs on that key whose fetched diff could not be compared for deduplication. Empty-list commits and fetch-failed omitted commits are excluded.
- Existing `history_rewrite` and `rewritten_third_party_commits` records remain unchanged and sort with the new types.
- Advisories alone never change `complete` to `incomplete`, change exit 0 to 1, add gaps, remove/alter rows or dates, or replace verified-zero wording. A run with zero advisories omits the Advisories section in both outputs.
- Terminal and HTML reuse the existing shared line `ADVISORY [<advisory_type>] <path_with_namespace> @ <branch>: <occurrence_count>`, the existing dedicated section and visual separation from coverage alerts. HTML 008 structure is otherwise unchanged.
- 005 token redaction applies before HTML literal escaping to all advisory text; no raw commit message, author or committer email, diff payload, SHA list, response payload or secret appears in either output.

## Fail-Closed Deduplication Diff Failures

When the deduplication trigger holds and a commit's diff cannot be verified—HTTP error, transport/network error, JSON decode error, wrong top-level list shape, invalid entry structure, invalid/unusable pagination, or a terminal throttle reached before fetching—KUPer MUST record a coverage gap and omit that commit from report rows.

| Field / behavior | Required value |
| --- | --- |
| Gap `stage` | `content deduplication` |
| Gap `reason` | `unverified commit diff` |
| Gap `scope` | `<path_with_namespace>@<branch> commit <short_sha>` for the affected provisional record; redacted by existing rendering rules. |
| Gap description | Fixed safe wording naming the failure category and stating the commit was omitted; no raw payload, entry value, URL secret or response body. |
| Membership effect | Affected commit omitted; unverified duplicate never enters rows; independently verified rows and their verified deduplication preserved. |
| Coverage/exit effect | `status = incomplete`, exit 1; gap rendered through existing incomplete mechanisms with 005 redaction. |
| Terminal stop before/during fetch | No further requests start; every remaining commit still needing deduplication verification is omitted with its scoped gap; existing `request limit / terminal throttling stop` gap added once; proven-verified rows preserved. |
| Advisory effect | Fetch-failed omitted commit contributes to neither new advisory type. |
| Optional detail effect | Surviving rows use cached/payload rules; single-commit optional report-only diff failures remain 002 non-fatal `detail unavailable` with complete coverage unchanged. |

Residual limitation: GitLab documents that the commit diff endpoint can stop returning files when configured diff limits are exceeded; older GitLab versions without `collapsed`/`too_large` cannot always signal such file-list truncation from response fields. Flagged entries are always treated fail-safe as non-comparable; this limitation is documented in README/quickstart rather than inferred as a merge.

## GitLab Boundary and Reporting Compatibility

- All added access is read-only same-origin GET to the existing commit diff route; tokens remain header-only; cross-origin redirects are not followed; no repository/branch scan, MR-only discovery or other endpoint is introduced.
- Requests are sequential and share the rolling 3-starts-per-second limit, retries, timeouts and terminal-stop policy with all other reads.
- Existing CLI arguments, flags, config keys, Polish notice text, HTML layout, exit codes, timeout behavior and scope-privacy rules (never display `excludes`, full discovered project/branch list or `author_emails` aliases) remain intact except for the row merge/omission and advisory/gap additions explicitly specified. The 008 Advisories scope-visibility amendment from 010 continues to apply only to advisory path/branch/type/count entries.
- A merged row's HTML details use its representative's cached diff; suppressed duplicate detail payloads are not rendered.

## Live E2E Amendment (006)

- The `live_e2e` sandbox group ceiling is raised from 010's nine sandbox cases to **eleven sandbox cases**, from ten live cases to **twelve live cases** including the single `live_e2e_readonly` case, and from twelve to **fourteen collected nodes** in `tests/e2e/test_kuper_e2e.py` (two offline cases remain). Default selection still deselects both live groups; exact `KUPER_RUN_LIVE_E2E=1` remains the sole independent opt-in; no live calls occur in default verification or delivery.
- New 10th live case verifies cherry-pick content deduplication within one reporting period: create run-owned temporary branch/base evidence, author a qualifying commit on one run-owned branch, cherry-pick it onto another run-owned base branch, push normally (no force push, no shared/default/protected/pre-existing refs touched), and assert a complete exit-0 report with one collapsed row, a `duplicate_content_merged` advisory, earliest qualifying date, matching terminal/HTML output and guarded trace showing at most one `commit_diff` read per `(project_id, sha)` when `--report` is used.
- New 11th live case verifies rebase content deduplication with shifted hunk coordinates within one reporting period: prepare a run-owned base that inserts lines above the changed file, rebase the authored change onto it (new full identifier with shifted hunk headers), push the base and rebased change normally on run-owned branches, and assert the same single-row/duplicate advisory/complete exit-0 behavior and terminal/HTML parity.
- Both cases use existing 006 ownership, reconciliation, cleanup, credential hygiene, subprocess guard and evidence rules; no new force-push authorization, project setting change, scan or target is added. `specs/006-automated-live-e2e/spec.md`, `contracts/live-e2e.md`, `README.md`, selection-matrix diagnostics and quickstart record the new eleven/twelve/fourteen counts; the 010 contract's earlier counts remain historical and are superseded by this contract.
