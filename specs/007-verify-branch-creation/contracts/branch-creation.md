# Contract: GitLab Branch-Creation Evidence and KUPer Result

This extends the [004 GitLab read/result contract](../../004-gitlab-compatibility/contracts/gitlab-compatibility.md) only for the bounded single-commit read needed by this feature. The [001 CLI](../../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML](../../002-html-commit-report/contracts/cli.md), and [005 redaction](../../005-redaction-contract/contracts/redaction.md) contracts otherwise apply unchanged. No new CLI flag, config key, report field or output mode.

## GitLab Boundary

- Read and filter the authenticated developer's Activity through the existing path. Only an eligible creation with explicit null or all-zero previous commit qualifies for zero or bounded corroboration. See [data model](../data-model.md) for the event and object fields.
- For a positive in-cap count, issue `GET /projects/{id}/repository/commits/{sha}` relative to the configured `/api/v4` base, with `stats=false`. Use the normalized positive project ID and validated full nonzero commit ID, never a branch or tag name. Expect a single JSON object; do not paginate this read.
- Count each required position, including the tip. Stop immediately on invalid or unavailable evidence, and never read the object beyond the last position. Count zero or an invalid count requires no commit object or classification read. No synthetic range probe, direct range, ref lookup, broad history search or MR search for creation membership. The existing per-commit MR classification is allowed only after membership is fully verified.
- Use the existing same-origin/no-redirect transport, timeouts, shared request gate, retry and terminal-stop policy, and token handling. The 20-position cap does not replace the request-rate limit or redefine retry accounting.

## Report Outcomes

| Evidence | Observable result |
| --- | --- |
| Valid integer zero | No rows or gap from this event. If the run is otherwise complete and empty, report verified zero and return 0. |
| Fully verified positive count | Consider exactly the verified candidates under existing qualification rules. Report eligible original contributions with the Activity push time, subject to existing deduplication. |
| Invalid count, premature root, repeated object, required multi-parent object, malformed or unavailable object | Scoped `push evidence / unverified branch creation`. Credit no occurrence from the event, even when some objects verified. Keep independently verified rows, return 1, and never claim verified zero. |
| Required object lookup hits terminal throttle | Same scoped creation gap plus the existing terminal request-limit outcome. Make no further reads. |
| Classification fails after the entire span verifies | Existing commit classification gap; nothing credited from the unclassified occurrence. It is not a failure of creation membership. |

Terminal and requested HTML agree on rows and coverage under the existing publication rules. Use fixed safe diagnostic descriptions, existing credential checks, and safe rendering for scope text. Never include a raw response or decoder excerpt.
