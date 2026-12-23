# Verification: GitLab Compatibility and Degraded Evidence

Observed evidence for `specs/004-gitlab-compatibility/tasks.md`. Commands are run from `/workspace/python/kuper` unless stated otherwise. Only dummy tokens, fake HTTP responses and injected clocks are used; no live GitLab instance is contacted.

## T001 — Offline baseline (pre-change)

Checkout: `develop` at `8eb87ea` (clean worktree except untracked `.agents/`, `.codex/`, `BASELINE_AUDIT.md`, `KUPer-Spec-Kit-Input.md` and `specs/004-gitlab-compatibility/`).

`pyproject.toml` still excludes `live_e2e` by default via `addopts = '-m "not live_e2e"'`.

Command from `specs/004-gitlab-compatibility/quickstart.md`:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess
```

Observed: **259 passed in 46.17 s**, exit code 0. Matches the 259-test planning baseline; no drift to diagnose.

Tool versions inside the cached offline environment: Python 3.14.9, pytest 9.2.0, requests 2.34.2, PyYAML 6.0.5; `uv` 0.12.17.

Working tree during implementation contains only feature files from this point; no pre-existing tracked modifications were present (the audit's dirty state belongs to an earlier session and was not present at T001 execution). Live validation was not requested and remains unverified.

## T002-T007 — Transport typed failures, continuation and retry policy

Focused regressions were written first in `tests/unit/test_gitlab_transport.py` (all T002, T004 and T006 cases), adding `DecodeErrorResponse`/`NullJsonResponse` fixtures and keeping existing tests. Pre-change focused run:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py > /opt/data/cache/scratch/t002_red.log 2>&1
```

Observed: **37 failed, 28 passed** in 2.22 s (decode/shape, continuation rejection/cycle, retry-header/date/cap and latch-precedence assertions failed; existing controls passed).

`src/kuper/gitlab_transport.py` changes (T003/T005/T007):

- Added typed `GitLabReadFailure` under `GitLabTransportError` with `.kind` (`http`, `invalid_json`, `wrong_shape`, `continuation`, `terminal`), `terminal_reason` and first-terminal-wins latch checks at both public read entry points before URL/route/continuation work.
- Fixed safe diagnostics: `invalid JSON response` (decoder exceptions/body never echoed), `expected an object response` for singular reads, `expected a list response` for pages; `null` is a shape failure, not empty or decode failure.
- Pagination validates same-origin, same-route next links against original filters, resolves query-relative/root-relative targets against the supplying page and configured base subpath, inherits omitted sparse filters, uses server-supplied page positions, rejects duplicate keys/changed bounds/new filters/malformed targets and tracks canonical visited targets (including initial effective query and implicit page 1). Failed pages raise and publish no partial rows.
- `Retry-After` lookup is case-insensitive; values are trimmed; finite nonnegative seconds (fractional) and three HTTP-date forms are accepted, elapsed dates clamp to zero, 0-60 s inclusive is honored once through the shared gate with no sleep for zero, and missing/empty/unparseable/negative/NaN/±inf or >60 values latch `unusable retry delay`/`retry delay exceeds cap`; second 429 latches `repeated throttle` without wait/request. Existing legacy wording matches remain in the safe messages.

Green rerun after implementing T003/T005/T007:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py
```

Observed: **65 passed** in 0.74 s, exit 0.

Gate boundary review (T006/T007): public `RollingRateGate.acquire` tests cover before/at/after oldest-start expiry and shared retry/pagination starts with no zero/negative sleeps. The `wait <= 0` branch is unreachable with valid monotonic clock inputs because the eviction loop removes the oldest start whenever `now - oldest >= window`; it was reviewed directly and rechecks eligibility without calling the sleeper rather than weakening eviction to force a branch hit.

## T008-T013 — US1 direct push ranges and equal tips

Focused regressions added to `tests/unit/test_push_evidence.py` and `tests/e2e/test_trustworthy_reporting_offline.py` (`test_cli_rejects_unrelated_same_origin_next_target_and_preserves_rows`). Initial run: **1 failed, 50 passed** (`t008_red.log`); the one failure was a test assertion expecting `archive/old` absent from the scope line, which includes the configured `excludes` text; corrected to check the `projects` list. The T008 cases already passed against existing collector behavior. T010 refactored `src/kuper/gitlab_activity.py` to explicit `unchecked`/`supported`/`unsupported`/`unavailable` capability states (`RANGE_CAPABILITY_*`), preserved the once-per-run probe, direct ranges, `(project_id, before, after)` success/failure cache and FR-002 gap mapping (including the active push on a terminal probe failure). T012 added raw `commit_count` presence and local equal-tip handling before probe/range/classification: absent count or integer zero verifies zero with no reads; other declared values produce `push evidence / contradictory equal-tip evidence`; malformed/zero/deletion rules retain precedence.

Green rerun:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_evidence.py tests/e2e/test_trustworthy_reporting_offline.py::test_cli_rejects_unrelated_same_origin_next_target_and_preserves_rows
```

Observed: **51 passed** in 1.13 s, exit 0.

T011 red/green: equal-tip cases failed **8** contradictory-count assertions against prior `if before == after: continue` behavior (`t011_red.log`); after T012 observed **17 passed** (`-k "equal or malformed_or_zero or deletion_precedence"`).

T013 independent verification command:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_evidence.py tests/unit/test_gitlab_transport.py tests/e2e/test_trustworthy_reporting_offline.py::test_cli_rejects_unrelated_same_origin_next_target_and_preserves_rows
```

Observed: **133 passed** in 2.36 s, exit 0.

Evidence asserted by those cases (R1-R6 / SC-001 and scope part of SC-003): one compatible probe with exact `before..before`, exact direct `before..after` ranges and divergent/verified-empty results; a multipage nonempty probe reports `push range API unsupported` at `push range capability`, failed first/later probes (HTTP, invalid JSON, wrong object/null shape, continuation) as `push range API unavailable`, and each affected push `push range unverifiable` with no second project probe; failed actual range (including late page) discards rows, caches failure, reports `unverified push range` per event, preserves independent rows and makes no compare/fallback/MR reads; equal valid tips/case-only/absent or zero count produce verified zero with only `/events` and project metadata reads; other declared counts produce event-scoped `contradictory equal-tip evidence`; malformed/zero/deletion cases use existing rules; CLI same-origin unrelated next target is rejected without a request, known rows survive with scoped incomplete status, token appears only in `PRIVATE-TOKEN`, excluded projects receive no repository reads and no fallback is issued.

## T014-T021 — US2 discovery, classification and CLI read-stage routing

Focused regressions added in `tests/unit/test_push_discovery.py`, `tests/unit/test_commit_attribution.py` and `tests/e2e/test_trustworthy_reporting_offline.py`. Pre-change focused run:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py > /opt/data/cache/scratch/t014_red.log 2>&1
```

