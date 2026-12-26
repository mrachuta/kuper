# Data Model: Content-Based Commit Deduplication

## Unique Qualified Full-Identifier Record (provisional, run-local)

| Field | Constraints and use |
| --- | --- |
| `sha` | Lowercase 40-hex full commit identifier after qualification and instance-wide exact full-identifier deduplication; unique key within the run. |
| `project_id` | Representative project ID chosen by existing 001 exact-ID rules; used to fetch the commit diff for this unique SHA. |
| `repo_name` / `branch` | Representative `path_with_namespace` and branch from the existing exact-ID representative; used for row display, diff gap scope and advisory grouping before content merge. |
| `source` | Existing classification priority (`target`, `ordinary`, `source`) of the representative occurrence; retained internally to apply 001 precedence during content-group representative selection. |
| `earliest_timestamp` | Earliest qualifying push UTC timestamp among all occurrences of this full identifier; retained as a datetime for group-wide earliest-date computation and formatted `YYYY-MM-DD HH:MM` only for output. |
| `url` / `short_sha` / `message` | Existing representative occurrence display fields; never contain raw diff payloads, secrets or extra emails. |
| `row fields` | Existing result row shape (`sha`, `short_sha`, `repo_name`, `branch`, `date`, `url`, `message`, `diff`, `detail`, `project_id`); internal helper fields are stripped before returning the result. |
| Deduplication lifecycle | Created after qualification and exact-ID dedup; merged or retained by content phase; omitted on unverified deduplication diff; then detail phase assigns `diff`/`detail`. |

Zero or one provisional record => no deduplication diff reads. Two or more => content deduplication phase runs.

## Diff Payload Cache Entry (run-local memory)

| Field | Constraints and use |
| --- | --- |
| Key | `(project_id, lowercase sha)` exactly as the representative record's pair; one entry per unique qualified full identifier fetched for deduplication. |
| Value (success) | Complete validated list of diff entry objects after all same-origin pages of `GET /projects/{project_id}/repository/commits/{sha}/diff?per_page=100`; retained for the rest of the run. |
| Failure outcome | Fetch/validation error is not stored as usable content; the affected record is omitted with a coverage gap. No second fetch is attempted for that commit in the run. |
| Consumer 1 | Content classification/fingerprint during content deduplication. |
| Consumer 2 | Optional HTML detail rendering when `--report` is enabled; must reuse cache and start no request when present. |
| Single-commit path | Dedup skips cache population; the existing optional-detail phase may fetch once if `--report`; failure follows 002 (`detail unavailable`, complete unchanged). |
| Lifetime | In memory for one report run only; discarded at end; never persisted, logged or emitted. |

## Diff Entry Validation and Comparability Classification

The top-level response must be a JSON list (transport-enforced). Each entry is validated before classification:

| Entry field | Validation / normalization | On invalid type |
| --- | --- | --- |
| Entry itself | Must be a JSON object. | Fail closed: unverified commit diff gap + omit row. |
| `old_path`, `new_path` | Required strings; used verbatim in sorting and canonical metadata. | Fail closed. |
| `a_mode`, `b_mode` | `null` or string; retained as JSON null/string canonical metadata. | Fail closed. |
| `new_file`, `deleted_file`, `renamed_file` | Boolean; absent or `null` treated as false. | Fail closed if any other type. |
| `too_large`, `collapsed` | Boolean; absent or `null` treated as false (documented from GitLab 18.4; older instances omit). | Fail closed if any other type. |
| `diff` | String when present; missing, `null` or empty treated as empty textual diff. | Fail closed if number/list/object. |
| Other fields | Ignored (for example `generated_file`); never included in fingerprint or output. | — |

Classification order for a validated payload:

| Payload / entry condition | Comparability | Advisory / row outcome |
| --- | --- | --- |
| Entire list is `[]` (for example empty commit) | Non-comparable | Kept as its own row by full SHA; no advisory; coverage unaffected. |
| Any entry has `too_large == true` or `collapsed == true` | Non-comparable | Kept as own row; contributes unique SHA to `non_comparable_diff`; complete/exit 0. |
| Entry has empty/missing `diff` and is pure metadata-only: at least one of `renamed_file`, `new_file`, `deleted_file` true or `a_mode != b_mode`, and neither flag true | Comparable | Hashed using path/status/mode/flag metadata with empty diff text. |
| Non-metadata entry has missing or empty `diff` text | Non-comparable | Kept as own row; contributes to `non_comparable_diff`. |
| Non-metadata entry's normalized text has no hunk/content lines and matches a binary-difference notice (`Binary files ... differ`) | Non-comparable | Kept as own row; contributes to `non_comparable_diff`; never merged with another binary evidence payload. |
| All entries otherwise valid (normal textual hunks or metadata-only changes) | Comparable | Fingerprinted; eligible to merge with equal fingerprints. |

A payload failing entry validation or transport retrieval is a fetch failure, not a non-comparable row: gap + omission, incomplete/exit 1.

## Canonical Content Fingerprint

| Component | Rule |
| --- | --- |
| Ignored inputs | Full SHAs, parent SHAs, author/committer names/emails/timestamps, commit message, response order, any commit metadata. |
| Entry ordering | Ascending `(old_path, new_path, new_file, deleted_file, renamed_file)`; equal tuples tie-broken by canonical entry JSON so order is deterministic. |
| Used metadata | `old_path`, `new_path`, `new_file`, `deleted_file`, `renamed_file`, `a_mode`, `b_mode` (fixed JSON key order in serialization). |
| Diff text normalization | Convert CRLF (`\r\n`) to LF (`\n`); remove unified hunk coordinate header lines matching `@@ ... @@` (optional trailing context); preserve exact remaining line content, characters, blank lines and leading indentation. |
| Serialization | Compact UTF-8 JSON (`ensure_ascii=True`, sorted keys, fixed separators) of the ordered canonical entry list. |
| Digest | Lowercase hex SHA-256 of the serialized bytes; standard library `hashlib` only; deterministic across Python 3.9+ runs and platforms. |
| Lifetime | Run-local only; not persisted, shown in output, included in advisory records or used after the run. |

## Content Duplicate Group (run-local)

| Field | Constraints and use |
| --- | --- |
| `fingerprint` | Canonical SHA-256 of a comparable payload; group key. |
| Members | Unique provisional records with equal fingerprint across branches, repositories and forks; each contributes once even if it had multiple occurrences. |
| Representative | Member chosen by `(source priority target=0/ordinary=1/source=2, repo_name.lower(), branch, str(project_id), url, sha.lower())`, preserving 001 precedence and adding lowercase SHA final tie-breaker. |
| Displayed date | Earliest qualifying push UTC timestamp across all occurrences of all member full identifiers, formatted `%Y-%m-%d %H:%M`. |
| Output row | One row built from representative fields (`sha`, `short_sha`, `repo_name`, `branch`, `project_id`, `url`, `message`) and group earliest date; member fields remain available for advisory counting. |
| `duplicate_content_merged` contribution | `len(members) - 1` suppressed unique full identifiers attributed to representative's `(repo_name, branch)`; summed across groups sharing that key. |
| Non-comparable sibling rows | Never enter this group; stay separate rows. Fetch-failed records are omitted before grouping. |

## Advisory Record Extension (reuses 010 schema)

| `advisory_type` | Key | `occurrence_count` |
| --- | --- | --- |
| `duplicate_content_merged` | Kept representative row's `(path_with_namespace, branch)` | Positive integer = number of suppressed duplicate unique qualified full identifiers merged into representative rows on that key (sum of `group_size - 1` over groups with that representative key). |
| `non_comparable_diff` | Commit's representative `(path_with_namespace, branch)` after exact-ID dedup | Positive integer = size of the unique lowercase SHA set of non-comparable rows on that key; empty-list commits excluded; fetch-failed omitted commits excluded. |
| Existing `history_rewrite`, `rewritten_third_party_commits` | Unchanged 010 keys/counts | Unchanged. |

Common schema and constraints: fields `advisory_type`, `path_with_namespace`, `branch`, `occurrence_count`; sorted ascending `(path_with_namespace, branch, advisory_type)`; zero records omit the Advisories section; records never contain commit messages, author/committer emails, diff payloads, SHA lists or secrets; rendering applies 005 token redaction before HTML literal escaping; advisories never create gaps or alter completeness/exit.

## Deduplication Coverage Gap Record

