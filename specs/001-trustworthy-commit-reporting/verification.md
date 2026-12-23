# Verification Record: Trustworthy GitLab Commit Reporting

Date: 2026-12-22 (UTC). Environment: repository checkout `/workspace/python/kuper` with Python 3.13.5 and offline pytest venv (requests, PyYAML, pytest). No GitLab credentials, .env values, or live GitLab requests were used. Existing worktree changes were preserved.

## Host-side baseline (T001)

- `python -m pytest -q -p no:cacheprovider tests/unit`: 43 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess`: 1 passed.

## Offline acceptance runs (T023/T024)

- `python -m pytest -q -p no:cacheprovider tests/unit`: 87 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py`: 8 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess`: 1 passed (existing launcher/subprocess compatibility).
- `python -m compileall -q src tests`: clean.

New/updated offline coverage: transport rate gate/fake clock and pagination/throttle rules; service seam through one transport; reporting period validation before networking; Activity padded window and exact UTC filtering; push-evidence range resolution with immediate, cached, timeout, 404/500, missing-ref, creation, rewrite, deletion, late-page and MR corroboration cases; attribution with primary email, aliases, merge/squash results and exclusions; full-ID deduplication, short-ID collision, representative target preference and order stability; optional diff separation/ordering/failure retention; CLI/HTML contract and output failure; full-pipeline reference set with request timestamps including profile/pages/retry/diffs; HTML-only walkthrough.

Stale pre-existing unit tests that assumed default-branch scanning, membership scans, broad MR lookups, or commit-date filtering were replaced with the corresponding new behavioral coverage in the offline suites; valid config, profile, output escaping/template, and CLI validation/flow coverage was retained.

## Operator-owned live gate (T025)

Status: **live client-compatibility sample recorded; production impact unverified; live validation remains opt-in and separately authorized.** The historical sample below used user-provided `.env` credentials on `mrachuta-public/kuper-e2e` and was **not read-only**: it created and deleted temporary branch `test/live-converge-1797978914146747158`. No separate written authorization record for those write actions is present in this repository. Offline fixtures establish client behavior only and do not close the production-impact gate recorded in `quickstart.md`; past and future live validation remains an opt-in, separately authorized procedure.


## Convergence phase (T026–T033)

Date: 2026-12-22 (UTC). Same offline environment. Commands rerun after convergence changes:

- `python -m pytest -q -p no:cacheprovider tests/unit`: 104 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py`: 12 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess`: 1 passed.
- `python -m compileall -q src tests`: clean.

Convergence implementation evidence:

- T026/T027/T031: push ranges now read paginated commits from `GET /projects/:id/repository/commits?ref_name=BEFORE..AFTER` (direct `git BEFORE..AFTER` semantics), with a bounded same-ref capability probe. Diff-producing `/repository/compare` is no longer used; merge-request membership is never accepted as push-membership proof; failures, rewritten/divergent ranges, unsupported range APIs, malformed entries, invalid full IDs and missing author identities produce scoped `push evidence` gaps. Regression tests cover failed-range-with-MR, creation-with-MR, direct-vs-merge-base fixture, divergent rewrite, unsupported range compatibility, late range page failure, malformed entries/SHAs/author emails, and no `/repository/compare` or diff requests when optional details are off.
- T029: generated merge/squash exclusion uses commit-scoped `GET /projects/:id/repository/commits/:sha/merge_requests` with per-commit caching; no project MR list or period `updated_after` window is used. Unavailable/malformed classification records a `commit classification` gap and excludes the unverifiable commit. Regression tests cover old-MR generated results and classification failure/malformed response.
- T028: `GitLabTransport` latches a terminal error after a second throttle, missing/invalid `Retry-After`, or excessive delay; all later requests raise without network/sleeps. Collector preserves previously verified rows, stops range/classification/optional-diff requests, marks undelivered optional details unavailable, and records a `request limit / terminal throttling stop` gap. Tests cover required and optional request paths.
- T032: terminal and HTML summaries render all accepted author identities (`scope.authors`) and the effective omitted-end run-start cutoff (`period.end_at=null`, `period.cutoff` shown as UTC timestamp with run-start cutoff label), with matching-output assertions.
- T033: full-pipeline offline fixtures added for direct-range vs merge-base, MR-only fallback rejection, terminal-throttle cessation with preserved rows/no diffs, plus omitted-cutoff/author rendering. Existing unit/e2e fixtures were migrated from `/repository/compare` mocks to revision-range mocks; stale `compare_timeout` and MR-commit fallback tests were replaced by the range/classification/validation regressions above while preserving all valid coverage (config/profile/output/CLI tests unchanged).

Rewritten legacy tests mapping: `test_push_discovery.py` and `test_push_evidence.py` compare mocks/assertions -> direct revision-range mocks/assertions (plus new convergence cases); `test_report_details.py` and `test_kuper_unit.py` compare handler -> commits-list range + classification handlers; `test_commit_attribution.py` MR-commit recovery assertion -> commit-scoped classification endpoint assertion, plus old-MR and unavailable-classification cases; `test_report_identity.py` compare mocks + MR associations -> range mocks + commit MR associations; `test_trustworthy_reporting_offline.py` compare sequences -> range sequences, plus T032/T033 cases. No test group was deleted to reach green.

Live compatibility sample (historical, T025/T033 boundary, using `.env` credentials without displaying them; **not read-only**): GitLab.com `/api/v4/version` returned `19.8.0-pre`; read-only API probes verified revision-range commit lists, same-ref empty probe and commit-associated merge requests; temporary branch `test/live-converge-1797978914146747158` was created in `mrachuta-public/kuper-e2e` to produce a created-branch push `da671a58` (unresolved) and ordinary update `2ff94bcb`, and one KUPer run returned exit 1, incomplete status, `unverified branch creation` gap, verified row `2ff94bcb` dated 2026-12-22 22:35, and no token. Temporary branch deleted after the sample. Production load/impact remains unmeasured; live validation remains an opt-in, separately authorized procedure.


## Phase 8 convergence (T034–T036)

Date: 2026-12-22 (UTC). Offline rerun:

- `python -m pytest -q -p no:cacheprovider tests/unit`: 113 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py`: 12 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess`: 1 passed.
- `python -m compileall -q src tests`: clean.

Changes verified:
- T034: commit classification now uses paginated `get_paginated` over every same-origin next link under the governed transport; a generated result found on a later page is excluded (`complete`), while a failed second page, malformed page payload, or pagination loop yields an incomplete `commit classification / commit classification unavailable` gap. New regressions in `test_commit_attribution.py` cover later-page generated exclusion, HTTP 500 later page, malformed later page, and loop detection with exact request counts.
- T035: coverage-phase terminal throttling still adds `request limit / terminal throttling stop`; terminal throttling that occurs only during optional diff retrieval no longer adds a coverage gap or changes complete coverage to incomplete, and remaining requested diffs are marked unavailable with no further requests. Updated/added regressions in `test_push_evidence.py` cover complete coverage preserved (no gaps, detail unavailable, only first diff requested) and an existing required gap not masked or augmented by the optional-phase stop.
- T036: range entries now require valid full-SHA `parent_ids` evidence; multi-parent merge commits are excluded even without an associated merge request, while missing/not-list/invalid parent evidence yields an incomplete `commit classification / ambiguous merge parent evidence` gap without issuing classification requests. Regressions in `test_push_evidence.py` cover non-MR merge exclusion with an ordinary sibling retained and three ambiguous-parent variants.

No legacy test groups were deleted; existing tests were updated only for the changed T035 optional-throttle contract and new T034/T036 behavior. Tasks T034–T036 are marked `[X]`.


## Phase 9 convergence (T037–T038)

Date: 2026-12-22 (UTC). Offline rerun:

- `python -m pytest -q -p no:cacheprovider tests/unit`: 129 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py`: 12 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess`: 1 passed.
- `python -m compileall -q src tests`: clean.

Changes verified:
- T037: Every associated merge request is now validated for both `merge_commit_sha` and `squash_commit_sha`; explicit `None` is accepted as a valid no-result value, while missing keys, non-string/malformed values, empty strings, and short identifiers yield an incomplete `commit classification / malformed classification response` gap with the offending field/iid described and the commit excluded. Regressions in `test_commit_attribution.py` cover explicit nulls (ordinary commit retained) and seven missing/malformed variants including a matching squash value paired with a missing merge field; exact classification request count asserted.
- T038: Deletion-signal events now require both deletion action/name, no non-zero after commit, explicit integer `commit_count == 0`, and a full non-zero previous-tip SHA before adding no commits. Contradictions (after SHA, positive count, action/action_name mismatch) yield `contradictory deletion evidence`; missing/malformed count, missing/zero/invalid previous tip yield `insufficient deletion evidence`; all are scoped event gaps with no range requests. Valid confirmed deletions with zero or missing after metadata remain complete zero-add results. Regressions in `test_push_evidence.py` cover valid variants plus 7 contradictory/insufficient variants.
- Existing valid deletion fixture was updated to include the required `commit_count=0`; no valid coverage removed. Tasks T037–T038 are marked `[X]`.


## Constitution gate (2026-12-23, ratified v1.0.0)

Constitution v1.0.0 (ratified 2026-12-23) requires deterministic local tests and the configured Black, isort, pylint and mypy gates before review. The 2026-12-22 runs above recorded tests only; this section records the missing gate for the completed 001 change set (analysis issue C1). Offline only: no GitLab traffic or credentials were used. Environment: Python 3.13.5 with the `.[dev]` tools available (`lxml` installed for mypy's Cobertura output).

To pass the gate, the configured Black/isort formatting was applied to `src` and `tests`; the unused `requests` import was removed from `src/kuper/gitlab_activity.py`; and the NaN check `seconds != seconds` in `src/kuper/gitlab_transport.py` became `math.isnan(seconds)`. No behavior or test-assertion changes.

- `python -m black --check src tests`: pass (15 files unchanged).
- `python -m isort --check-only src tests`: pass.
- `python -m pylint --rcfile=pyproject.toml src/kuper`: exit 0, rated 9.77/10 (configured `fail-under = 8`). Remaining messages are complexity/size reports (`too-many-branches`/`statements`/`locals`, `too-many-instance-attributes`/`arguments`), a `use-maxsplit-arg` hint in `KuperOutput.generate_report`, and the lazy `from .cli import build_report_period` producing `cyclic-import` between `kuper.cli` and `kuper.gitlab_activity`.
- `python -m mypy --cobertura-xml-report <scratch dir> src/kuper`: exit 0, no issues in 4 source files.
- `python -m pytest -q -p no:cacheprovider tests/unit`: 130 passed.
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py`: 27 passed (includes spec 002 cases added after the 001 verification).
- `python -m pytest -q -p no:cacheprovider tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess`: 1 passed.
- `python -m compileall -q src tests`: clean.

Limits: these runs used Python 3.13.5; Python 3.9 compatibility (Constitution I) remains unverified because no 3.9 interpreter is available (static scan found no 3.10+ syntax). Gate results apply to the working tree at 2026-12-23 11:17 UTC; later spec 002 edits to shared files require re-running the same commands.

## Freeze note (2026-12-23)

Feature 001 is implemented and frozen on branch `develop`. Final offline baseline: plain `python -m pytest -q` passes 259 offline tests (6 live E2E tests deselected); Black, isort, pylint and mypy pass. Live validation remains an opt-in, separately authorized procedure; no default pytest run makes GitLab network calls. Review follow-up applied before freeze: non-object Activity entries now record a `discovery / malformed activity entry` gap with a unit regression, and the opt-in live duplicate test no longer asserts retired `INFO: Skipping duplicate commit` output (it still asserts each commit is listed exactly once). Historical convergence logs above are unchanged.