Observed: **36 failed, 37 passed** in 2.54 s (invalid branch/project/event ID validation, tag/out-of-period precedence, numeric normalization, branch aliases and alias target preference failed).

`src/kuper/gitlab_activity.py` changes (T016/T018/T020):

- Added `normalize_positive_id` (positive integer or trimmed ASCII decimal, rejecting bool/null/non-int/non-ASCII, normalizing `"01"`/spaces/`"007"`), literal `_is_valid_git_branch_name`/`branch_from_push_ref` validator shared with optional MR branch hints; discovery ignores trimmed explicit tags and known out-of-period events before project/timestamp/push-metadata/branch validation in FR-006 order, records event-ID or Activity-ordinal scoped `missing project reference`, `missing event timestamp`, `missing push metadata`, `missing branch reference`/`invalid branch reference` gaps without project reads from rejected events; uses normalized event IDs/ordinal for later event labels.
- `branch_from_push_ref` normalizes raw and single `refs/heads/` aliases, rejects other/nested `refs/` namespaces, empty suffixes and invalid Git branch names; optional MR `source_branch`/`target_branch` use the same validator and invalid/missing hints are ignored without gaps.
- `classify_commit` now caches evidence independently of display scope, maps transport/wrong-shape failures to `commit classification unavailable` and invalid records/required fields (`merge_commit_sha`/`squash_commit_sha` missing, blank, abbreviated, non-hex, wrong type) to `malformed classification response` after full-list validation, recognizes case-insensitive generated matches only after validation and keeps malformed precedence, safe field-name diagnostics (no raw values), full-ID dedup and branch preference; caller builds scope-specific descriptions.
- T020 found no `cli.py` integration defect: typed safe causes and stage routing landed in transport/collector from T003/T007/T018; optional detail isolation and fatal profile/no artifact behavior verified through T019.

T014/T015 green rerun after validator/hint implementation: **73 passed** (`t016_green.log`; one test assertion corrected for the events path in a metadata dedup check).
T017/T018 red/green: scoped cache-description regression failed first (**1 failed, 37 passed**, `t017_red.log`); after T018 **38 passed**.
T019/T020 regressions added 17 CLI cases; first focused run failed **15** due to test assertions (HTML template legitimately contains `<script>` and `--report` terminal prints URLs rather than messages), not production behavior; after correcting those assertions:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "E1 or read_stage or profile_decode or optional_nonterminal or E6"
```

Observed: **17 passed** in 2.03 s, exit 0.

T021 independent verification command:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py tests/e2e/test_trustworthy_reporting_offline.py -k "read_stage or profile_decode or optional_nonterminal or E6 or test_gitlab_transport or test_push_discovery or test_commit_attribution"
```

Observed: **174 passed, 127 deselected** in 2.87 s, exit 0.

Evidence asserted (E1-E6 / SC-002): all FR-004 read stages map to `activity / push activity unavailable`, `project metadata / metadata unavailable`, `push evidence / push range API unavailable` (+ scoped `push range unverifiable`), `push evidence / unverified push range`, `commit classification / commit classification unavailable` (description identifies commit/SHA) and fatal profile with no artifact; invalid JSON vs valid `null` shape diagnostics differ; first and later Activity pages, probe/range and MR pages through unit cases; malformed field/list cases yield typed malformed/unavailable gaps with safe field names and no parser text/credential/markup payload; optional nonterminal decode failure leaves later detail available; terminal and requested HTML agree on rows/scope/gaps with exit 1 and no verified-zero claim; literal gap paths are HTML-escaped; profile fatal produces no report.

## T022-T025 — US3 terminal throttle and pacing through CLI/collector

Focused regressions added to `tests/e2e/test_trustworthy_reporting_offline.py` (six stage cases + new-run reset) and `tests/unit/test_report_details.py` (T023 cases). Initial run: **1 failed, 11 passed** (`t022_red.log`); the failure was a test assertion treating an allowed commit-scoped classification request as a forbidden project MR fallback; corrected. T024 moved `status` finalization before optional diff reads in `src/kuper/gitlab_activity.py`; existing loops already stopped at first required latch after recording triggering gaps, added run-level `request limit / terminal throttling stop` only for required collection, preserved verified rows, kept optional failures local and stopped remaining detail fetches only on terminal latch; fresh transport creation per CLI run needed no change.

Green rerun:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_report_details.py tests/e2e/test_trustworthy_reporting_offline.py -k "terminal_throttle or terminal_stop or nonterminal_diff or reporting_omitted"
```

Observed: **12 passed** in 1.17 s, exit 0.

T025 independent verification command:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_report_details.py tests/e2e/test_trustworthy_reporting_offline.py -k "terminal_throttle or terminal_stop or nonterminal_diff or reporting_omitted or test_gitlab_transport or test_report_details"
```

Observed: **80 passed, 136 deselected** in 1.95 s, exit 0.

Evidence asserted (T1-T5 / SC-003): exact accepted retry attempts/header decisions (mixed case, fractions, zero, HTTP-date formats, equal/past/future, 60 s boundary), rejected missing/empty/unparseable/negative/NaN/±inf/over-cap/URL/page validation cases, first-latch precedence and repeated-throttle no further attempts, rolling 3 starts/s window boundary/shared retry+page window with no nonpositive sleeps; required terminal at profile (fatal/no report), Activity continuation, project lookup, probe, exact range and MR classification (triggering gaps + `terminal throttling stop`, preserved rows, no later requests/waits or requested diffs, HTML parity); optional diff terminal marks current/remaining unavailable while preserving complete/incomplete coverage and gaps; nonterminal diff decode permits later successful detail; no diff calls without `--report`; new CLI run has fresh unlatched transport.

