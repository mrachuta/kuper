# Verification: Report Advisories and Rewrite Detection

**Date**: 2026-12-25 | **Planned baseline**: `develop` at `852165c` | **Constitution**: v1.0.0

All offline runs used cached dependencies via `uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML`, live opt-in environment variables unset, and fresh `mktemp -d` basetemp directories. No credentialed or live GitLab call was made.

## Pre-change baseline (from planning research)

- Focused baseline (`tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py`): **189 passed**.
- Full default offline baseline: **898 passed, 8 deselected** in 49.36s.
- Collect-only baseline: `-m live_e2e` **7/10 collected (3 deselected)**; `-m live_e2e_readonly` **1/10 collected (9 deselected)**; unfiltered `tests/e2e/test_kuper_e2e.py` **10 collected**.
- Not run at baseline: Black, isort, pylint, mypy, browser review, live tests.

## Task execution and red/green evidence

### US1 — advisory layer and report rendering (T004–T012)

- Red (`/opt/data/cache/scratch/impl010/us1_red.log`): **9 failed, 1 passed** across the new ledger/CLI/HTML/e2e tests. The one pre-existing pass was the zero-advisory omission assertion (the section did not yet exist).
- New-test triage: two e2e assertions initially checked the bare substring `advisory-section`/`coverage-alert` against packaged HTML, which also contains CSS rules for those classes; corrected assertions to the rendered `class="..."` attribute and re-measured. This was an assertion fixture fix, not a missing production mechanism.
- Green after implementation (`us1_green2.log`): **10 passed**.
- Related legacy suites (`us1_related.log`): **106 passed**, covering `tests/unit/test_kuper_unit.py`, `tests/unit/test_report_html_safety.py`, and `tests/e2e/test_offline_reporting_e2e.py`.
- Legacy raw-slot regression updated to include the new renderer-built `report_advisories` slot and reject metadata injection; `tests/unit/test_report_html_safety.py` **32 passed** (`us1_html_legacy.log`).
- Checkpoint: T012 verified terminal/HTML advisory parity, deterministic order/counts, omission when empty, complete/exit-0 non-fatal behavior and verified-zero wording preservation.

### US2 — force-push history-rewrite detection (T013–T023)

- Initial red (`us2_red.log`): **13 failed, 6 passed** (transport method missing, collector reverse checks absent, harness validator missing, e2e outcomes absent). The 6 pre-existing passes were the four skip-event cases (`equal`, `deletion`, `creation`, `invalid`) and unsupported-probe/failed-forward skip assertions, which already hold without reverse detection.
- New-test triage: three e2e tests used an undefined local `B` constant; fixed to `sha("b")` and re-ran the red slice (`us2_red2.log`) → **5 failed, 1 passed**. No production edit was made before this re-measurement.
- Transport implementation green (`us2_transport_green.log`): **3 passed** for single-page list read, empty/no-continuation, empty/continuation fail-closed, non-list/decode/redirect, retry/gate/origin/token delegation.
- Collector reverse detection green (`us2_collector_green.log`): selected reverse-range tests passed; subsequent full US2 focused runs:
  - `tests/unit/test_push_evidence.py` after trace updates: **137 passed** (`push_evidence_green.log`).
  - `tests/e2e/test_offline_reporting_e2e.py` after trace updates and new tests: **58 passed** (`e2e_green.log`).
- Harness force-push authorization green (`us2_harness_green.log`): **1 passed** (owned-branch-only lease validator and generic force rejection).
- Live case T022 authored and collect-only checked (`collect_after_us2.log`): `-m live_e2e` → **8/11 collected (3 deselected)**. Not executed live.

### US3 — rewritten third-party commit detection (T024–T027)

- Red (`us3_red.log`): **4 failed, 8 passed, 15 deselected**. The pre-existing passes covered failed-creation isolation, six unusable-committer cases (absent/null/number/blank/no-`@`/non-matching), and malformed-author strictness; the four failures expected advisory records.
- Green after shared verified-entry detection (`us3_green2.log`): **27 passed** in `tests/unit/test_advisories_and_rewrites.py`.
- US3 verification (`us3_verify.log`): `tests/unit/test_advisories_and_rewrites.py`, `tests/unit/test_commit_attribution.py`, and `tests/e2e/test_offline_reporting_e2e.py` → **182 passed**.
- Live case T026 authored and collect-only checked (`collect_after_us3.log`): `-m live_e2e` → **9/12 collected (3 deselected)**. Not executed live.

### US4 — retention, scope privacy and boundaries (T028–T031)

