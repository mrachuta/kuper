# Research: Content-Based Commit Deduplication

**Date**: 2026-12-25 | **Baseline**: `develop` at `fff7d21`

## Amendment boundary and pipeline placement

**Decision**: Perform content deduplication as a distinct phase inside `KuperService.get_gitlab_commits` after qualification (author match, non-merge rule, MR/squash exclusion including the 009 fallback) and after existing exact full-identifier deduplication across the instance, but before coverage status and optional detail rendering. Build provisional per-SHA records that retain the representative `(project_id, sha)`, source priority and earliest qualifying push timestamp. Only when two or more unique qualified full identifiers remain, fetch deduplication diffs. Zero or one unique identifier performs no deduplication diff reads; a single commit with `--report` keeps the existing optional-detail request and 002 failure behavior. Excluded projects have already been removed before any occurrence collection, so they cannot trigger diff reads.

**Rationale**: The fix order is fixed by the spec and avoids diff reads when no merge is possible. Keeping provisional per-SHA metadata allows a content group to reuse 001 representative precedence and compute the earliest date across all genuine occurrences without changing qualification or exact-ID dedup.

**Alternatives considered**: Fetching diffs during the push loop (would waste reads for non-qualified or exact-duplicate commits); fetching after optional details (would let dedup change rows after details were rendered and duplicate requests); merging before exact full-ID dedup (would lose the representative `(project_id, sha)` and break 001 priority semantics); applying dedup across saved runs (violates statelessness/cross-period independence).

## Diff retrieval, pagination and per-run cache

**Decision**: Reuse `GitLabTransport.get_paginated` for `GET /api/v4/projects/{project_id}/repository/commits/{sha}/diff` with `params={"per_page": 100}`. Existing transport code already enforces same-origin/no-redirect requests, header-only token, JSON/list shape validation, validated continuation links that preserve route/filters, the shared 3-request-starts-per-second gate, `Retry-After` and terminal-stop policy, and sequential execution. Store successful complete diff payloads in a run-local dictionary keyed `(project_id, lowercase sha)`. Each unique qualified SHA is fetched once using its representative project. The optional-detail phase checks this cache first; a single-commit run that skipped dedup fetches through the existing path and can also populate the cache. Failed fetches are not cached as usable payloads; the failed commit is omitted.

**Rationale**: The diff route and paginated transport already satisfy every request boundary in 004; duplicating request logic would risk bypassing pagination or rate rules. A single keyed cache satisfies both the once-per-SHA rule and `--report` reuse with no second request, while keeping memory bounded to one run's commit diffs.

**Alternatives considered**: Direct requests or a new transport helper (duplicates origin/pagination/rate/terminal logic); using `git show`/patch-id subprocesses (adds executable dependency and metadata variance); persistent cross-run cache (violates statelessness and can hide history changes); caching failure responses as successful payloads (would make failures silently disappear); refetching for `--report` (violates the single-request-per-key requirement).

## Canonical normalization and entry validation

**Decision**: Implement pure standard-library helpers in `src/kuper/content_dedup.py`. Validate the top-level list is already guaranteed by the transport; validate each entry is an object with string `old_path`/`new_path`, `None` or string `a_mode`/`b_mode`, boolean-or-absent `new_file`/`deleted_file`/`renamed_file`/`too_large`/`collapsed`, and `diff` string when present (missing, `None` or empty treated as empty text). Any wrong entry type or field type raises a classification failure that maps to the fail-closed gap. Unknown fields (including `generated_file`) are ignored. For each entry normalize diff text by converting `\r\n` to `\n`, removing lines matching the unified hunk coordinate header shape (`@@ ... @@`, optional trailing context), and preserving every other character, line and leading indentation exactly. Sort entries by `(old_path, new_path, new_file, deleted_file, renamed_file)`, with the canonical entry JSON as a deterministic tie-breaker for entries sharing that tuple. Serialize the sorted list as compact JSON with fixed metadata keys (`old_path`, `new_path`, `new_file`, `deleted_file`, `renamed_file`, `a_mode`, `b_mode`, `diff`), encode UTF-8 and hash with `hashlib.sha256(...).hexdigest()`. Commit metadata never enters the representation.