## T026 — README reporting scope

`README.md` was updated from `specs/004-gitlab-compatibility/contracts/gitlab-compatibility.md`: capability-based push-range support (one synthetic probe, unsupported/unavailable/no second probe/no fallback), verified equal-tip absent/zero counts vs contradictory declared counts, wrong-shape vs invalid-JSON safe diagnostics and read-stage gaps, validated same-origin/filter-preserving pagination, bounded `Retry-After` accept/reject causes and terminal vs optional-detail stop behavior. No minimum GitLab version, edition, live parity or instance certification is claimed. Frozen feature artifacts (001-003 specs/contracts) were left unchanged.

## T027 — Offline suite and configured lint/type gates

Final offline suite command from `specs/004-gitlab-compatibility/quickstart.md`:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess
```

Observed: **429 passed in 54.00 s**, exit code 0 (259 baseline retained; **170 newly discovered cases**; all offline, no live/credentialed tests selected).

Lint/type gates (ephemeral `uv` tools from the cached offline environment):

- `uv run --offline --no-project --with black --with requests --with pyyaml black --check src tests`: initial exit 1, **8 files would be reformatted** (all feature-touched files: `src/kuper/gitlab_activity.py`, `src/kuper/gitlab_transport.py`, `tests/unit/test_report_details.py`, `test_push_discovery.py`, `test_commit_attribution.py`, `test_gitlab_transport.py`, `test_push_evidence.py`, `tests/e2e/test_trustworthy_reporting_offline.py`). Ran `black` only on those feature files; rerun: **15 files unchanged**, exit 0. No pre-existing untouched worktree edits existed at T001.
- `uv run --offline --no-project --with isort isort --check-only src tests`: initial exit 1 on `tests/unit/test_report_details.py`; ran `isort` on that file; rerun exit 0.
- `uv run --offline --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests`: exit 0, rated **9.50/10** (configured `fail-under = 8`). Warnings remain advisory (existing large-module/complexity and test helper warnings); no gate failure.
- `uv run --offline --no-project --with mypy --with requests --with pyyaml mypy --cobertura-xml-report /opt/data/cache/scratch/mypy src`: exit 0, `Success: no issues found in 4 source files`; generated Cobertura output routed to scratch (not tracked `reports/`).

## T028 — Final diff hygiene, contracts and live gate

- `git diff --check`: exit 0 (no whitespace errors).
- Intended tracked changes only: `README.md`, `src/kuper/gitlab_transport.py`, `src/kuper/gitlab_activity.py`, `tests/unit/support.py`, `tests/unit/test_gitlab_transport.py`, `tests/unit/test_push_discovery.py`, `tests/unit/test_push_evidence.py`, `tests/unit/test_commit_attribution.py`, `tests/unit/test_report_details.py`, `tests/e2e/test_trustworthy_reporting_offline.py`. Untracked items are the pre-existing `.agents/`, `.codex/`, `BASELINE_AUDIT.md`, `KUPer-Spec-Kit-Input.md` and feature `specs/004-gitlab-compatibility/` artifacts; no credentials, local config files, report HTML or scratch files were added.
- Legacy-test rewrite mapping: only the two existing gate transport tests (`test_gate_allows_three_combined_request_starts_per_rolling_second`, `test_gate_counts_profile_and_pagination_together_and_waits_boundary`) changed fixture payloads from JSON lists to JSON objects because singular `get_json` now enforces object shape; all gate assertions were preserved and equivalent rejection coverage lives in the new `test_valid_json_null_is_a_wrong_shape_not_invalid_json_or_empty` and `test_incorrect_top_level_shape_is_distinct_from_http_and_network_failures`. All other legacy tests remain unchanged and passing. Shared fixtures `tests/unit/support.py` only added decode/null response helpers and probe sequence support for before==after ranges; no existing expected result was weakened.
- 001-003 contracts and all SC-001..SC-004 outcomes checked against the focused and full runs above; no frozen feature artifact was edited.
- Live validation: not requested and **unverified**. No instance-specific support claim is made; offline results do not close the separate read-only live smoke gate in `quickstart.md`.

## Phase 7 Convergence (T029-T032)

Tasks were appended after the original 28 were complete; only the newly open slice was processed. Checklist `checklists/requirements.md` remained 16/16 checked. No extension hooks file exists.

### T029 — Reject malformed explicit pagination next entries

Red (tests written before production edit, current tree at that point):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py -k "malformed_explicit or absent_next" > /opt/data/cache/scratch/t029_red.log 2>&1
# 13 failed, 3 passed, 224 deselected in 2.08 s; exit 1
```

Failures proved malformed explicit next entries were treated as completed lists/verified empty (probe empty+malformed next became supported/verified empty; actual range empty+malformed next became complete zero; Activity empty+malformed next completed with no events; MR empty+malformed next became valid ordinary classification).

`src/kuper/gitlab_transport.py` now treats an absent `next` key as end-of-pagination, but rejects any explicit `next` entry that is not a dict with a nonblank string `url`, and rejects truthy non-dict `links` metadata, as `GitLabReadFailure` kind `continuation` with fixed `malformed` diagnostics before another request.

Green:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py -k "malformed_explicit or absent_next" > /opt/data/cache/scratch/t029_green.log 2>&1
# 16 passed, 224 deselected in 1.39 s; exit 0
```

Regressions map: `tests/unit/test_gitlab_transport.py` 11 malformed-`next`/links parameter cases plus the absent-`next` empty-list control; `tests/unit/test_push_evidence.py` probe-unavailable-not-empty and range-unverified-not-empty; `tests/unit/test_push_discovery.py` Activity-unavailable-not-empty; `tests/unit/test_commit_attribution.py` MR-unavailable-not-valid-empty. No new T029 e2e test was needed; CLI path uses the same collector/transport and the full offline e2e file passed.

### T030 — Remove untrusted MR iid from malformed-field diagnostics

Red:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_commit_attribution.py tests/e2e/test_trustworthy_reporting_offline.py -k "untrusted_iid" > /opt/data/cache/scratch/t030_red.log 2>&1
# 3 failed, 183 deselected in 1.37 s; exit 1
```

