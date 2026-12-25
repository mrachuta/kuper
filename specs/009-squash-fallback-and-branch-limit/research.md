# Research: Squash/Merge Fallback and Expanded Branch-Creation Limit

**Date**: 2026-12-25 | **Baseline**: `develop` at `c5c5052`

## Raise the branch-creation count ceiling without weakening the walk

**Decision**: Change the single accepted branch-creation window from 1-20 to 1-30 in `src/kuper/gitlab_activity.py` (count check and the fixed unverified-creation diagnostic text) and update the README wording. Keep integer 0 as verified zero, keep every staged-object validation and no-read-past-the-declared-span rule, and keep rejecting 31 and all non-integer or malformed counts before any commit read. Tests will cover 20, 21, 30, and 31 explicitly.

**Rationale**: The existing bounded walk in the collector already reads exactly the declared number of positions and rejects merge objects, repeated identifiers, premature roots, malformed objects and mismatched identifiers atomically. The ceiling is a local count check, not a transport or evidence rule, so widening the constant preserves all 007 invariants. The shared request gate, retry policy and terminal-stop policy remain unchanged for a longer walk.

**Alternatives considered**: Making 30 configurable (adds an unspecified config surface), raising the limit without tests (risks silent off-by-one and diagnostic drift), or introducing paginated range reads for creations (contradicts 007's explicit no-substitute-evidence rule).

## Place the fallback behind the successful empty commit-scoped list

**Decision**: Keep the existing commit-scoped merge-request list fetch and cache by `(project id, sha)`. Add a fallback evaluation step in the classification path that runs only when the list fetch succeeded, returned a decoded empty list, the commit has fewer than two parents, and the commit matched an accepted author email. The commit's full message is passed from the occurrence entry; the base list result remains cached independently of the message so a commit observed through different push paths gets consistent classification. Merge-request detail lookups are cached separately by `(project path, merge-request number)`.

**Rationale**: The spec makes the trigger explicitly narrower than "no associated MR": a failed or malformed list, a non-empty list, a merge commit or a non-matching author must keep baseline behavior. Today `record_valid_entries` qualifies author email, calls `classify_commit`, then checks generated status and multi-parent exclusion. Separating base list evidence from message/fallback evaluation prevents response-shaped failures from triggering a second read and avoids polluting the existing list-shape rules.

**Alternatives considered**: Folding the message and fallback into the existing cache keyed only by `(pid, sha)` (would freeze whichever message was seen first and blur stage boundaries), triggering whenever the list is empty even for non-matching authors or merge commits (violates trigger isolation), or performing a lookup before checking the list (violates the documented trigger).

## Recognize only GitLab's default merge-request reference

**Decision**: Scan the full decoded commit message for the literal default wording `See merge request <path_with_namespace>!<iid>`. Accept a non-empty path without whitespace or `!`, and a positive decimal `iid`; compare the numeric value so leading zeros map to the same merge request. Deduplicate references per commit. Treat any text that does not match the complete wording and value constraints as no reference, with no gap and no extra read. Match the fixed wording case-sensitively.

**Rationale**: The spec fixes the wording and message scope. GitLab-generated merge and squash commit messages use this default reference; custom templates or edited messages are explicitly outside detection. A strict pattern avoids guessing from arbitrary URLs or prose while parsing multiline bodies. Numeric normalization matches GitLab's merge-request IID identity.

**Alternatives considered**: Matching any URL or `!<number>` substring (false triggers on unrelated content), scanning only the subject (misses multiline messages), or case-insensitive matching of the fixed wording (accepts prose not produced by GitLab).

## Use one same-origin read per distinct referenced merge request with strict validation

**Decision**: For each distinct referenced merge request, issue `GET /projects/<url-encoded-path>/merge_requests/<iid>` relative to the configured `/api/v4` base through the existing `transport.get_json`; encode the full `path_with_namespace` with `urllib.parse.quote(path, safe="")` so slashes become `%2F`. No extra project-id lookup is made. Cache both successful and failed outcomes per `(path, iid)` for the run; cached outcomes start no request. Validate the returned object with the existing full-40-hex check: both `merge_commit_sha` and `squash_commit_sha` keys must be present and each must be null or a full 40-hex identifier case-insensitively. Compare matching values case-insensitively to the commit's full ID.

**Rationale**: The [GitLab commits API](https://docs.gitlab.com/api/commits/) documents the commit-scoped MR list and its association rules, and the [merge requests API](https://docs.gitlab.com/api/merge_requests/) documents the single merge-request route and the `merge_commit_sha`/`squash_commit_sha` fields (null until merged, full identifiers when set). The existing transport already enforces same-origin, no-redirect, rate-gate, retry, terminal-stop, JSON-object shape and safe-diagnostic rules, so reusing `get_json` adds no new transport surface. Caching failures matches the existing classification/range cache behavior and the spec's per-run caching requirement.

**Alternatives considered**: Resolving the numeric project ID first (adds a new read not required by the spec), using the commit-scoped list endpoint as a substitute (it is the evidence that was empty), treating a missing key as null (violates the strict fail-closed rule), or opening a new client/session (bypasses existing transport policy).

## Fail closed with existing classification gaps

**Decision**: Map transport/network/decode and wrong-top-level-shape failures from the single object read to `commit classification unavailable`; map an object with a missing or invalid required field to `malformed classification response`. Use fixed safe detail wording and route the result through the existing `record_valid_entries` gap branch so the occurrence is uncredited, the scoped gap is recorded at project/push/commit granularity, independently verified rows remain, terminal and HTML agree, and exit is 1. When several references exist, stop at the first failing lookup for that commit; exclude the commit if any valid lookup matches; otherwise treat it as normal.

**Rationale**: These are the same gap types and scopes 004 defines for commit-scoped classification, so no new gap vocabulary or renderer behavior is needed. The existing gap path already handles terminal-stop breaks, safe diagnostics and no-credit behavior. Conservative handling of multi-reference messages follows the spec's fail-closed priority without inventing a per-reference report row.

**Alternatives considered**: Adding a new gap reason (diverges from 004 and breaks existing reason checks), ignoring failing references when an earlier valid one matches (would credit a commit whose generated status is unverified), or making one request for all references (no such endpoint and loses per-reference validation).

## Planning evidence and live feasibility

**Decision**: Extend `FakeGitLab` with the path-based merge-request detail route and add focused unit/e2e regressions. For live e2e, add one new sandbox case (the seventh, within the existing "no more than seven" ceiling) that prepares a branch creation with 21-30 commits in one push and a referenced merge-request scenario, and extend/confirm the squash-merge case. Because the commit-scoped list associates a commit when it is the MR's merge or squash commit, current GitLab.com may return a non-empty list for a normal squash commit; the live case must observe the actual commit-scoped association and exercise the fallback only under the spec trigger. Do not fabricate an empty association or change project settings. Record the live fallback exclusion as an explicit separately authorized release gate when the platform does not expose the trigger condition.

**Rationale**: The baseline suites run offline and the spec requires deterministic coverage of valid/invalid counts, fallback outcomes and failures plus opt-in live scenarios. The [GitLab commits documentation](https://docs.gitlab.com/api/commits/) states that a commit is associated when it is the merge or squash commit of the merge request, so a simple squash-merge live setup may not produce an empty commit-scoped list on current GitLab.com. The offline suite fully exercises the trigger and all outcomes; the live case can still verify 21-30 creation, default message reference parsing and that no false credit occurs, while any live exclusion result is reported against the observed association rather than assumed. No live GitLab requests, project changes or merges were performed during planning; only public documentation was read and offline tests were run.

**Alternatives considered**: Claiming live fallback coverage without exercising it (not honest verification), forcing a GitLab setting to break associations (disallowed project-setting changes and fragile), or omitting the live scenario (violates the spec's live test requirement).

**Commands run at the baseline** (cached dependencies, scratch output, live opt-ins unset; these measure existing behavior, not the planned feature):

```bash
cd /workspace/python/kuper
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan009/tmp1 \
  tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan009/tmp2
```

- Focused baseline: **176 passed**.
- Full offline baseline: **831 passed, 7 deselected** in 126.82s.
- Not run: lint, type checks, browser report validation, and all credentialed/live tests. No failures observed in the runs above.

## Sources

[1] https://docs.gitlab.com/api/commits/ — GitLab Commits API, including "List merge requests associated with a commit" and its association rules.
[2] https://docs.gitlab.com/api/merge_requests/ — GitLab Merge Requests API, including the single merge-request response fields `merge_commit_sha` and `squash_commit_sha`.
