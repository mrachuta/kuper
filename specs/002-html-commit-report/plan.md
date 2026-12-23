# Implementation Plan: HTML Commit Report

**Git branch**: `develop` | **Feature**: `002-html-commit-report` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Status**: Implemented and frozen on branch `develop`; baseline `f985080` plus the feature changes. Current offline baseline: plain `python -m pytest -q` passes 259 offline tests with 6 live E2E tests deselected; Black, isort, pylint and mypy pass.

## Summary

Update the existing `--report` workflow, not the collector or CLI interface. Extend the packaged HTML with the exact Polish notice, a separate UTC generation date, and an explicit verified-zero artifact. Keep all collected entries and the current coverage guarantees. Retain the existing per-entry and bulk controls while keeping diff content behind collapsed details and hiding controls for empty reports.

## Technical Context

- **Language/Version**: Python 3.9+ runtime; Python 3.12 tooling target. Existing local HTML, CSS, and vanilla JavaScript.
- **Primary Dependencies**: Continue using existing setuptools packaging, Requests, and PyYAML. No new runtime dependencies or browser test framework.
- **Storage**: Local UTF-8 HTML in the current working directory. Reuse the current filename convention and atomic write.
- **Testing**: Pytest unit and offline E2E tests, plus a real-browser offline walkthrough and configured lint/type checks. Planning baseline: 139 tests passed with two report-title fixture failures (resolved during implementation). Current baseline: 259 offline tests pass with 6 live E2E tests deselected; see [research.md](research.md) and [verification.md](verification.md).
- **Target Platform**: Existing CLI hosts and browsers capable of opening local HTML files.
- **Project Type**: Packaged CLI with a local report artifact.
- **Performance Goals**: Render in one pass over collected entries, with work proportional to report content; no extra collection requests or new latency targets.
- **Constraints**: Preserve terminal-only behavior, coverage semantics, read-only request handling and the existing ceiling of three request starts per rolling second. No secrets in reports or diagnostics. No live validation or service writes authorized by this plan.
- **Scale/Scope**: One report for one existing KUPer run; no new GitLab queries, data stores, integrations, or reporting-system workflows.

## Constitution Check

| Gate | Pre-research and post-design result |
| --- | --- |
| Existing stack and layout | Pass. Reuse the Python package and packaged templates; no runtime floor change. |
| Local verification | Post-implementation pass: 259 offline tests, Black, isort, pylint, mypy and the offline browser walkthrough pass; the two known fixture failures were resolved without weakening checks. |
| Secrets and artifacts | Pass by design. Keep data escaped, do not export credentials, and keep validation artifacts in scratch. |
| Operational safety | Pass by design. Reuse simulated HTTP and local browser verification; no live changes or checks. |
| Trustworthy reporting | Pass by design. Preserve the existing collector, request budget, incomplete exit, and verified identity; add an HTML artifact for verified zero without changing coverage. |

## Project Structure

### Documentation (this feature)

```text
specs/002-html-commit-report/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/cli.md
└── checklists/requirements.md
```

### Source Code (repository root)

```text
src/kuper/
├── cli.py                         # Existing report gate and metadata
├── gitlab_activity.py             # KuperOutput only; preserve collector logic
└── templates/
    ├── template.html              # Notice, metadata, coverage and bulk controls
    └── commit_template.html       # Visible summary and collapsed details
tests/
├── unit/test_kuper_unit.py
└── e2e/test_trustworthy_reporting_offline.py
README.md                          # Existing --report documentation
```

**Structure Decision**: Edit the packaged renderer and templates selected by the installed CLI. Leave legacy root-level template copies and the collector alone. The interface and lifecycle are in the [CLI contract](contracts/cli.md) and [data model](data-model.md).

## Implementation Sequence

1. **Report content and outcomes (FR-001–005, FR-007–009)**: Make the two existing report-title fixtures deterministic and add failing coverage/date/header assertions. Extend the existing render branch to cover verified zero while keeping incomplete and fatal outcomes distinct. Keep one row per collected entry; preserve per-entry optional status, literal text, source links, and write-error behavior. Add the exact notice, generation date, and verified-zero text. Exit gate: focused offline tests confirm artifact contents, coverage and errors, including the UTC midnight case and at least one test through real collector logic with simulated transport.
2. **Offline interaction and release checks (FR-006, SC-001–004)**: Keep the native disclosure controls and bulk actions, move available diff text inside the disclosure only, and omit bulk controls for empty reports. Update the existing README entry. Exit gate: run the full selected offline tests and configured lint/type checks from [quickstart.md](quickstart.md), then exercise keyboard and pointer in a real browser offline. Record actual outcomes and do not claim live validation.

## Complexity Tracking

No constitutional exceptions or new infrastructure are planned.