Failures showed the untrusted `iid` value (including markup/credential text) echoed in malformed-field gap descriptions and terminal/HTML output. `src/kuper/gitlab_activity.py` now reports only `missing <field>` / `malformed <field>` for `merge_commit_sha`/`squash_commit_sha` without the MR `iid` or raw field value; field names remain identified in descriptions and existing field-name assertions stay unchanged.

Green:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_commit_attribution.py tests/e2e/test_trustworthy_reporting_offline.py -k "untrusted_iid" > /opt/data/cache/scratch/t030_green.log 2>&1
# 3 passed, 183 deselected in 1.28 s; exit 0
```

Regressions: unit `test_malformed_mr_field_diagnostics_do_not_echo_untrusted_iid` (`missing`/`malformed` params) and e2e `test_malformed_mr_field_cli_output_omits_untrusted_iid` (real CLI/config/collector with dummy token and markup; terminal and HTML include field name, omit iid/token/markup, agree on incomplete status and no verified-zero claim).

### T031 — Accept interior refs branch components while rejecting nested namespaces

Red:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py -k "interior_refs or nested_refs_target" > /opt/data/cache/scratch/t031_red.log 2>&1
# 2 failed, 1 passed, 97 deselected in 0.74 s; exit 1
```

Valid `feature/refs/x` branches (raw and `refs/heads/feature/refs/x` alias) and valid interior-refs target hints were rejected as invalid branch references before the fix. `_is_valid_git_branch_name` no longer rejects an interior `refs` path component; `branch_from_push_ref` still rejects other `refs/` namespaces and stripped nested prefixes (remainder `refs` or starting `refs/`).

Green:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py -k "interior_refs or nested_refs_target or invalid_branch_reference" > /opt/data/cache/scratch/t031_green.log 2>&1
# 17 passed, 83 deselected in 0.78 s; exit 0
```

Regressions: discovery `test_interior_refs_branch_component_is_valid_and_aliases_normalize` plus added `refs/heads/refs` invalid-namespace parameter; attribution `test_interior_refs_target_hint_is_recognized_while_nested_refs_is_ignored` and `test_nested_refs_target_hint_is_rejected_without_a_gap`.

### T032 — Arbitrarily long ASCII decimal project identifiers

Red:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_discovery.py -k "long_decimal or long_ascii_decimal" > /opt/data/cache/scratch/t032_red.log 2>&1
# 2 failed, 57 deselected in 0.77 s; exit 1 (ValueError at gitlab_activity.py:708 from int(text))
```

`normalize_positive_id` now normalizes ASCII decimal strings by stripping leading zeros and rejecting all-zero strings without `int()` conversion; positive Python ints still normalize and a too-large int string-conversion `ValueError` returns `None` instead of raising.

Green:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_discovery.py -k "long_decimal or long_ascii_decimal" > /opt/data/cache/scratch/t032_green.log 2>&1
# 2 passed, 57 deselected in 0.73 s; exit 0
```

Regressions: 5000-digit padded project ID normalized and verified end-to-end against a huge fake project (metadata/range/row project ID), and 5000-zero project ID produces `missing project reference` without an exception.

### Convergence validation

Separate suites after formatting:

- Unit: `tests/unit/test_gitlab_transport.py` **77 passed** (0.78 s); `tests/unit/test_push_evidence.py` **69 passed** (0.79 s); `tests/unit/test_push_discovery.py` **59 passed** (0.71 s); `tests/unit/test_commit_attribution.py` **43 passed** (0.72 s); exit 0 for each.
- E2E: targeted T030 `-k untrusted_iid` **1 passed, 144 deselected** (1.09 s); whole `tests/e2e/test_trustworthy_reporting_offline.py` **145 passed** (49.56 s); exit 0.
- Subprocess: `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` **1 passed** (1.30 s), exit 0.
- Full offline suite from quickstart: **454 passed in 50.76 s**, exit 0 (429 previous + 25 newly discovered cases; no live/credentialed tests selected).
- Formatting/type/lint: black `--check` initially found **5 files would be reformatted** (only convergence-touched feature files `src/kuper/gitlab_activity.py`, `tests/unit/test_push_discovery.py`, `tests/unit/test_commit_attribution.py`, `tests/unit/test_push_evidence.py`, `tests/e2e/test_trustworthy_reporting_offline.py`); formatted only those; rerun **15 files unchanged**, exit 0. isort `--check-only src tests` exit 0. pylint exit 0, rated **9.49/10**. mypy `--cobertura-xml-report /opt/data/cache/scratch/mypy_conv2 src` exit 0, `Success: no issues found in 4 source files`.
- Hygiene: `git diff --check` exit 0; only intended feature files changed; no credentials/local config/report/scratch artifacts added; frozen 001-003 artifacts unchanged. Live validation remains not requested/unverified.

## Phase 8 Convergence (T033)

Only the newly appended T033 slice was processed; original and Phase 7 tasks remain complete, checklist remains 16/16 checked, and no extension hooks file exists.

### T033 — Oversized numeric pagination positions

Red (tests written before production edit, current tree at that point):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py -k "page_position or maximum_safe_page" > /opt/data/cache/scratch/t033_red.log 2>&1
# 8 failed, 2 passed, 248 deselected in 1.63 s; exit 1
```

Failures proved 5000-digit `page` values and all-zero 5000-digit values raised uncaught `ValueError` from `int(value)`, while 100-digit and above-`2^31-1` positions were accepted and requested a further page; collector paths propagated the same uncaught exception instead of typed incomplete evidence. The two pre-change passes were controls: already-invalid `page=0` and the maximum safe position acceptance test.

