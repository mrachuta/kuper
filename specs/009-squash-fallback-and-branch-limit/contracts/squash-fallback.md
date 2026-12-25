# Contract: Squash/Merge Fallback and Branch-Creation Limit

This extends the [004 GitLab read/result contract](../../004-gitlab-compatibility/contracts/gitlab-compatibility.md) and amends the [007 branch-creation contract](../../007-verify-branch-creation/contracts/branch-creation.md) for one kind of second-stage merge-request read and for the higher branch-creation count ceiling. The [001 CLI](../../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML](../../002-html-commit-report/contracts/cli.md), [005 redaction](../../005-redaction-contract/contracts/redaction.md), and [008 report](../../008-report-template-redesign/spec.md) contracts otherwise apply unchanged. No new CLI flag, config key, report field, gap type or output mode.

## GitLab Boundary

- Retain the configured instance base path and `/api/v4`; only GET is allowed; the credential is sent only as `PRIVATE-TOKEN`; redirects are not followed; no cross-origin target is requested.
- Branch-creation verification under 007 uses the same `GET /projects/{id}/repository/commits/{sha}?stats=false` single-object read, now for integer counts 1-30 inclusive. Count 0 still needs no commit read; 31 and all malformed counts need no read.
- A second-stage read is permitted only when all trigger gates hold: accepted author email, fewer than two parents, commit-scoped merge-request list succeeded as `[]`, and the full commit message contains a valid default reference. The read is:

  ```text
  GET /projects/<url-encoded-path>/merge_requests/<iid>
  ```

  relative to the configured API base, with the complete `path_with_namespace` percent-encoded (slashes as `%2F`) and no extra project or user lookup. The read is not paginated and starts no request when the same `(path, iid)` result is already cached in the run.
- The existing same-origin/no-redirect transport, JSON decode and object-shape rules, shared rolling maximum of three request starts per second, retries, terminal-stop latch, timeouts and token handling apply to this read exactly as to other reads.
- No range probe, branch/ref lookup, repository history scan, merge-request discovery list, or diff read is added for this feature. `GET /projects/{id}/repository/commits/{id}/diff` remains optional and only after coverage is finalized for requested reports.

## Message Reference

- Inspect the commit's full decoded `message` for the case-sensitive literal default GitLab wording `See merge request <path_with_namespace>!<iid>`.
- `<path_with_namespace>` is a non-empty project path with no whitespace or `!`; `<iid>` is a positive decimal merge-request number compared numerically.
- All distinct matching references in the message are candidates, bounded to the first five unique references in message order; verification stops at the first valid lookup that matches the commit's full identifier and later references are not requested. The full decoded `message` field must be present and a string on a fallback-eligible commit; a missing or non-string `message` fails closed with the existing `commit classification / malformed classification response` gap naming the `message` field without echoing its value. Non-matching text, malformed path or number, zero number, custom message templates, and manually edited wording produce no reference and no detail read.

## Validation and Outcomes

| Evidence | Observable result |
| --- | --- |
| No valid reference, or valid lookups where neither required field matches | Treat as normal non-generated commit under existing eligibility and date rules; no gap from the fallback. |
| Valid lookup, `merge_commit_sha` or `squash_commit_sha` equals commit full ID (case-insensitive) | Exclude that occurrence as generated; no gap. Verification stops at the first matching valid lookup and later references are not requested. |
| `message` missing or not a string on a fallback-eligible commit | `commit classification / malformed classification response` scoped to the affected push with the commit identified, naming the `message` field without echoing its value; occurrence not credited; report incomplete, exit 1. |
| HTTP error, network/JSON decode failure, or non-object single-MR response | `commit classification / commit classification unavailable` scoped to the affected push with the commit identified; occurrence not credited; report incomplete, exit 1. |
| Object missing `merge_commit_sha` or `squash_commit_sha`, or either value blank, short, non-hex, non-string or wrong type | `commit classification / malformed classification response` scoped the same way; occurrence not credited; report incomplete, exit 1. Diagnostic identifies the field without echoing its raw value. |
| Any verified lookup among the first five unique references fails before a match | Fail closed as above; no further uncached lookup for that commit; cached outcomes start no request; later references are not verified. |
| Terminal throttle during a lookup | Preserve triggering gap and add `request limit / terminal throttling stop`; make no further reads; preserve independently verified rows; incomplete result. |
| Non-triggering commit | Author non-match, merge commit, non-empty commit-scoped MR list, failed/malformed list, or message without reference keeps baseline behavior and makes no detail read. |

Both required fields are validated strictly on the single object exactly as on list records: missing keys are not null, both null is valid, and a full match regardless of hex case excludes the commit. Failures preserve independently verified rows, terminal and requested HTML agree on rows/coverage/scope, and no verified-zero wording is shown on an incomplete result. Diagnostics use fixed safe descriptions under the redaction and HTML protections.

## Branch-Creation Count Amendment

- Replace the 007 inclusive positive count ceiling of 20 with **30**.
- All other 007 invariants remain: explicit null or all-zero 40-hex `commit_from`, valid nonzero 40-hex `commit_to`, exact single-parent walk of the declared length, root allowed only at the final required position, no repeated identifiers, strict `parent_ids` validation, valid `author_email` containing `@`, no read beyond the final required position, atomic staging, and `unverified branch creation` gap with zero credited commits from the event on any failure or invalid count.
- Count 0 remains verified zero with no reads. Count 31, missing, null, boolean, decimal, string and negative values produce the scoped gap without reads.

## Documented Boundaries and Residual Limitations

- Ownership qualification remains `author_email`-only; `committer_email` is never used.
- Discovery remains Activity push events with observed-push UTC dates; merge-request-only scans and repository-history scans are not added. Commits authored by the developer but pushed exclusively by another person, bot or CI remain outside discovery and are documented as a limitation.
- Local `git merge --squash` with no merge request, and generated squash/merge commits whose messages were manually edited so neither the API association nor a GitLab message reference exists, cannot be detected and may still be treated as normal commits; project documentation must state these limitations.
- GitLab.com and self-managed GitLab 16+ compatibility is targeted; live behavior is verified only through explicitly authorized opt-in scenarios.