**Rationale**: The spec fixes the normalization fields and digest algorithm. JSON framing prevents delimiter collisions between paths, modes and diff text, sorted keys/entries make ordering deterministic, and preserving all non-header text protects whitespace-sensitive languages. Standard-library regex/hash/JSON meets the Python 3.9+ and no-new-dependencies constraints.

**Alternatives considered**: `git patch-id` (external command, parent/hunk behavior not controllable and adds runtime dependency); stripping all whitespace or indentation (collides Python changes); hashing raw file order (GitLab order differences would prevent merges); hashing only hunk bodies without paths/flags (could merge changes across different files); using Python `hash()` (randomized and non-reproducible).

**Non-comparable classification decision**: In order: an empty diff list `[]` is non-comparable with no advisory; any entry with `too_large is True` or `collapsed is True` is non-comparable with advisory; a pure metadata-only entry (empty/missing textual diff and at least one of `renamed_file`, `new_file`, `deleted_file` or `a_mode != b_mode`, with neither flag) remains comparable using its metadata; any non-metadata entry with empty/missing textual diff is non-comparable with advisory; an entry whose normalized textual diff has no hunk/content lines and matches a binary-difference notice (`Binary files ... differ`) is non-comparable with advisory; all other entries are comparable. This keeps rename/mode/empty-file changes comparable while never merging binary or flag-suppressed content. GitLab's public Commits API documents `collapsed` and `too_large` response booleans from GitLab 18.4 and a response example with `diff`, paths, modes and flags; older supported instances omit those flags, so absent means false.

**Residual limitation**: GitLab's diff-limit documentation notes that diff endpoints can stop returning additional files when configured limits are exceeded; a truncated file list cannot always be proven from response fields alone on older versions without `collapsed`/`too_large`. This is recorded as a documented limitation; flagged entries are handled fail-safe as non-comparable.

## Merge, representative and date rules

**Decision**: Group comparable provisional records by SHA-256 fingerprint across all rows. A group of one row remains unchanged. A group of two or more chooses the kept representative by the existing 001 comparator extended with the final lowercase `sha` tie-breaker: `(source_priority target=0/ordinary=1/source=2, repo_name.lower(), branch, str(project_id), web_url, sha.lower())`. The merged row keeps the representative's repo, branch, project, URL, short identifier and subject, and its date is the minimum qualifying push timestamp UTC across all occurrences of all member full identifiers. Each group records suppressed count `group_size - 1` in `duplicate_content_merged` using the representative row's `(repo_name, branch)`.

**Rationale**: Preserving source priority and earliest timestamp alongside provisional rows exactly matches 001 precedence and spec date semantics. Counting unique suppressed full identifiers follows the unique-qualified-SHA rule and avoids double-counting repeated occurrences.

**Alternatives considered**: Recomputing from raw occurrences after merge (complex; would need to preserve all occurrence data and can select a different representative if comparator changes); using the row date string as timestamp source (minute precision only); summing group sizes across keys without grouping by representative key (wrong counts); showing every member SHA (violates one-row and advisory-only disclosure rule).

## Fail-closed diff failures and terminal stopping

**Decision**: Any deduplication-required diff fetch failure (`GitLabTransportError`: HTTP, network, decode, wrong top-level shape, invalid continuation, terminal stop) or invalid entry structure records a gap with stage `content deduplication`, reason `unverified commit diff`, scope `<path_with_namespace>@<branch> commit <short_sha>`, and a safe description without payload values, then omits that row. Other independently fetched rows continue when no terminal stop is latched; their verified dedup proceeds. If a terminal stop is latched before or during the dedup loop, no further diff reads start, every row still needing verification is omitted with its gap, and the existing post-loop `request limit / terminal throttling stop` gap is added once before computing status. The existing optional-detail phase is unchanged for surviving rows and for single-commit report-only failures (`detail unavailable`, complete coverage). A failed/omitted commit contributes neither advisory type.

**Rationale**: Dedup now affects membership, so an unverified diff must be treated like unverified range evidence. Reusing the generic gap collection preserves exit 1, incomplete rendering and redaction without new output modes. Omitting each affected commit before status prevents an unverified duplicate from entering the KUP report.