`src/kuper/gitlab_transport.py` now validates numeric page positions in a helper without `int()` conversion: require ASCII digits, reject zero after stripping leading zeroes as `invalid page position`, and reject positions above `MAX_PAGE_POSITION = 2_147_483_647` (or digit lengths that cannot represent it) as `unsafe page position`; both are `GitLabReadFailure` kind `continuation` raised before any next request. Positive representable positions remain server-supplied in the next URL.

Green:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py -k "page_position or maximum_safe_page" > /opt/data/cache/scratch/t033_green.log 2>&1
# 10 passed, 248 deselected in 0.98 s; exit 0
```

Regressions map: transport `test_oversized_or_unsafe_page_positions_are_typed_continuation_failures` (5000-digit, 100-digit, `2147483648`, 5000-zero and `0` cases: continuation kind, page-position diagnostic, one request only, no waits, no latch) and `test_maximum_safe_page_position_is_accepted_and_empty_page_finishes`; collector `test_oversized_probe_page_position_is_typed_incomplete_with_no_further_reads`, `test_oversized_range_page_position_is_unverified_not_verified_empty`, `test_oversized_events_page_position_is_activity_unavailable_no_further_reads`, and `test_oversized_mr_page_position_is_unavailable_not_empty_classification`, each asserting incomplete status, named gap/description, and no further requests. No new T033 e2e case was added; the CLI path shares the same transport/collector and the offline e2e file passed.

### Phase 8 validation

Separate suites after formatting:

- Unit: `tests/unit/test_gitlab_transport.py` **83 passed** (0.79 s); `tests/unit/test_push_evidence.py` **71 passed** (0.80 s); `tests/unit/test_push_discovery.py` **60 passed** (0.71 s); `tests/unit/test_commit_attribution.py` **44 passed** (0.68 s); exit 0 for each.
- E2E: whole `tests/e2e/test_trustworthy_reporting_offline.py` **145 passed** (47.61 s), exit 0.
- Subprocess: `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` **1 passed** (1.31 s), exit 0.
- Full offline suite from quickstart: **464 passed in 49.91 s**, exit 0 (454 previous + 10 newly discovered cases; no live/credentialed tests selected).
- Formatting/type/lint: black `--check` initially found **3 files would be reformatted** (only convergence-touched feature tests `tests/unit/test_push_discovery.py`, `tests/unit/test_commit_attribution.py`, `tests/unit/test_push_evidence.py`); formatted only those; rerun **15 files unchanged**, exit 0. isort `--check-only src tests` exit 0. pylint exit 0, rated **9.49/10**. mypy `--cobertura-xml-report /opt/data/cache/scratch/mypy_t033_2 src` exit 0, `Success: no issues found in 4 source files`.
- Hygiene: `git diff --check` exit 0; only intended feature files changed; no credentials/local config/report/scratch artifacts added; frozen 001-003 artifacts unchanged. Live validation remains not requested/unverified.

## Phase 9 Convergence (T034)

Only the newly appended T034 slice was processed; all earlier tasks remain complete, checklist remains 16/16 checked, and no extension hooks file exists.

### T034 — Overflowing Activity timestamp UTC conversion

Red (tests written before production edit, current tree at that point):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_discovery.py tests/e2e/test_trustworthy_reporting_offline.py -k "overflowing" > /opt/data/cache/scratch/t034_red.log 2>&1
# 6 failed, 205 deselected in 1.68 s; exit 1
```

Failures proved extreme aware timestamps (`0001-01-01T00:00:00+14:00`, `0001-01-01T00:00:00+23:59`, `9999-12-31T23:59:59-14:00`, `9999-12-31T23:59:59-23:59`) raised uncaught `OverflowError: date value out of range` at `gitlab_activity.py:687` during `astimezone(UTC)`, and the CLI run printed a traceback instead of incomplete coverage.

`src/kuper/gitlab_activity.py` `parse_timestamp` now wraps parsing, naive-UTC assignment, and `astimezone(UTC)` in one `try` that returns `None` for `(ValueError, OverflowError)`. Existing discovery handling treats `None` as a `missing event timestamp` gap without reading raw timestamp text; independently verified sibling events still proceed.

Green (after correcting one faulty test assertion that indexed the first `range_calls` entry, which is the equal-tip probe `A..A`, to use the filtered `range_refs` result; no production change needed for this assertion fix):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_push_discovery.py tests/e2e/test_trustworthy_reporting_offline.py -k "overflowing" > /opt/data/cache/scratch/t034_green2.log 2>&1
# 6 passed, 205 deselected in 1.18 s; exit 0
```

Regressions map: discovery boundary parameters `test_overflowing_timestamp_is_missing_timestamp_gap_without_traceback` (four min/max offset cases: incomplete status, event-scoped `missing event timestamp` gap, no downstream requests); sibling preservation `test_overflowing_timestamp_preserves_independently_verified_sibling`; CLI `test_overflowing_activity_timestamp_cli_reports_incomplete_without_traceback` (real config/CLI, terminal and HTML report show incomplete status and timestamp gap, no `Traceback`/`OverflowError`, verified sibling commit present, dummy token absent).

### Phase 9 validation

Separate suites:

- Unit: `tests/unit/test_gitlab_transport.py` **83 passed** (0.76 s); `tests/unit/test_push_evidence.py` **71 passed** (0.85 s); `tests/unit/test_push_discovery.py` **65 passed** (0.79 s); `tests/unit/test_commit_attribution.py` **44 passed** (0.90 s); exit 0 for each.
- E2E: whole `tests/e2e/test_trustworthy_reporting_offline.py` **146 passed** (49.79 s), exit 0.
- Subprocess: `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` **1 passed** (1.37 s), exit 0.
- Full offline suite from quickstart: **470 passed in 49.81 s**, exit 0 (464 previous + 6 newly discovered cases; no live/credentialed tests selected).
- Formatting/type/lint: black `--check` exit 0 (**15 files unchanged**), isort `--check-only src tests` exit 0, pylint exit 0 rated **9.50/10**, mypy `--cobertura-xml-report /opt/data/cache/scratch/mypy_t034 src` exit 0 `Success: no issues found in 4 source files`.
- Hygiene: `git diff --check` exit 0; only intended feature files changed; no credentials/local config/report/scratch artifacts added; frozen 001-003 artifacts unchanged. Live validation remains not requested/unverified.

## Phase 10 Convergence (T035)

Only the newly appended T035 slice was processed; all earlier tasks remain complete, checklist remains 16/16 checked, and no extension hooks file exists.

### T035 — Multi-valued Link rel next relation token

Red (tests written before production edit, current tree at that point):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py -k "multivalued_link" > /opt/data/cache/scratch/t035_red.log 2>&1
# 8 failed, 154 deselected in 1.22 s; exit 1
```