- T028/T029 acceptance regressions ran after the US1–US3 mechanisms were already in place: **5 passed on first run** (`us4.log`). These are preservation/acceptance checks supplied by earlier slices, not claimed red/green defects:
  - earlier row/date retained after force-push rewrite;
  - excluded project silent while included sibling gets reverse check;
  - advisory-only 008 scope visibility with zero included rows and no excludes/full-scope/aliases;
  - dummy credential and markup/Polish text redaction and literal HTML rendering;
  - advisory without `--report` produces terminal output only and zero optional diff reads.
- T030 required no production edits; collector exclusion placement, occurrence retention and renderer limited fields already satisfied the tests.

### Live E2E amendment and offline selection

- T032/T033 updated `README.md`, `specs/006-automated-live-e2e/spec.md`, `contracts/live-e2e.md`, and `quickstart.md` for nine sandbox cases/ten live cases (twelve collected nodes) and the scoped run-owned force-push allowance.
- T034 updated `tests/e2e/test_live_harness_offline.py` selection-matrix expectations; focused selection checks passed: **2 passed** (`selection_green.log`), including `9/12` live selection and `1/12` read-only selection with no overlap.

## Legacy-test triage and replacement coverage

The reverse-range read legitimately adds one request per eligible pair, so legacy trace assertions were updated to model the new contract while keeping or strengthening request/rate checks:

| Legacy file / test | Old behavior asserted | Updated coverage |
| --- | --- | --- |
| `tests/unit/test_push_evidence.py::test_repeated_and_distinct_ranges_preserve_earliest_timestamps_and_cache_lookups` | 2 range calls | 2 forward + 2 reverse refs (`per_page=1`), preserving rows/dates/caching |
| `...::test_push_range_uses_direct_revision_range_and_no_compare_or_diff_when_off` | `[A..B]` | forward `[A..B]` + reverse `[B..A]`, no compare/diff |
| `...::test_divergent_rewritten_history_reports_only_direct_range_commits` | one range ref | forward + reverse refs for divergent pair |
| `...::test_probe_runs_once_and_exact_ranges_are_direct_for_compatible_instance` | probe dict without params | probe params `{ref_name, per_page: 1}`, forward + reverse refs |
| `...::test_divergent_and_verified_empty_direct_ranges_avoid_merge_base_rows` | forward refs sorted | forward + reverse refs sorted |
| `...::test_real_response_multivalued_link_follows_to_nonempty_later_page[range]` | 2 range calls | forward paginated calls + 1 reverse call |
| `...::test_real_response_quoted_semicolon_link_handling[range-None]` | 2 range calls | forward paginated calls + 1 reverse call |
| `tests/unit/test_push_discovery.py` five range-ref tests | `range_refs` included all ranges | `range_refs` forward-only + explicit `reverse_refs` assertions, preserving padded-window/scope/exclusion checks |
| `tests/e2e/test_offline_reporting_e2e.py` full-pipeline trace tests (3) | probe+range counts | added reverse-read counts and explicit reverse ref assertions; rate-window check retained |
| `tests/unit/test_report_html_safety.py::test_raw_html_slots_are_renderer_built_and_not_overridable` | 3 raw slots | 4 raw slots including `report_advisories`; injected markup still ignored |
| `tests/e2e/test_live_harness_offline.py` selection matrix | 7 sandbox / 10 total / selector 7 | 9 sandbox / 12 total / selector 9 (live `9/12`, read-only `1/12`) |

No test group was deleted or weakened to reach green; no legacy case was removed. The worker was not delegated.

## Task wording/contract reconciliation

No task sentence contradicted the spec/contracts. T011 and T030 are recorded as documentation/regression updates; T030 needed no production fix. The contract's precedence rules were implemented and tested: reverse failures fail closed with a gap and never emit `history_rewrite`; malformed `committer_email` skips advisory only; failed creation walks emit only `unverified branch creation` and no third-party advisory; author matching/non-matching precedence preserves author-only qualification. Active 006 contract/spec/quickstart/README bound mentions were reconciled; historical 006/009 verification records remain historical.

## Static checks

- HEAD baseline formatter check (copies of the 8 existing changed-and-tracked files under `/opt/data/cache/scratch/impl010/head`): Black `--check` → **rc 0, 8 files unchanged**.
- Initial Black `--check` on changed files (`black_check.log`): 9 files would reformat (all new/changed hunks; baseline clean).
- Applied Black to changed files (`black_apply.log`): 9 reformatted, 6 unchanged; final Black `--check` (`black_check2.log`): **rc 0, 15 files unchanged**.
- isort `--check-only` on all changed Python files: **rc 0**.
- pylint on all 15 changed Python files (`pylint_all.log`): **rc 0**, rated **9.46/10**.
- mypy on all 15 changed Python files (`mypy_all.log`): **rc 0**, **Success: no issues found in 15 source files**.
- `git diff --check`: **rc 0** clean; no trailing whitespace introduced. Existing `.gitignore` already covers `__pycache__/`, `*.pyc`, `.venv`, `reports/*`, `commit_report*.html`, `.env`; no ignore changes required.
- No credentials, local config files, or generated reports entered the index/diff.