**Alternatives considered**: Retaining the row with `detail unavailable` during dedup (violates fail-closed membership); treating fetch failure as non-comparable and keeping the row (would make an unverified commit look verified); recording one aggregate gap without identifying affected commits (weak scoping); retrying the diff automatically (violates request budget and terminal stop); failing the entire run with no partial verified rows (spec preserves independently verified rows).

## Advisory collection and output reuse

**Decision**: Extend `_AdvisoryLedger` with `duplicate_content_merged` summed per representative `(path, branch)` and `non_comparable_diff` backed by a set of unique lowercase SHAs per representative `(path, branch)`. Reuse existing record schema (`advisory_type`, `path_with_namespace`, `branch`, `occurrence_count`), sort `(path_with_namespace, branch, advisory_type)`, and existing CLI/HTML advisory rendering and redaction; no new template section or layout is needed. Empty-list commits are excluded from `non_comparable_diff`; failed omitted commits are never recorded as advisories. Advisories remain non-fatal: only the new unverified-diff gaps affect completeness.

**Rationale**: 010's schema and generic renderer already implement parity, redaction, literal escaping and empty-section omission. Extending the ledger keeps counts consistent and prevents confusion between advisories and gaps.

**Alternatives considered**: Adding a new result collection or HTML section (breaks 010 contract); storing advisory text from the diff payload (risks leaking content); counting occurrences instead of unique SHAs (violates counts); recording non-comparable commit identifiers in output (over-discloses beyond path/branch/type/count).

## Test doubles, fixtures and affected regression expectations

**Decision**: Change `FakeGitLab`'s default `/diff` response from an identical `+a` entry to `[]` (empty list → non-comparable, no advisory, no merge), so existing multi-commit fixtures do not silently collapse or emit advisories. Add explicit `add_diff` fixtures and diff-read recording/paginated/failure/shape options in `support.py`. Add a focused `tests/unit/test_content_deduplication.py`. Audit existing tests that assert no diff requests for multi-commit runs, exact call totals/order, terminal throttling during details, and `--report` diff count; update them to reflect the explicit amendment (for example, multi-commit no-report runs now issue deduplication diff reads; single-commit report-only detail failures still stay complete; multi-commit dedup failures now yield gaps/omission). Preserve all assertions whose intent is covered by the amendment boundaries rather than removing coverage. Existing `tests/e2e/test_offline_reporting_e2e.py` rate-window and full-pipeline fixtures with one unique identifier remain no-dedup-diff cases.

**Rationale**: The default payload would otherwise make unrelated legacy commits identical; an empty list preserves their separate rows without advisories, matching the spec's empty-list rule. Explicit fixtures are needed to prove both merge and non-merge behavior. Many legacy traces encode the old "no diffs without `--report`" invariant, which this feature explicitly amends, so they must be revised where the new behavior is legitimate.

**Alternatives considered**: Keeping identical default payload and isolating each old test with unique diffs (large fixture churn and easy to miss one); making all default diffs distinct `+sha` content (would add comparable rows and change every old trace similarly); suppressing dedup under test flags (violates contract and hides defects); deleting conflict tests (loses regression coverage).

## Live e2e amendment (006)

**Decision**: Add two new `live_e2e` sandbox cases in `tests/e2e/test_kuper_e2e.py`, numbered 10 and 11, using only normal pushes to run-owned temporary branches (no force push, no remote history rewrite, no new write primitive). Case 10 (cherry-pick) creates a run-owned base branch, commits a known primary-authored change on one run-owned branch, then cherry-picks that commit onto another run-owned base branch and pushes it normally; verify both qualifying pushes are discovered within one period, one content row remains, a `duplicate_content_merged` advisory appears in terminal and HTML, coverage is complete with exit 0, and guarded traces show at most one diff read per `(project_id, sha)`. Case 11 (rebase with shifted context) prepares a second base that inserts lines above the changed file, rebases the same authored change onto it so hunk coordinates shift, pushes the resulting new commit and its run-owned base normally, and verifies the same collapsed row/advisory/date behavior. Amend the 006 ceiling from 010's nine sandbox / ten live / twelve collected nodes to **eleven sandbox / twelve live (including one read-only) / fourteen collected nodes**, update `specs/006-automated-live-e2e/spec.md` and `contracts/live-e2e.md`, `README.md`, the active 006 diagnostics and `test_live_harness_offline.py` expectations (including `live_e2e` selection 11 and the 14-node union). Existing 010 contract text remains historical; the 011 contract is the governing amendment.

