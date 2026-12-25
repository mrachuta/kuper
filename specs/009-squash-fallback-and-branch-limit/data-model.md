# Data Model: Squash/Merge Fallback and Expanded Branch-Creation Limit

## Branch-Creation Push

| Field | Constraints and use |
| --- | --- |
| Event ID or ordinal, project ID, branch | Existing discovery, scope and exclusion values; used to identify affected events in gaps. |
| Activity timestamp | Existing UTC-normalized event time; determines period eligibility and dates verified occurrences. |
| Creation action and previous commit | Unchanged from 007: `created` plus explicitly null or full all-zero `commit_from`; existing deletion and invalid-tip precedence. |
| Pushed tip | Full nonzero 40-hex `commit_to`; first requested commit object. |
| Declared count | Track raw value and presence. Integer 0 is verified zero with no reads; integers **1-30** require the bounded corroborated walk; missing, null, boolean, decimal, string, negative, or 31+ values are rejected with `unverified branch creation` and no reads. |

## Bounded Commit Object (unchanged 007 rules, extended span)

- `id`: full nonzero 40-hex identifier matching the requested ID case-insensitively; canonical comparison detects repeated identifiers.
- `author_email`: usable string containing `@`; non-matching authors are filtered only after the walk succeeds.
- `parent_ids`: explicit list of full nonzero identifiers; exactly one parent except a root allowed only at the final required position; reject multi-parent objects, malformed links and repeated/cyclic ancestry within the walk.
- Reporting fields: `short_id`, `message`/`title`, `web_url` consumed by the existing occurrence model; full `message` is also the input for fallback reference parsing on the occurrence path.
- Span size is exactly the accepted `commit_count`; no read beyond the final required position; the whole span is staged until verified or discarded atomically.

## Occurrence Evidence and Trigger State

A verified candidate or range entry becomes an eligible occurrence candidate before classification. Only candidates that pass all of these gates enter the fallback:

| Gate | Requirement | If not met |
| --- | --- | --- |
| Author qualification | `author_email` is an accepted developer email (never `committer_email`). | Existing skip; no classification or detail read. |
| Commit-scoped MR list | Request succeeded with a completely fetched decoded empty list `[]`. | Non-empty list keeps existing generated-match behaviour; failed/malformed list keeps existing classification gap; no fallback. |
| Parent count | Fewer than two parents (not a merge commit). | Existing multi-parent merge exclusion; no fallback. |
| Message reference | Full message contains at least one valid default merge-request reference. | Normal non-generated commit handling; no extra read. |
| Terminal state | No terminal throttle latch is active. | Existing terminal-stop handling; no further reads. |

## Message Merge-Request Reference

| Field | Constraints |
| --- | --- |
| Literal wording | Case-sensitive `See merge request ` immediately followed by path and `!iid` in the full decoded message, including multiline bodies. |
| `path_with_namespace` | Non-empty project path without whitespace or `!`; used verbatim for URL encoding and as part of the lookup cache key and gap description. |
| `iid` | Positive decimal merge-request number; normalized numerically so leading zeros denote the same IID. Zero or non-numeric text is not a reference. |
| Reference set | First five distinct references in one message in message order are verified; deduplicated per commit. Verification stops once a valid lookup matches the commit's full ID; a failure before a match short-circuits remaining lookups for that commit unless already cached; later references are not verified. |
| Message field | Full decoded `message` must be present and a string on a fallback-eligible commit; missing or non-string values fail closed with scoped `commit classification / malformed classification response` naming `message` without echoing its value, leaving the occurrence uncredited. |

## Merge-Request Detail Record and Cache

| Field | Constraints and use |
| --- | --- |
| Lookup key | `(path_with_namespace, normalized iid)` per run; both valid and failed outcomes cached so repeated references start no new request. |
| Request | Single same-origin GET `/projects/<url-encoded-path>/merge_requests/<iid>` through the existing transport, subject to shared 3-starts-per-second gate, retry and terminal-stop policy. |
| Response shape | One JSON object; a transport, decode, HTTP or non-object failure is `commit classification unavailable`. |
| Required fields | Both `merge_commit_sha` and `squash_commit_sha` keys must be present; each value must be explicit null or a full 40-hex identifier (case-insensitive). Missing, blank, short, non-hex or wrong-type values are `malformed classification response`; no key is treated as null. |
| Match | Case-insensitive full-ID equality of either field with the candidate commit's full ID. |
| Optional fields | Source/target branches, title, state and other MR fields are ignored; not evidence and not gaps. |

## Classification and Outcome States

| State | Transition and observable result |
| --- | --- |
| Normal candidate | Base list empty, no valid reference, or all valid lookups present with neither field matching -> existing okay classification, commit remains eligible subject to other rules. |
| Generated candidate | Any valid referenced MR has either required field matching the commit's full ID (case-insensitive) -> excluded as generated, no gap, report may stay complete. |
| Lookup unavailable | HTTP/network/decode failure or non-object response -> fail closed: occurrence not credited, scoped `commit classification / commit classification unavailable` gap, report incomplete, exit 1. |
| Lookup malformed | Object missing or invalid required field -> fail closed: occurrence not credited, scoped `commit classification / commit classification malformed` response gap, report incomplete, exit 1. |
| Malformed message | Fallback-eligible commit with missing or non-string `message` field -> fail closed: occurrence not credited, scoped `commit classification / malformed classification response` gap naming `message` without echoing its value, report incomplete, exit 1. |
| Terminal throttle | Existing terminal latch during a detail read -> triggering gap plus `request limit / terminal throttling stop`, no further reads, incomplete result, verified rows preserved. |
| Non-triggering candidate | Author non-match, merge commit, non-empty list, failed/malformed list, or message without reference -> baseline behavior unchanged, no fallback detail request. |

Independently verified occurrences from other pushes remain; an excluded or failed occurrence does not invalidate unrelated rows. Creation-push and range-push date, branch-label, full-ID deduplication and output rules are unchanged. See the [interface contract](contracts/squash-fallback.md) for wire and report details.
