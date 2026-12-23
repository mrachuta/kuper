# Implementation Plan: Local YAML Configuration

**Branch**: `develop` (actual Git branch); logical feature `003-local-yaml-config` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Input**: `specs/003-local-yaml-config/spec.md`

**Status**: Implemented and frozen on branch `develop`; baseline `f985080` plus the feature changes. Current offline baseline: plain `python -m pytest -q` passes 259 offline tests with 6 live E2E tests deselected; Black, isort, pylint and mypy pass.

## Summary

Keep KUPer's existing YAML configuration and CLI interface. Harden config diagnostics so they never print private YAML, preserve repository exclusion behavior with focused regression tests, and keep the existing Git ignore rule for the default private file. Document the default and custom-path safety boundaries without changing GitLab collection or HTML reporting semantics.

## Technical Context

**Language/Version**: Python 3.9+ (existing minimum)

**Primary Dependencies**: Existing PyYAML and Requests; no new runtime packages

**Storage**: Operator-managed local YAML file; track only a placeholder example

**Testing**: pytest unit and offline CLI end-to-end fixtures; Git ignore check

**Target Platform**: Existing KUPer CLI platforms

**Project Type**: setuptools-packaged CLI

**Performance Goals**: No additional GitLab requests; existing pacing and request limits unchanged; offline setup walkthrough within five minutes

**Constraints**: No live credentials in verification; no output with private YAML snippets; no container build, image publication, or deploy workflow added to the repository

**Scale/Scope**: One selected config, one GitLab instance and account per run; reuse current collection and report design

## Constitution Check

| Gate | Pre-research decision | Post-design recheck |
| --- | --- | --- |
| I. Existing stack and layout | Keep the current package, CLI and dependencies. | Pass: change stays in the existing loader and tests, project docs and root ignore files. |
| II. Local verification | Use deterministic pytest and require regression coverage and configured linters before review. | Post-implementation pass: offline baseline 259 tests and configured lint gates pass. |
| III. Secrets and artifacts | Keep local configs out of Git and build inputs; no credential output. | Pass by design: fixed parse diagnostics, dummy fixtures and temp artifacts; Git distribution check passes. |
| IV. Operational safety | No live service validation or deployment is needed for planning. | Pass: simulate GitLab with offline fixtures and no real token; live work requires separate approval. |
| V. Trustworthy reporting | Preserve coverage guarantees and read-only request boundaries. | Pass: no transport, report or evidence changes; test that known exclusions do not trigger forbidden reads. |

No constitution exception is required. Phase 0 findings are in [research.md](research.md); Phase 1 interfaces and verification are in the [data model](data-model.md), [contract](contracts/config.md), and [quickstart](quickstart.md).

## Project Structure

### Documentation (this feature)

```text
specs/003-local-yaml-config/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── contracts/
    └── config.md
```

### Source Code (repository root)

```text
.gitignore                                         # verify existing rule; no change expected
README.md                                          # explain local and custom-path precautions
config.example.yaml                                # verify placeholder-only and leave shareable
src/kuper/gitlab_activity.py                       # config validation and exclusion normalization
src/kuper/cli.py                                   # existing wiring; no interface change
tests/unit/test_kuper_unit.py                       # config/exclusion regression coverage
tests/e2e/test_trustworthy_reporting_offline.py     # simulated CLI and report acceptance
```

**Structure Decision**: Keep one CLI and one loader; do not introduce a separate config package, persistent settings store or container workflow. Preserve unrelated worktree changes.

## Implementation Sequence

1. **Config handling** (FR-001–FR-006): Add regression coverage for file selection, no fallback, validation before collection, and source-free diagnostics. Update the existing loader for safe read/decode and parse failures. Reuse matching rules, filter empty normalized entries, and demonstrate output agreement and known-excluded read boundaries with simulated GitLab.
2. **Distribution and docs** (FR-007–FR-008): Preserve the verified Git rule and placeholder sample. Document the boundaries and verify the dry setup walkthrough and Git behavior. Run the full offline suite and configured lint checks before review.