**Rationale**: Normal pushes to distinct run-owned branches produce distinct full SHAs with the same content without requiring an additional force-push authorization. They still exercise Activity discovery, range verification, diff fetch/pagination, canonicalization and reporting end-to-end, and `--report` cache reuse can be checked with existing guarded trace fields (`commit_diff` with project and commit IDs). A shifted-hunk rebase is the key live scenario for normalization.

**Alternatives considered**: Folding both into one existing case (overloads cases and makes attribution unclear); local-only SHA rewriting without pushing (would not produce observable Activity evidence); using force-push in additional cases (requires widening 010's narrow single-case allowance and adds risk); silently exceeding the 006 ceiling (forbidden by the governing contract). Live execution remains pending/unverified until separately authorized.

## Planning evidence

**Baseline commands and results** (cached dependencies, scratch output, live opt-ins unset; pre-change baseline, not feature verification):

```bash
cd /workspace/python/kuper
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan011/tmp_full

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan011/tmp_focused \
  tests/unit/test_report_details.py tests/unit/test_report_html_safety.py tests/e2e/test_live_harness_offline.py
```

- Focused baseline: **169 passed** in 27.44s.
- Full offline baseline: **944 passed, 10 deselected** in 45.76s.
- Collect-only baseline with dummy opt-in: `-m live_e2e` → **9/12 collected (3 deselected)**; `-m live_e2e_readonly` → **1/12 collected (11 deselected)**; unfiltered `tests/e2e/test_kuper_e2e.py` → **12 collected**.
- Not run: Black, isort, pylint, mypy, browser report review, and all credentialed/live tests. No failures observed in the offline runs above. No live GitLab requests were made; documentation evidence comes from the public GitLab docs search results cited below.

## Sources

- Repository source inspected during planning: `src/kuper/gitlab_activity.py` (`get_gitlab_commits`, occurrence/classification flow, result and detail phases, `format_diff`, `_AdvisoryLedger`), `src/kuper/gitlab_transport.py` (`get_json`, `get_list_page`, `get_paginated`, origin/pagination/rate/retry/terminal logic), `src/kuper/cli.py` (advisory/gap formatting, report metadata), `src/kuper/templates/template.html`, `tests/unit/support.py`, `tests/unit/test_report_details.py`, `tests/unit/test_push_evidence.py`, `tests/unit/test_report_html_safety.py`, `tests/e2e/test_offline_reporting_e2e.py`, `tests/e2e/test_kuper_e2e.py`, `tests/e2e/kuper_live_harness.py`, `tests/e2e/test_live_harness_offline.py`, `README.md`.
- GitLab documentation reviewed via web search results: Commits API "Retrieve commit diff" attributes (`old_path`, `new_path`, `a_mode`, `b_mode`, `new_file`, `deleted_file`, `renamed_file`, `diff`, `collapsed`, `too_large`, introduction of `collapsed`/`too_large` in GitLab 18.4) at `https://docs.gitlab.com/api/commits/`; diff limits behavior at `https://docs.gitlab.com/administration/diff_limits/`.
- Baseline contracts: `specs/001-trustworthy-commit-reporting/contracts/cli.md`, `specs/002-html-commit-report/contracts/cli.md`, `specs/004-gitlab-compatibility/contracts/gitlab-compatibility.md`, `specs/005-redaction-contract/contracts/redaction.md`, `specs/006-automated-live-e2e/contracts/live-e2e.md`, `specs/008-report-template-redesign/contracts/report.md`, `specs/009-squash-fallback-and-branch-limit/contracts/squash-fallback.md`, `specs/010-report-advisories-and-rewrite-detection/contracts/advisories-and-rewrite-detection.md`.
- No external network requests were made to GitLab during planning; live GitLab behavior remains unverified until separately authorized live execution.
