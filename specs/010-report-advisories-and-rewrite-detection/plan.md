# Implementation Plan: Report Advisories and Rewrite Detection

**Branch**: `develop` (actual Git branch, unchanged) | **Date**: 2026-12-25 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/010-report-advisories-and-rewrite-detection/spec.md`; Spec Kit logical feature `010-report-advisories-and-rewrite-detection`.

## Summary

Add a structured, non-fatal `advisories` collection to the collector result, terminal output and 008 HTML report. Detect two auditable events without changing coverage status: (a) a bounded single-page reverse-range check (`after..before`, `per_page=1`) confirming non-fast-forward force-push history rewrites and failing closed with the existing `push evidence / unverified push range` gap when the check cannot be verified; and (b) rewritten third-party commits observed in already-verified forward ranges and 1–30 branch-creation walks, where a non-matching `author_email` paired with an accepted-identity `committer_email` stays excluded and contributes a deduplicated advisory. Preserve all existing rows, dates, coverage, exit behavior, request limits and redaction contracts; add two explicitly bounded opt-in live scenarios under an amended 006 sandbox-case ceiling. See [research](research.md), [data model](data-model.md), [contract](contracts/advisories-and-rewrite-detection.md) and [quickstart](quickstart.md).

## Technical Context

**Language/Version**: Python 3.9+; existing tooling targets configured in `pyproject.toml`.

**Primary Dependencies**: Requests and PyYAML; no new dependencies.

**Storage**: Run-local in-memory advisory aggregation, a reverse-range outcome cache keyed by `(project_id, after, before)` and per-project/branch unique third-party commit identifier sets; no persistence, no configuration change.

**Testing**: pytest collector unit tests with simulated GitLab transport and fake clocks; transport unit tests; HTML safety/formatting tests; offline loopback CLI/HTML subprocess tests; existing offline suite and configured static checks; two opt-in `live_e2e` cases (collect-only/offline harness regressions only during delivery).

**Target Platform**: Existing Python CLI environments; GitLab.com and Self-Managed GitLab 16+.

**Project Type**: Single-package CLI.

**Performance Goals**: At most one additional single-page reverse-range read per distinct qualifying push (deduplicated by project and tip pair for the run); zero reverse-range reads for excluded, failed, unsupported, creation, deletion, equal-tip, invalid-tip or post-terminal-stop paths; zero extra reads for third-party advisory detection; all added requests remain sequential under the shared rolling limit of 3 request starts per second.

**Constraints**: Same-origin read-only GET only with no redirects followed and `PRIVATE-TOKEN` header-only; reuse the existing commit-list endpoint family; strict fail-closed reverse-range outcomes; preserve 001/002/004/005/007/008/009 reporting, redaction, request-limit and terminal/HTML parity contracts; no diffs without `--report`; advisories never alter coverage status or exit codes.

**Scale/Scope**: One report run for one developer and one GitLab instance; one new report result collection, two read-only detection paths and their output/verification artifacts.

## Constitution Check

| Gate | Pre-research | Post-design |
| --- | --- | --- |
| I. Stack and layout | Pass: existing `src/kuper/` package, templates, unit/e2e tests and `specs/` layout; no runtime dependency change. | Pass: changes stay in `gitlab_activity.py`, `gitlab_transport.py`, `cli.py`, `templates/template.html`, tests, README and feature artifacts. |
| II. Local verification | Pass: planning baseline commands recorded in [research](research.md#planning-evidence); regression coverage required before review. | Pass: [quickstart](quickstart.md) defines offline matrices, CLI/HTML parity checks and static gates; new tests must exist before they can verify the feature. |
| III. Secrets and artifacts | Pass: simulated transport and dummy credentials only; no live secrets or artifacts. | Pass: fixed safe gap/advisory text, existing 005 redaction and HTML guards, scratch output directories. |
| IV. Operational safety | Pass: offline validation default; no live GitLab calls during planning or implementation. | Pass: live scenarios are an explicit separately authorized release gate; force-push never applies to unprotected shared or pre-existing refs. |
| V. Trustworthy reporting | Pass: read-only evidence, explicit incomplete coverage, no fabricated requests. | Pass: fail-closed reverse-range error maps to existing range gap; advisories are non-fatal and never classify creative work; retained rows and dates preserved. |

## Project Structure

### Documentation (this feature)

```text
specs/010-report-advisories-and-rewrite-detection/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/advisories-and-rewrite-detection.md
├── checklists/requirements.md
└── tasks.md                      # Future /speckit-tasks output
```

### Source Code (repository root)

```text
src/kuper/
├── gitlab_transport.py            # Single-page bounded list read reusing request/gate/retry/terminal rules
├── gitlab_activity.py             # Advisory aggregation, reverse-range check/cache, third-party detection, HTML advisory section
├── cli.py                         # Shared advisory line formatting, terminal section and report metadata
└── templates/template.html        # Dedicated informational Advisories section and styles
tests/
├── unit/support.py                # FakeGitLab reverse-range route, committer_email fixtures
├── unit/test_advisories_and_rewrites.py  # Collected advisory, trigger, failure, cache and retention regressions
├── unit/test_gitlab_transport.py  # Single-page list read transport/continuation/terminal regressions
├── unit/test_report_html_safety.py       # Advisory HTML escaping/redaction/slot and section omission tests
├── unit/test_kuper_unit.py               # CLI report metadata/terminal advisory output regressions
├── e2e/test_offline_reporting_e2e.py     # Terminal/HTML parity, scope visibility and exit behavior
├── e2e/kuper_live_harness.py             # Narrow force-push helper/authorization for run-owned branches
├── e2e/test_kuper_e2e.py                 # Existing live cases plus two new opt-in live cases (8th/9th)
└── e2e/test_live_harness_offline.py      # Authorization and selection-matrix regressions for updated live count
README.md                          # Advisories, reverse-range detection, limitations and nine live sandbox cases
specs/006-automated-live-e2e/spec.md and contracts/live-e2e.md  # Explicit ceiling/force-push amendment references
```

**Structure Decision**: Extend the existing collector in `src/kuper/gitlab_activity.py` around `get_gitlab_commits`, `record_valid_entries`, the forward-range path and `generate_report`; add one narrow transport page-read helper; keep advisory line formatting shared by terminal and HTML; add a focused unit test module instead of further enlarging existing 1,500–2,500-line test files, while keeping transport/HTML/e2e regressions in their existing domain files. Amend the 006 live contract through this feature's contract and update active documentation and the offline selection matrix. No new package, service, config key, flag or endpoint family.

## Implementation Sequence

1. **Offline regressions first**: Add collector tests for advisory aggregation/sorting/omission/counts; fast-forward no advisory; non-fast-forward rewrite advisory with complete exit 0; cached reverse reuse; reverse failure gap/incomplete/exit 1; skip cases (failed/unsupported probe, failed forward range, terminal stop, excluded project, creation/deletion/equal-tip/invalid tips); third-party rewrite in range and verified creation walk (excluded, counted once per project/branch, failed walk emits no advisory); missing/null/malformed/non-`@` committer no gap/no advisory; author-matched commit unaffected; retention of earlier rows/date; terminal-HTML parity; 008 scope visibility and 005 redaction. Add transport/HTML/CLI tests and adjust existing simulated request-trace expectations for the new legitimate reverse-range read.
2. **Extend test doubles**: Add a single-page reverse-range route to `FakeGitLab` keyed by `(project_id, after, before)` with separate reverse-call recording, default fast-forward response and configurable rewrite/failure/continuation cases; add optional `committer_email` to `make_commit` and advisory support to CLI result fixtures; add offline selection-matrix/harness regressions for the amended nine-case live group and force-push authorization limits.
3. **Transport**: Implement the bounded single-page list read in `GitLabTransport` reusing origin validation, request/retry/rate/terminal gate, decode and list-shape checks; reject malformed or remaining continuation for an empty page without following it; a non-empty first page confirms without additional reads.
4. **Collector**: Add the advisory accumulator and sorted result collection; insert reverse-range checking after a successful forward range and its entry processing, gated on all trigger conditions and cached per `(project_id, after, before)`; map failures to the existing `push evidence / unverified push range` gap; add third-party committer detection inside the shared verified-entry path used by ranges and creation walks without changing author qualification or reading extra evidence; add retention assertions and keep coverage/rows/dates/exit untouched.
5. **Output and template**: Add shared canonical advisory line formatting in `cli.py`; print a dedicated terminal `Advisories` section only when non-empty; pass lines as report metadata; render a distinct informational HTML section with escaped/redacted lines and add CSS/template slot; understand raw slot must be renderer-built and omitted when empty.
6. **Live contract amendment and docs**: Add the 8th and 9th sandbox live cases (force-push history rewrite and rewritten third-party commit), with a narrowly scoped owned-branch force-push helper requiring expected prior/result SHAs and run-owned non-protected target; amend the 006 contract/spec ceiling and force-push restriction through the 010 contract, update README, selection-matrix expectations and quickstart release gate. Do not execute live tests.
7. **Validation**: Run focused collector/transport/HTML/CLI/e2e suites and then the full default offline suite; run configured static checks per [quickstart](quickstart.md), record commands/results separately from the pre-change baseline, and leave live execution as a separately authorized unverified gate.