| Field | Value / constraint |
| --- | --- |
| `stage` | `content deduplication` |
| `reason` | `unverified commit diff` |
| `scope` | `<path_with_namespace>@<branch> commit <short_sha>` for the affected provisional record (representative path/branch and short identifier); no full payload, raw entry values or secrets. |
| Description | Fixed safe text naming the failure category (transport/HTTP, decode, wrong shape, invalid entry structure, invalid pagination, or terminal throttling stop before fetch) and stating the commit was omitted from the report; comparison details are redacted under 005. |
| Consequence | Row omitted from `commits`; `status = incomplete`; exit 1; independently verified rows preserved; existing `request limit / terminal throttling stop` gap still added once when applicable. Not an advisory and not eligible for `non_comparable_diff`. |
| Terminal behavior | When transport terminal latch is set, no further diff reads start; each unverified remaining record gets its scoped gap and omission; existing latch evidence is preserved. |

## State and Phase Transitions

| Order | Phase | Adds / changes |
| --- | --- | --- |
| 1 | Qualification | Existing author/non-merge/MR/squash exclusion produces occurrences; unchanged. |
| 2 | Exact full-ID dedup | Produces unique provisional records with representative `(project_id, sha)`, source priority and earliest timestamp; unchanged output semantics. |
| 3 | Content dedup trigger | If `len(provisional) < 2`: skip all dedup diff reads. If `>= 2`: fetch per representative key, validate, classify; failures gap+omit, terminal stop omits remaining; valid rows stay. |
| 4 | Advisory accumulation | Comparable duplicate groups add `duplicate_content_merged` counts; non-comparable non-empty rows add unique SHAs to `non_comparable_diff`; empty-list rows add nothing. |
| 5 | Row projection | Merge comparable groups with earliest date/representative; keep non-comparable separate; sort surviving rows by existing `(repo_name, date, sha)`; sort advisories by 010 key. |
| 6 | Coverage finalization | Add existing terminal-stop gap if latched (once); compute `status` from all gaps (including new dedup gaps); existing optional detail phase runs only for surviving rows, reusing cache when present or preserving single-commit 002 failure semantics. |

## Result and Rendering Projection

| Surface | Projection |
| --- | --- |
| Collector result | Existing keys unchanged; `commits` contains one row per comparable content group plus separate non-comparable rows, with unverified dedup failures omitted; `gaps` gains commit-scoped dedup gaps; `advisories` gains the two types sorted with 010 records; `detail` remains `not_requested` / `available` / `unavailable` as applicable. |
| Terminal | Existing advisory section prints shared lines `ADVISORY [duplicate_content_merged] ...` / `ADVISORY [non_comparable_diff] ...`; existing gap lines show `GAP [content deduplication] <scope>: unverified commit diff - <description>`; verified-zero wording appears only when no rows, no gaps; exit 1 on any gap. |
| HTML | Existing 008 structure and Advisories section unchanged; both new advisory entries escaped/redacted; gaps rendered through existing gap alert; no new controls or layout; combined group row's details come from representative's cached diff; cached details reused without extra request. |
| Scope/privacy | Suppressed duplicate identifiers are not listed as rows or text beyond the advisory count; no secret, raw commit message, author/committer email, diff payload or credential appears; excluded projects produce no requests, gaps or advisories. |

## Live Harness Extension (verification-only)

| Element | Constraints |
| --- | --- |
| Case 10 (cherry-pick) | Normal pushes on run-owned temporary branches only: base branch, primary-authored commit on one run-owned branch, cherry-pick onto another run-owned base branch, normal advance push; verify complete one-row report, `duplicate_content_merged`, earliest date, terminal/HTML parity, guarded trace and at most one diff read per `(project_id, sha)`. |
| Case 11 (rebase shifted context) | Normal pushes only: second run-owned base with inserted lines shifting hunk coordinates, rebased copy of the same authored change, normal advance push; verify the shifted-context change still collapses to one row with `duplicate_content_merged` and complete exit 0. |
| Ceiling amendment | Raise 010's nine sandbox / ten live (one read-only) / twelve collected nodes to eleven sandbox / twelve live (one read-only) / fourteen collected nodes; default selection still deselects all live groups; exact `KUPER_RUN_LIVE_E2E=1` remains the sole gate; no new force-push allowance. |
