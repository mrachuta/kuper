# Implementation Plan: Content-Based Commit Deduplication

**Branch**: `develop` (actual Git branch, unchanged) | **Date**: 2026-12-25 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/011-content-deduplication/spec.md`; Spec Kit logical feature `011-content-deduplication`.

## Summary

Add stateless, run-local content deduplication after existing qualification and exact full-identifier deduplication. When two or more unique qualified full identifiers remain, read each representative commit's complete diff through the existing governed transport, classify non-comparable payloads, compute a deterministic SHA-256 canonical content fingerprint with standard-library code only, and collapse comparable duplicate groups into one row with the earliest qualifying UTC push date, 001 representative precedence and `duplicate_content_merged` advisories. Non-comparable commits remain separate rows with `non_comparable_diff` advisories (except empty-list diffs, which are silent), while a deduplication-required diff failure fails closed with a commit-scoped coverage gap and omits the unverified commit. Cache successful diff payloads per `(project_id, sha)` for the run so `--report` detail rendering reuses them without a second request and single-commit optional-detail behavior stays under 002. Reuse 010's advisory collection/rendering/redaction unchanged and raise the 006 live ceiling for two new opt-in cherry-pick and rebase cases. See [research](research.md), [data model](data-model.md), [contract](contracts/content-deduplication.md) and [quickstart](quickstart.md).

## Technical Context

**Language/Version**: Python 3.9+; existing tooling targets configured in `pyproject.toml`.

**Primary Dependencies**: Existing Requests and PyYAML only; standard-library `json`, `re` and `hashlib` for normalization and SHA-256; no new runtime dependencies and no Git executable dependency.

**Storage**: Run-local in-memory diff payload cache keyed by `(project_id, lowercase sha)`, plus per-run unique qualified full-identifier records, canonical classification/fingerprints, content groups and advisory accumulators; no persistent or cross-run state, no configuration change.

**Testing**: pytest unit tests with simulated GitLab transport and fake clocks, transport pagination/terminal regressions, HTML/CLI parity and redaction tests, offline CLI/HTML subprocess tests, the full default offline suite, configured static checks, and two opt-in `live_e2e` cases (collect-only/offline selection-matrix regressions only during delivery).

**Target Platform**: Existing Python CLI environments; GitLab.com and Self-Managed GitLab 16+ (`collapsed`/`too_large` are documented from GitLab 18.4 and are treated as false when absent).

**Project Type**: Single-package CLI.

**Performance Goals**: One complete paginated diff read at most per unique qualified full identifier per run; zero deduplication diff reads with zero or one unique qualified full identifier; zero second diff reads per `(project_id, sha)` when `--report` renders cached details; 50–200 unique commits per month remain within the shared 3-request-starts-per-second gate (about 17–67 seconds of diff request starts without `--report`).

**Constraints**: Read-only same-origin GET only with no cross-origin redirects followed and `PRIVATE-TOKEN` header-only; reuse the existing commit diff route and validated same-origin pagination; shared 3-requests-per-second gate, `Retry-After` and terminal-stop policy; CRLF-to-LF and hunk-header normalization while preserving exact content and leading indentation; strict fail-closed deduplication diff failures; preserve 001/002/004/005/006/008/009/010 output, redaction, coverage and parity contracts except the explicit diff-read amendment and two added advisory types.

**Scale/Scope**: One report run for one developer and one GitLab instance; typical 50–200 qualified commits per month; one content deduplication phase, two advisory types and two new opt-in live scenarios.

## Constitution Check

| Gate | Pre-research | Post-design |
| --- | --- | --- |
| I. Stack and layout | Pass: existing `src/kuper/` package, unit/e2e tests and `specs/` layout; no runtime dependency change. | Pass: one new small standard-library module `src/kuper/content_dedup.py`, collector changes in `src/kuper/gitlab_activity.py`, tests, README and feature artifacts. |
| II. Local verification | Pass: planning baseline commands and results recorded in [research](research.md#planning-evidence); regression coverage required before review. | Pass: [quickstart](quickstart.md) defines the offline matrix, CLI/HTML parity checks, selection counts and static gates; new tests must exist before they verify the feature. |
| III. Secrets and artifacts | Pass: simulated transport and dummy credentials only; no live secrets or artifacts. | Pass: fetched diff payloads stay in memory and out of diagnostics/advisories; fixed safe gap text, existing 005 redaction and HTML guards, scratch output directories. |
| IV. Operational safety | Pass: offline validation default; no live GitLab calls during planning or implementation. | Pass: live cases 10 and 11 are a separately authorized release gate using existing normal run-owned branch pushes only; no new force-push allowance. |
| V. Trustworthy reporting | Pass: read-only evidence; deduplication failures are explicitly incomplete and never presented as verified rows. | Pass: unverified deduplication diffs fail closed and omit the commit with a coverage gap; non-comparable commits never falsely merge; advisories stay separate from gaps. |

## Project Structure

### Documentation (this feature)

```text
specs/011-content-deduplication/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/content-deduplication.md
├── checklists/requirements.md
└── tasks.md                      # Future /speckit-tasks output
```

### Source Code (repository root)

```text
src/kuper/
├── content_dedup.py               # Pure diff entry validation, non-comparable classification and canonical SHA-256 fingerprint
└── gitlab_activity.py             # Fixed-order content dedup phase, run-local diff cache, merge/date/representative rules, fail-closed gaps, advisory ledger extension, cached HTML detail reuse
tests/
├── unit/support.py                # FakeGitLab diff route recording/defaults and paginated/failure/entry-shape fixtures
├── unit/test_content_deduplication.py  # New focused normalization, merge, non-comparable, failure, cache and advisory regressions
├── unit/test_report_details.py    # Amend multi-commit no-diff expectations; preserve single-commit optional-detail 002 behavior
├── unit/test_push_evidence.py     # Audit call counts, rate windows, terminal-stop and no-diff assertions under the explicit amendment
├── unit/test_report_html_safety.py / test_kuper_unit.py  # Advisory rendering, ordering, escaping, redaction and parity for new types
├── e2e/test_offline_reporting_e2e.py  # End-to-end terminal/HTML parity, row collapse, gap/exit behavior and request traces
├── e2e/test_kuper_e2e.py          # Existing live cases plus two new opt-in cherry-pick/rebase cases (10th/11th)
└── e2e/test_live_harness_offline.py  # Selection matrix updated to eleven sandbox / twelve live / fourteen collected nodes
README.md                          # Diff-read amendment, deduplication behavior, limitations and eleven live sandbox cases
specs/006-automated-live-e2e/spec.md and contracts/live-e2e.md  # Ceiling references updated via this feature's contract
```

**Structure Decision**: Keep the pure normalization/classification/fingerprint logic in a small module `src/kuper/content_dedup.py` so it is deterministic, standard-library-only and directly unit-testable; keep collection order, transport calls, cache lifetime, row merging, gap/omission and advisory accumulation in the existing `KuperService.get_gitlab_commits` path in `src/kuper/gitlab_activity.py`. Reuse existing `GitLabTransport.get_paginated` and the generic advisory rendering in `cli.py`/`templates/template.html` unchanged; add focused unit coverage rather than further enlarging large collector test files. Amend the 006 live contract and active documentation through this feature's contract. No new package, service, config key, CLI flag, output mode or endpoint family.

## Implementation Sequence

1. **Offline regressions first**: Add `tests/unit/test_content_deduplication.py` covering canonical normalization (metadata ignored, sorted files, CRLF/LF, hunk-header stripping, preserved indentation/content, deterministic digest), classification (empty list, binary marker without hunks, `too_large`, `collapsed`, missing/empty non-metadata diff, pure metadata-only changes, invalid entry shapes), collector merge/date/representative/advisory counting, zero/one-identifier skip, pagination and per-run cache reuse with `--report`, diff failure omission/gap/incomplete/exit 1, terminal-stop fail-closed behavior, excluded projects and terminal/HTML parity/redaction. Add transport tests only if existing pagination coverage leaves a gap. Audit and update existing tests whose multi-commit no-diff, call-count, terminal-stop or optional-detail expectations conflict with the explicit amendment; preserve single-commit 002 behavior tests and never suppress legitimate dedup diff reads to satisfy old traces.
2. **Extend test doubles**: Change `FakeGitLab` default diff response to an empty list `[]` so legacy multi-commit fixtures neither merge accidentally nor gain advisories; keep explicit `add_diff` fixtures for comparable content, shifted hunks, metadata-only changes and non-comparable variants. Record diff reads separately, support paginated diff sequences and failure/decode/shape/entry-mutation responses, and ensure unsupported or terminal responses behave through the existing transport.
3. **Pure normalization module**: Implement `src/kuper/content_dedup.py` with entry-structure validation, per-entry comparability classification (including metadata-only vs missing/empty, binary marker, flags), canonical entry sorting/serialization (CRLF→LF, strip `@@ ... @@` lines, preserve exact remaining text and leading indentation) and SHA-256 hex digest; no transport, no Git, no persistent state.
4. **Collector dedup phase**: After exact full-identifier deduplication and before coverage status/optional details, preserve per-SHA earliest timestamp and source priority; when two or more unique rows exist, fetch each representative `(project_id, sha)` diff through `get_paginated` with `per_page=100`, cache successful payloads by `(project_id, sha)`, validate/classify, omit fetch-failed commits with a `content deduplication / unverified commit diff` gap scoped to the affected commit, stop and omit remaining unverified rows after a terminal stop, merge comparable groups with earliest UTC date and 001 representative tie-breakers, record `duplicate_content_merged` (suppressed count by representative path/branch) and `non_comparable_diff` (unique SHA set by representative path/branch, excluding empty-list commits) through `_AdvisoryLedger`; keep single-commit and zero-row paths free of dedup diff reads.
5. **Optional detail reuse and output**: In the existing `fetch_diffs` phase, use cached payloads for surviving rows without another request; keep single-commit report-only diff failure behavior (`detail unavailable`, complete coverage unchanged). Confirm generic terminal/HTML advisory lines, ordering, empty-section omission, 005 redaction and literal escaping work for both new advisory types without template or metadata-structure changes; verify gap rendering for the new reason.
6. **Live contract amendment and docs**: Add the 10th (cherry-pick) and 11th (rebase with shifted context) opt-in sandbox cases as normal pushes to run-owned branches—no force push, no remote rewrite—using existing harness helpers and guarded subprocess/trace checks; amend 006 spec/contract ceiling from nine/twelve to eleven sandbox / twelve live / fourteen collected nodes, update README, selection-matrix expectations and quickstart release gate. Do not execute live tests.
7. **Validation**: Run focused dedup/collector/report suites and the full default offline suite; run configured static checks per [quickstart](quickstart.md); verify collect-only live counts offline (eleven sandbox, one read-only, two offline, fourteen total); record post-change commands/results separately from the pre-change baseline and leave live execution as a separately authorized unverified gate.