Failures proved real `requests.Response.links` keys such as `"next last"` and `"prev next last"` were not recognized as a `next` relation (first page treated as complete), and malformed/unsafe Multi-value next targets were neither validated nor followed.

`src/kuper/gitlab_transport.py` now resolves the next link through `_next_link_info`: relation tokens from the links mapping key and the entry's `rel` value are split on whitespace and lower-cased, so `next` in a multi-valued relation is recognized; multiple next candidates or a non-mapping next entry are continuation malformations; the existing same-origin, route, filter, duplicate-parameter, page-position and cycle checks still validate the resolved continuation before any request.

Initial full run exposed two legacy T029 regressions (`test_malformed_explicit_next_entry_is_continuation_failure_not_complete[links8]` and `test_malformed_explicit_events_next_entry_is_incomplete_not_verified_empty`): a present but non-dict `next` entry was being conflated with "no next" by the new helper. Production was corrected so the helper raises the same continuation malformation for a non-dict candidate and returns `None` only when no next relation exists; no legacy tests were rewritten or weakened.

Focused re-green (`-k "multivalued_link or malformed_explicit"`): **22 passed, 205 deselected** (0.95 s), exit 0. T035 regressions map: transport real-`requests.Response` tests `test_real_response_multivalued_link_rel_next_follows_later_page` (rel `"next last"`, `"prev next last"`, `"NEXT last"`; empty first page + nonempty later page, two requests, page 2) and `test_real_response_multivalued_link_next_target_is_validated` (off-origin, oversized page position, duplicate query parameters; one request, no sleep, no latch); collector real-response tests `test_real_response_multivalued_link_probe_follows_to_nonempty_later_page` (probe reports `push range API unsupported`, no actual range reads, two probe requests) and `test_real_response_multivalued_link_range_follows_to_nonempty_later_page` (two range page requests, verified commit row, complete status). Shared fixture `tests/unit/support.py` passes real `requests.Response` objects through `FakeGitLab` and provides `make_real_response`.

### Phase 10 validation

Separate suites:

- Unit: `tests/unit/test_gitlab_transport.py` **89 passed** (0.77 s); `tests/unit/test_push_evidence.py` **73 passed** (0.84 s); `tests/unit/test_push_discovery.py` **65 passed** (0.73 s); `tests/unit/test_commit_attribution.py` **44 passed** (0.72 s); exit 0 for each.
- E2E: whole `tests/e2e/test_trustworthy_reporting_offline.py` **146 passed** (47.05 s), exit 0.
- Subprocess: `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` **1 passed** (1.28 s), exit 0.
- Full offline suite from quickstart: **478 passed in 49.45 s**, exit 0 (470 previous + 8 newly discovered cases; no live/credentialed tests selected).
- Formatting/type/lint: black `--check` initially found **2 files would be reformatted** (only convergence-touched feature tests `tests/unit/test_gitlab_transport.py`, `tests/unit/test_push_evidence.py`); formatted only those; rerun **15 files unchanged**, exit 0. isort `--check-only src tests` exit 0. pylint exit 0, rated **9.49/10**. mypy `--cobertura-xml-report /opt/data/cache/scratch/mypy_t035_2 src` exit 0, `Success: no issues found in 4 source files`.
- Hygiene: `git diff --check` exit 0; only intended feature files changed; no credentials/local config/report/scratch artifacts added; frozen 001-003 artifacts unchanged. Live validation remains not requested/unverified.

## Phase 11 Convergence (T036)

Only the newly appended T036 slice was processed; all earlier tasks remain complete, checklist remains 16/16 checked, and no extension hooks file exists.

### T036 — Ambiguous duplicate next Link relations before collapse

Red (tests written before production edit, current tree at that point):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py -k "duplicate_next" > /opt/data/cache/scratch/t036_red.log 2>&1
# 4 failed, 1 passed, 161 deselected in 1.01 s; exit 1
```

Failures proved duplicate `next` Link header entries were collapsed by `requests.Response.links` (first entry discarded), so the transport followed the surviving later-page target instead of failing the logical read; collectors could verify later-page data or misclassify the probe. The one pre-change pass was the existing `test_pagination_rejects_duplicate_next_keys_and_canonical_cycles` control.

`src/kuper/gitlab_transport.py` now reads a raw `Link` header through `_raw_next_link` before consulting `response.links`: it parses all header entries, considers whitespace-split case-folded `rel` tokens, raises typed `continuation` failure `pagination next link is ambiguous` when more than one next relation is present without following any target, and still rejects a malformed next URL. Responses without a raw `Link` header (including existing fake links mappings) use the prior links-mapping path unchanged.

Green:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py -k "duplicate_next" > /opt/data/cache/scratch/t036_green_exact.log 2>&1
# 5 passed, 161 deselected in 0.89 s; exit 0
```

Regressions map: transport real-response `test_real_response_duplicate_next_link_relations_are_ambiguous` (`rel="next"` and `rel="next last"` duplicate entries: continuation kind, `ambiguous` diagnostic, one request, no sleep, no latch); collector real-response `test_real_response_duplicate_next_relations_keep_probe_unavailable` (probe gap `push range API unavailable`, not unsupported, no actual range reads, one probe request, three total calls) and `test_real_response_duplicate_next_relations_leave_range_unverified` (unverified push range gap with event scope, one range page request, no later-page verification, four total calls). The T035 multivalued-rel controls were run together (`-k "multivalued_link"`: **8 passed**) and remain green.

### Phase 11 validation

Separate suites:

- Unit: `tests/unit/test_gitlab_transport.py` **91 passed** (0.81 s); `tests/unit/test_push_evidence.py` **75 passed** (0.80 s); `tests/unit/test_push_discovery.py` **65 passed** (0.71 s); `tests/unit/test_commit_attribution.py` **44 passed** (0.70 s); exit 0 for each.
- E2E: whole `tests/e2e/test_trustworthy_reporting_offline.py` **146 passed** (46.98 s), exit 0.
- Subprocess: `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` **1 passed** (1.30 s), exit 0.
- Full offline suite from quickstart: **482 passed in 60.30 s**, exit 0 (478 previous + 4 newly discovered cases; no live/credentialed tests selected).
- Formatting/type/lint: black `--check` initially found **1 file would be reformatted** (`tests/unit/test_push_evidence.py`); formatted only that file; rerun **15 files unchanged**, exit 0. isort `--check-only src tests` exit 0. pylint exit 0, rated **9.49/10**. mypy `--cobertura-xml-report /opt/data/cache/scratch/mypy_t036_2 src` exit 0, `Success: no issues found in 4 source files`.
- Hygiene: `git diff --check` exit 0; only intended feature files changed; no credentials/local config/report/scratch artifacts added; frozen 001-003 artifacts unchanged. Live validation remains not requested/unverified.

## Phase 12 Convergence (T037)

Only the newly appended T037 slice was processed; all earlier tasks remain complete, checklist remains 16/16 checked, and no extension hooks file exists.

### T037 — Quoted semicolons in raw Link header parameters

Red (tests written before production edit, current tree at that point):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py -k "quoted_semicolon or malformed_link_header or malformed_quoted" > /opt/data/cache/scratch/t037_red.log 2>&1
# 9 failed, 1 passed, 166 deselected in 1.33 s; exit 1
```

Failures proved `requests.utils.parse_header_links` split parameters on semicolons inside quoted values: a header like `title="a;b"; rel="next"` lost the later `rel`, so the first page was silently treated as final and later pages were never followed; malformed/unterminated quoted values and malformed parameters were likewise treated as final pages instead of rejected. The one pre-change pass was the control where `rel="next"` preceded the quoted-semicolon parameter.

`src/kuper/gitlab_transport.py` now parses the raw Link header with its own quote- and angle-aware parser (`_parse_link_header` plus `_split_link_parameters`) instead of `requests.utils.parse_header_links`: comma-separated link entries and semicolon-separated parameters are split only outside quoted strings and angle brackets, quoted values with semicolons/commas are preserved and unquoted, duplicate/malformed parameters, unterminated quotes, and non-`<url>` entries raise the existing typed continuation malformation. Valid quoted-semicolon parameters before or after `rel` still yield a recognized next relation (including multi-valued rels); ambiguity detection and all existing continuation validation remain unchanged.

Green:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py -k "quoted_semicolon or malformed_link_header or malformed_quoted" > /opt/data/cache/scratch/t037_green.log 2>&1
# 10 passed, 166 deselected in 0.88 s; exit 0
```

Regressions map: transport real-response `test_real_response_quoted_semicolon_link_param_follows_next` (`title="a;b"; rel="next"`, `title="a;b"; rel="next last"`, and the rel-first control: later nonempty page followed and returned, two calls) and `test_real_response_malformed_link_header_is_typed_continuation_failure` (unterminated quoted value, valueless parameter, duplicate `rel`, non-link header: continuation kind, malformed diagnostic, one request, no sleep, no latch); collector real-response `test_real_response_quoted_semicolon_link_probe_follows_to_later_page` (probe reports unsupported after later nonempty page, two probe requests, no actual range reads), `test_real_response_quoted_semicolon_link_range_follows_to_later_page` (verified commit row, two range page requests), and `test_real_response_malformed_quoted_link_range_is_unverified` (incomplete status, unverified push range gap, one range request, no later page). Combined transport/evidence files re-ran **176 passed** (1.17 s) so T035/T036 real-header controls stayed green.

### Phase 12 validation

Separate suites:

- Unit: `tests/unit/test_gitlab_transport.py` **98 passed** (0.87 s); `tests/unit/test_push_evidence.py` **78 passed** (0.83 s); `tests/unit/test_push_discovery.py` **65 passed** (0.81 s); `tests/unit/test_commit_attribution.py` **44 passed** (0.72 s); exit 0 for each.
- E2E: whole `tests/e2e/test_trustworthy_reporting_offline.py` **146 passed** (46.92 s), exit 0.
- Subprocess: `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` **1 passed** (1.37 s), exit 0.
- Full offline suite from quickstart: **492 passed in 50.03 s**, exit 0 (482 previous + 10 newly discovered cases; no live/credentialed tests selected).
- Formatting/type/lint: black `--check` initially found **2 files would be reformatted** (`tests/unit/test_gitlab_transport.py`, `tests/unit/test_push_evidence.py`); formatted only those; rerun **15 files unchanged**, exit 0. isort `--check-only src tests` exit 0. pylint exit 0, rated **9.49/10**. mypy `--cobertura-xml-report /opt/data/cache/scratch/mypy_t037_2 src` exit 0, `Success: no issues found in 4 source files`.
- Hygiene: `git diff --check` exit 0; only intended feature files changed; no credentials/local config/report/scratch artifacts added; frozen 001-003 artifacts unchanged. Live validation remains not requested/unverified.

## Phase 13 Convergence (T038)

Only the newly appended T038 slice was processed; all earlier tasks remain complete, checklist remains 16/16 checked, and no extension hooks file exists.

### T038 — Link anchor context overrides

Red (tests written before production edit, current tree at that point):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py -k "anchor" > /opt/data/cache/scratch/t038_red.log 2>&1
# 6 failed, 1 passed, 176 deselected in 1.12 s; exit 1
```

Failures proved the parser captured a Link `anchor` parameter but ignored it, so a `next` link whose anchor pointed at an unrelated origin/path/query or fragment was followed and could supply verified evidence (probe could report unsupported, range could verify later-page commits) despite belonging to a different context. The one pre-change pass was the matching-context anchor control.

`src/kuper/gitlab_transport.py` now returns the parsed next entry (including its `anchor` parameter) from `_raw_next_link` and validates any `anchor` with `_validate_anchor` before following: the anchor is resolved against the current request URL and must match its scheme, canonical netloc, path, query and fragment; invalid/empty anchors or mismatching contexts raise typed `continuation` failures (`invalid anchor context`, `anchor is malformed`, `anchor does not match the request context`) before any request. The same validation applies to links-mapping fake responses that carry `anchor`.

Green:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py -k "anchor" > /opt/data/cache/scratch/t038_green.log 2>&1
# 7 passed, 176 deselected in 0.81 s; exit 0
```