## Final offline verification (after formatting)

Commands (literal from `specs/010-report-advisories-and-rewrite-detection/quickstart.md`, live opt-ins unset):

```bash
cd /workspace/python/kuper
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)" \
  tests/unit/test_advisories_and_rewrites.py tests/unit/test_gitlab_transport.py \
  tests/unit/test_report_html_safety.py tests/unit/test_kuper_unit.py \
  tests/e2e/test_offline_reporting_e2e.py

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"
```

- Focused suite (`focused_quickstart_final.log`): **341 passed** in 2.76s.
- Full default suite (`full_offline_final.log`): **944 passed, 10 deselected** in 47.90s.
- Split check after formatting:
  - `tests/unit` (`unit_final.log`): **688 passed** in 7.49s.
  - `tests/e2e` (`e2e_final.log`): **256 passed, 10 deselected** in 38.99s.
  - Sum check: 688 + 256 = **944 passed**, matching the combined run; deselected 10 matches the two new opt-in live cases plus prior live cases.
- Baseline delta: +46 offline passing tests (944 − 898), +2 deselected live tests (10 − 8).
- Collect-only offline matrix:
  - `-m live_e2e tests/e2e/test_kuper_e2e.py` with dummy opt-in: **9/12 collected (3 deselected)**.
  - `-m live_e2e_readonly ...`: **1/12 collected (11 deselected)**.
  - Unfiltered `tests/e2e/test_kuper_e2e.py`: **12 collected**.
- Feature-to-verification mapping:
  - US1 advisory aggregation/dedup/sort/omission/parity/non-fatal/verified-zero: `tests/unit/test_advisories_and_rewrites.py`, `tests/unit/test_kuper_unit.py`, `tests/unit/test_report_html_safety.py`, `tests/e2e/test_offline_reporting_e2e.py`.
  - US2 reverse-range transport/cache/trigger/skip/fail-closed/gap/exit: `tests/unit/test_gitlab_transport.py`, `tests/unit/test_advisories_and_rewrites.py`, `tests/e2e/test_offline_reporting_e2e.py`, `tests/unit/test_push_evidence.py`, `tests/unit/test_push_discovery.py`.
  - US3 rewritten third-party range/creation/exclusions/no-gap/malformed/author-only: `tests/unit/test_advisories_and_rewrites.py`; existing strict author/classification regressions in `tests/unit/test_commit_attribution.py` passed.
  - US4 retention/exclusion/008 advisory scope/005 redaction/literal/no-report: `tests/unit/test_advisories_and_rewrites.py`, `tests/e2e/test_offline_reporting_e2e.py`.
  - Live harness authorization/selection: `tests/e2e/test_live_harness_offline.py`.
  - Documentation/contract: `README.md`, `specs/006-automated-live-e2e/{spec.md,contracts/live-e2e.md,quickstart.md}`.

## Live gate (unexecuted)

- T035/T036/T037 offline gates completed; no live/credentialed test was run.
- `test_live_e2e_force_push_history_rewrite` and `test_live_e2e_rewritten_third_party_commit` are authored, marked `live_e2e`, and collect-only offline verified. Explicit operator authorization, credentials, sandbox target/SSH identities, and post-convergence execution remain required; live behavior is **unverified/pending** and must not be reported as passed. No live GitLab requests, sandbox writes, force-pushes, or merges occurred during implementation.

## Convergence T038 — nine-sandbox composition wording (documentation-only)

- T038 corrects the partially stated T033 live-case composition in `specs/006-automated-live-e2e/spec.md` (Independent Test, FR-004, SC-003), `specs/006-automated-live-e2e/contracts/live-e2e.md` (`live_e2e` table row) and `specs/006-automated-live-e2e/quickstart.md` (selection paragraph and sandbox-run expectation). All now state seven pre-010 sandbox cases (six 006 baseline scenarios plus the 009 branch-creation/reference-fallback case) plus the two 010-amended scenarios = nine sandbox cases / ten live cases including the read-only smoke check / twelve collected nodes, replacing the earlier "six baseline plus two" phrasing.
- Scope: documentation-only; no Python source, tests, selection-matrix counts or test expectations changed. Existing offline counts remain valid for the unchanged code/test bytes: focused **341 passed**, full **944 passed, 10 deselected**, split unit **688 passed** / e2e **256 passed, 10 deselected**, collect-only **9/12 live_e2e**, **1/12 live_e2e_readonly**, **12 collected**. The T034 selection-matrix test already expects nine sandbox / twelve total and was not altered.
- Checks after wording edits: no old "six baseline plus two" composition remains in the three amended files; all relative Markdown links resolve; `git diff --check` clean (rc 0). No live test was run; live gate remains pending/unverified.
