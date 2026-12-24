# Implementation Plan: Credential Redaction Contract

**Branch**: `develop` (actual Git branch); `005-redaction-contract` (logical feature) | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Input**: `specs/005-redaction-contract/spec.md`

## Summary

Harden KUPer's local output so the configured token cannot be disclosed by marker collisions, split writes, rejected configuration diagnostics, or assembled HTML. Reuse a single deterministic marker policy with explicit exhaustion, retain stream matching context across lifecycle operations, validate complete diagnostics and reports before output, and demonstrate coverage with offline unit and subprocess regressions. Preserve features 001-004 and the exact Polish notice.

## Technical Context

**Language/Version**: Python 3.9+ runtime; project tooling targets Python 3.12. Planning baseline ran under Python 3.14.9.

**Primary Dependencies**: Existing Requests, PyYAML, and Python standard library. No added runtime dependency.

**Storage**: Existing local YAML config and atomic UTF-8 HTML report publication. No new persisted data.

**Testing**: pytest unit and offline subprocess tests; branch measurement with declared coverage tooling and child-process collection; configured Black, isort, pylint and mypy gates.

**Target Platform**: Existing KUPer CLI platforms and local HTML viewers; no platform or launcher changes.

**Project Type**: Python CLI with local HTML output.

**Performance Goals**: Do not buffer an entire CLI run; bound retained matching context by credential length per channel and for emission order. No new performance SLA or GitLab requests.

**Constraints**: Exact-match safety for controlled text; no live tests; unchanged read-only GitLab policy, coverage and exit semantics; no file creation on report conflict.

**Scale/Scope**: One credential per normal run, potentially multiple recovered candidates per rejected config, two terminal channels, and one optional HTML artifact per run.

## Constitution Check

*Design gate: evaluated before research and rechecked after design. Implementation verification is a separate gate.*

| Principle | Before research | After design |
| --- | --- | --- |
| I. Existing Stack and Layout | Reuse current package, templates and test layout. | Plan uses Python 3.9-compatible techniques and no new runtime packages. |
| II. Local Verification | Require offline baseline, defect regressions and configured linters. | Baseline: 511 passed, 6 live cases deselected. Coverage tooling was unavailable in the offline cache; branch inventory and all configured checks are mandatory before implementation review, not waived. |
| III. Secrets and Artifacts | Protect diagnostics and artifacts with synthetic fixture data only. | Verify whole outputs; refuse unsafe reports before staging; keep test artifacts outside the checkout. |
| IV. Operational Safety | Plan offline only. | No live calls, credentials, or live test changes. Existing launcher smoke uses loopback only. |
| V. Trustworthy Reporting | Preserve existing evidence and request policy. | Only output safety is changed; coverage meaning, request limits, authentication and row identity stay intact. |

No design exception is needed. See the [constitution](../../.specify/memory/constitution.md), [research record](research.md) and [review gate](quickstart.md#implementation-review-gate).

## Project Structure

### Documentation (this feature)

```text
specs/005-redaction-contract/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/redaction.md
└── tasks.md                 # Later /speckit-tasks output
```

### Source Code (repository root)

```text
src/kuper/
├── cli.py                   # Guarded streams, lifecycle and exit diagnostics
├── gitlab_activity.py       # Config candidates, safe messages and report writer
├── gitlab_transport.py      # Existing marker seam and transport diagnostics
└── templates/
    ├── template.html        # Main report and fixed notice
    └── commit_template.html # Per-entry fields

tests/
├── unit/                    # Focused policy, stream, parser and renderer regressions
└── e2e/
    └── test_trustworthy_reporting_offline.py # CLI boundary regressions
```

**Structure Decision**: Keep the existing package and workflow. Treat the current templates as the rendering contract and preserve the mandatory notice. Reuse offline test infrastructure; leave `live_e2e` untouched.

## Design and Handoff

1. **Establish branch inventory and marker policy** (FR-001, FR-002, FR-011). Capture pre-change scoped arcs including subprocess coverage in scratch. Establish checked selection/suppression and cover skipped markers, contextual collisions, private-use order and exhaustion with deterministic unit fixtures. Keep existing service request behavior.
2. **Harden output and config boundaries** (FR-003-FR-007). Coordinate CLI destination and emission-order matching; protect text-valued exits within the guard. Use controlled config diagnostics that verify every recovered candidate against the final message. Verify stdout/stderr routing, lifecycle, no-position fallback and no requests on config rejection with offline regressions.
3. **Verify HTML and close the review gates** (FR-008-FR-011). Retain per-field redaction and safe escaping; check assembled source and rendered values before staging. Confirm collision refusal and unchanged destinations alongside all successful report outcomes. Rerun offline regression and coverage checks; map each scoped gap to a passing test or documented removal with verified replacement. Record lint/type results and do not mark unavailable checks passed.

Phase 1 deliverables: [data model](data-model.md), [boundary contract](contracts/redaction.md), and [offline validation guide](quickstart.md). This plan does not implement source or test changes.