Regressions map: transport real-response `test_real_response_next_link_anchor_context_override_is_rejected` (unrelated origin, same-origin different path, same-origin different query, fragment override: continuation kind, anchor diagnostic, one request, no sleep, no latch) and `test_real_response_next_link_anchor_matching_request_context_is_followed` (matching anchor control follows later page); collector real-response `test_real_response_anchor_override_keeps_probe_unavailable` (probe gap `push range API unavailable`, not unsupported, no actual range reads, one probe request) and `test_real_response_anchor_override_leaves_range_unverified` (unverified push range gap, one range page request, no later-page request, four total calls). Combined transport/evidence files re-ran **183 passed** (1.18 s).

### Phase 13 validation

Separate suites:

- Unit: `tests/unit/test_gitlab_transport.py` **103 passed** (0.86 s); `tests/unit/test_push_evidence.py` **80 passed** (0.84 s); `tests/unit/test_push_discovery.py` **65 passed** (0.75 s); `tests/unit/test_commit_attribution.py` **44 passed** (0.76 s); exit 0 for each.
- E2E: whole `tests/e2e/test_trustworthy_reporting_offline.py` **146 passed** (47.50 s), exit 0.
- Subprocess: `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` **1 passed** (1.42 s), exit 0.
- Full offline suite from quickstart: **499 passed in 52.17 s**, exit 0 (492 previous + 7 newly discovered cases; no live/credentialed tests selected).
- Formatting/type/lint: black `--check` initially found **1 file would be reformatted** (`tests/unit/test_push_evidence.py`); formatted only that file; rerun **15 files unchanged**, exit 0. isort `--check-only src tests` exit 0. pylint exit 0, rated **9.49/10**. mypy `--cobertura-xml-report /opt/data/cache/scratch/mypy_t038_2 src` exit 0, `Success: no issues found in 4 source files`.
- Hygiene: `git diff --check` exit 0; only intended feature files changed; no credentials/local config/report/scratch artifacts added; frozen 001-003 artifacts unchanged. Live validation remains not requested/unverified.


## Phase 14 Convergence (T039)

T039 validates Link anchors against the effective request URI prepared with the actual separate query parameters, rather than the unparameterized URL. Real `requests.Response` transport regressions cover missing and different filter contexts and matching absolute-path and query-relative contexts; collector regressions cover probe and range gaps without follow-up requests. No existing assertions were replaced.

- Red: `uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py -k t039` returned **5 failed, 1 passed, 183 deselected** before the transport fix. The wrong-query rejection was already passing.
- Green: the same command returned **6 passed, 183 deselected**, including real-response transport and collector tests.
- Offline unit, e2e and launcher-subprocess suite: `uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` returned **505 passed**; aggregate count includes unit, offline e2e and one subprocess test, not independently measured counts.
- `uv run --offline --no-project --with black black --check src/kuper/gitlab_transport.py tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py`: exit 0. `git diff --check`: exit 0. `PYTHONPYCACHEPREFIX=/opt/data/cache/scratch/t039-pycache python -m compileall -q src tests/unit/test_gitlab_transport.py tests/unit/test_push_evidence.py`: exit 0.
- No live GitLab instance was tested; offline acceptance does not certify deployed compatibility or production impact. Other lint/type gates were not rerun for this slice.


## Phase 15 Convergence (T040)

T040 normalizes only percent-encoded RFC unreserved query characters before comparing anchor contexts; reserved escaped bytes remain escaped, preserving delimiters and changed filter values. `test_t040_anchor_percent_encoded_unreserved_query` uses real responses and covers uppercase/lowercase escaped dots, changed filter values and escaped delimiters. No existing assertions were replaced.

- Red: `uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit/test_gitlab_transport.py -k t040` returned **2 failed, 2 passed, 107 deselected** before the fix; the two mismatch controls already passed.
- Green: the same command returned **4 passed, 107 deselected**; `-k 't040 or t039 or anchor'` returned **13 passed, 98 deselected**.
- Unit: `uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit` returned **362 passed**.
- Offline e2e: the same runner on `tests/e2e/test_trustworthy_reporting_offline.py` returned **146 passed**.
- Subprocess: the same runner on `tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess` returned **1 passed**.
- Black on the changed transport and test files initially returned exit 1 for the new hunk; after formatting that hunk, `uv run --offline --no-project --with black black --check src/kuper/gitlab_transport.py tests/unit/test_gitlab_transport.py` returned exit 0. `git diff --check` and `PYTHONPYCACHEPREFIX=/opt/data/cache/scratch/t040-pycache python -m compileall -q src tests/unit/test_gitlab_transport.py` returned exit 0.
- No live GitLab instance was tested; deployment compatibility and production impact remain unverified. Other lint/type gates were not rerun.

## Closing freeze note (2026-12-23)

Feature 004 is implemented and frozen on branch `develop`. Final offline baseline: plain `python -m pytest -q` passes 511 offline tests (6 live E2E tests deselected); Black, isort, pylint and mypy pass. No live GitLab validation was run; live validation remains opt-in and separately authorized. Cross-review with `COD-gpt-6.1-terra` (`low` reasoning) returned **PASS** with no blockers (one non-blocking warning about initial URL query-string filters). Review follow-up applied before freeze: pagination continuations must strictly advance the server-supplied page position; a lower or numerically equivalent page position (including leading-zero spellings) raises a typed continuation failure before any further request, with regressions `test_pagination_rejects_non_advancing_page_position` and `test_pagination_rejects_equal_page_position_with_equivalent_spelling`. Historical convergence logs above are unchanged.
