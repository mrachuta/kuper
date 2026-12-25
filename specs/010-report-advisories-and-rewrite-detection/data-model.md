# Data Model: Report Advisories and Rewrite Detection

## Advisory Record

| Field | Constraints and use |
| --- | --- |
| `advisory_type` | One of `history_rewrite` or `rewritten_third_party_commits`. |
| `path_with_namespace` | Trimmed project path from succeeded project metadata; never an excluded project; used for deduplication, sort and display. |
| `branch` | Validated branch label from the qualifying Activity push; used for deduplication, sort and display. |
| `occurrence_count` | Positive integer occurrence count; for `history_rewrite` the number of qualifying confirmed non-fast-forward rewrite pushes for the key; for `rewritten_third_party_commits` the number of unique third-party commit identifiers observed for the project and branch. |
| Deduplication key | `(advisory_type, path_with_namespace, branch)`; duplicate observations collapse into one record. |
| Sort key | Ascending `(path_with_namespace, branch, advisory_type)` in the collector result and all rendered output. |
| Exclusions | Never contains raw commit messages, author or committer email addresses, response payloads, credentials or secrets. |

A run with no records returns an empty `advisories` collection and renders no Advisories section in terminal or HTML. Advisories are independent of `gaps` and of `status`.

## Advisory Accumulators (run-local)

| Accumulator | Key | Value / transition |
| --- | --- | --- |
| History-rewrite counts | `(path_with_namespace, branch)` | Integer initialized absent/0; a qualifying push receives a confirmed rewrite outcome from the reverse-range check and increments by one. A cached confirmation for another qualifying push still increments for that push. |
| Third-party unique identifiers | `(path_with_namespace, branch)` | Set of lowercase full commit identifiers; each valid excluded third-party commit whose committer matches an accepted identity adds its identifier. `occurrence_count` is set size. Re-observing the same identifier in the same project and branch adds nothing; another branch has a separate set. |
| Emitted advisories | Full deduplication key | Projected from the accumulators at result assembly; `history_rewrite` count applies when count > 0, third-party count applies when set non-empty, then sorted. |

## Reverse-Range Check

| Field | Constraints and use |
| --- | --- |
| Trigger | Qualifying push with distinct valid nonzero 40-hex `before`/`after` tips, non-excluded project with successful metadata, supported range API probe, successful forward `before..after` range, and no triggered terminal throttling stop. |
| Request | `GET /projects/{id}/repository/commits` with `ref_name=<after>..<before>` and `per_page=1`, single page, same-origin, read-only, no redirects, only `PRIVATE-TOKEN` header, shared 3-starts-per-second gate, retry and terminal-stop policy, sequential. |
| Page completeness | Non-empty decoded JSON list confirms rewrite on first page without reading continuation. Empty decoded list confirms fast-forward only when no usable continuation remains; an empty page advertising a continuation or a malformed/unusable continuation is a failure. A non-list decoded response, decode error, HTTP/transport error is failure. |
| Cache | Per-run map keyed by `(project_id, after, before)` (canonical lowercase tips) storing success (`rewrite` or `fast_forward`) and failure outcomes; cached entries start no request. Repeated qualifying push events reuse cached outcomes; cached confirmation still increments that event's advisory. |
| Outcome | `rewrite` -> increment `history_rewrite` advisory for `(path_with_namespace, branch)`, coverage unchanged complete if no gaps. `fast_forward` -> no advisory, no gap. Failure -> existing `push evidence / unverified push range` coverage gap scoped to affected push/event, report incomplete, exit 1, no rows credited from the reverse check; cached failure repeats gap without request. Terminal throttle during read follows 004 latch/stop and existing terminal-stop gap. |
| Skipped paths | Equal-tip pushes, deletions, branch creations, invalid/zero tips, excluded projects, failed metadata, failed/unsupported probe, failed forward range (only its existing gap), or after terminal stop -> zero reverse-range requests and no reverse advisory/gap. |

## Third-Party Rewritten Commit Occurrence

| Condition | Required evidence / observable result |
| --- | --- |
| Valid verified commit in inspected evidence | Commit entry comes from a successfully verified `before..after` range (entry fields validated as today) or a completely verified 1–30 branch-creation walk (all staged objects validated before inspection). |
| Author matched | `author_email` case-insensitively matches an accepted author identity -> existing qualification/classification/inclusion path unchanged; no third-party advisory. |
| Author not matched, committer matched | `author_email` not in accepted identities; `committer_email` is a string containing `@` whose stripped lowercase value is in accepted identities -> commit remains excluded, record unique canonical commit identifier in the project+branch set. No coverage gap, status remains complete. |
| Author not matched, committer unusable | `committer_email` missing, null, non-string, blank or lacking `@`, or not in accepted identities -> skip advisory detection for that commit, no coverage gap, no advisory. |
| Author malformed | Existing strict `author_email` validation from 001/007/009 remains unchanged: range entry yields existing gap, creation walk invalidates the event with existing `unverified branch creation`; no advisory from the invalid entry. |
| Failed creation walk | Only existing `unverified branch creation` gap is emitted; zero commits and zero third-party advisories from that event. |
| Qualification boundary | `committer_email` never qualifies inclusion; commit stays excluded. Detection adds no API reads. |

## Result and Rendering Projection

Collector result gains `advisories: [AdvisoryRecord, ...]` sorted deterministically. Existing `commits`, `gaps`, `status`, `detail`, `period` and `scope` are unchanged; `status` is still computed solely from `gaps`.

| Surface | Projection |
| --- | --- |
| Terminal | If advisory list non-empty, print a dedicated `Advisories` section after coverage status/gap lines and before commits/zero-match output; each entry uses the shared canonical line `ADVISORY [<advisory_type>] <path_with_namespace> @ <branch>: <occurrence_count>` in result order. Omit entirely when empty. |
| HTML | If advisory lines non-empty, renderer emits one informational `<section class="advisory-section">` with heading `Advisories` and one escaped, redacted list item per shared line, visually distinct from the red incomplete `coverage-alert`; slot `report_advisories` is renderer-built raw HTML, defaults empty and cannot be overridden by metadata injection. Omit section when empty. |
| Verified-zero | A complete run with zero commits, zero gaps and advisories retains `No qualifying commits found within the verified scope.`, renders the Advisories section in both outputs, shows no commit detail controls, and exits 0. |
| Scope amendment | Advisory section may show affected `path_with_namespace`, `branch`, type and count even when that repository has zero included commit rows; it never lists `excludes`, all discovered projects/branches, or `author_emails` aliases. |
| Earlier commits | Previously verified occurrence rows and earliest qualifying push dates remain in `commits` unchanged after a later force-push; content deduplication remains out of scope (011). |

## Live Harness Extension (verification-only)

| Element | Constraints |
| --- | --- |
| Force-push live operation | Run-owned branch only (`refs/heads/kuper-e2e/<run-id>/...`), confirmed absent of default/protected/preexisting status and current head equal to expected prior tip; push uses explicit lease/expected tips; ledger records `update_ref` with expected prior and result; reconciliation confirms new head by fresh GET. Rejected for any other ref/option. |
| Rewritten third-party live setup | Normal branch advance with a commit authored by a non-primary email and committed by the primary accepted email via existing `_commit_files` identity overrides; no force needed. |
| Contract ceiling | Two new sandbox cases (8th and 9th), nine sandbox cases total and ten live cases including the single read-only case; noted in 010 contract, 006 amendment, README, quickstart and selection-matrix offline regression. |
