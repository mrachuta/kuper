# GitLab Read and KUPer Result Contract

This adds operational detail to the [004 specification](../spec.md) without replacing the [001 CLI](../../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML](../../002-html-commit-report/contracts/cli.md), or [003 configuration](../../003-local-yaml-config/contracts/config.md) contracts.

## GitLab boundary

The existing instance base path and `/api/v4` are retained. The only method is GET. The credential is sent only in `PRIVATE-TOKEN` on that origin. Do not follow redirects, add endpoints or use broad scans or repository comparisons.

| Existing route (relative to `/api/v4`) | Result used by KUPer |
| --- | --- |
| `/user` | Profile object for the authenticated account. |
| `/events` | Activity list with existing padded date filters followed by exact client-side UTC filtering. |
| `/projects/{id}` | Metadata object with a usable `path_with_namespace` for exclusion and scope. |
| `/projects/{id}/repository/commits` | Empty `ref_name=<before>..<before>` capability check, or complete `ref_name=<before>..<after>` result. Neither lookup uses the repository default as a substitute. |
| `/projects/{id}/repository/commits/{sha}/merge_requests` | Complete commit-scoped MR list, without date filtering. |
| `/projects/{id}/repository/commits/{sha}/diff` | Optional detail list, only for requested reports after coverage is finalized. |

A continuation must resolve to the original origin and route and preserve original logical filters, including the direct range or Activity date bounds, while advancing the server-supplied page position. Preserve original filter values omitted by a compatible sparse link; reject conflicting values, new scope-affecting filters, duplicate/conflicting parameters, malformed or cyclic targets and redirects. A query-relative link resolves against the current page; a root-relative link respects the actual configured API path. Do not infer pages from counts or replace failed later pages with partial results. Treat a decoded non-list as a shape failure, distinct from invalid JSON. A successful empty list is evidence only when pagination is complete.

## Degraded results

| Condition | Stage / reason or fatal outcome |
| --- | --- |
| Profile cannot be read or verified | Fatal, unsuccessful exit, no report and no subsequent collection. |
| Activity logical list fails | `activity / push activity unavailable` |
| Unusable event project ID | `discovery / missing project reference`; event ID or ordinal, no lookup from that event. |
| Missing or invalid push branch | `discovery / missing branch reference` or `discovery / invalid branch reference`; no lookup from that event. |
| Project metadata fails or path unusable | `project metadata / metadata unavailable` or `project metadata / missing project path`, respectively. |
| Complete nonempty capability probe or failed probe | `push evidence / push range API unsupported` or `push evidence / push range API unavailable` at `push range capability`, plus scoped `push range unverifiable` for affected pushes that reach the check. |
| Successful probe but actual range fails | `push evidence / unverified push range`, no partial rows from that lookup. |
| Equal valid tips with a declared count other than integer zero | `push evidence / contradictory equal-tip evidence`; no probe or range call solely from the event. An absent count or integer zero verifies an empty range locally. |
| MR logical list fails, including wrong top-level shape | `commit classification / commit classification unavailable` |
| Complete MR list has an invalid record or required field | `commit classification / malformed classification response` |
| Required collection hits a terminal throttle after profile success | Preserve triggering stage evidence and add `request limit / terminal throttling stop`; no more reads, preserve verified rows. |
| Optional details fail | Unavailable detail only. A terminal stop marks remaining requested details unavailable without changing rows or coverage. |

An invalid JSON failure uses the safe cause `invalid JSON response` under the applicable stage; never reproduce the decoder text or body. The CLI keeps the existing output, exit and artifact rules, including exit 1 for a coverage result with required gaps and no verified-zero message in that case. Existing rendering and credential protections apply to gaps as well as rows.

## Request policy

Use the existing profile and general timeouts, disabled adapter retries, and one shared rolling maximum of three request starts per second. A first 429 permits one retry for a usable `Retry-After` delay in the inclusive range 0-60 seconds; elapsed HTTP-dates count as zero. The retry remains subject to the gate. An unusable value, delay above the cap, or a second 429 latches a distinct terminal reason. The first terminal failure wins before any other validation or waiting on later reads. Ordinary read and decode errors do not latch or earn a retry.
