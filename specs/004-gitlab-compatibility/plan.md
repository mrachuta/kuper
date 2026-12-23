# Implementation Plan: GitLab Compatibility and Degraded Evidence

**Branch**: `develop` (Git checkout) | **Feature**: `004-gitlab-compatibility` (logical identifier) | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Input**: The accepted 004 specification and frozen 001-003 reporting contracts.

**Status**: Implemented and frozen on branch `develop`; baseline `8eb87ea` plus the 004 feature changes. Current offline baseline: plain `python -m pytest -q` passes 511 offline tests with 6 live E2E tests deselected; Black, isort, pylint and mypy pass.

## Summary

Harden the existing GitLab transport and collector so a report distinguishes verified empty evidence from unsupported or failed lookups. Keep the existing GET routes, trust boundaries, report semantics and 3-per-second gate. Use typed transport failures and explicit event/probe/classification decisions. Keep changes local to the existing modules, with offline regression coverage at the HTTP boundary and in the CLI output.

## Technical Context

**Language/Version**: Python 3.9+ (existing project floor; Black and mypy configured for 3.12).  
**Primary Dependencies**: Requests and PyYAML as declared in [pyproject.toml](../../pyproject.toml), plus the standard library. No new runtime or test dependency.  
**Storage**: Run-local evidence and throttle state; existing local config and optional HTML only.  
**Testing**: Existing pytest unit/CLI suites with fake HTTP, controlled clocks, dummy tokens and scratch output.  
**Target Platform**: Existing Python CLI environments; no live platform prerequisites for acceptance.  
**Project Type**: setuptools CLI.  
**Performance Goals**: At most 3 combined starts per rolling second and one explicit retry per HTTP request/page; never retry early or honor more than a 60-second `Retry-After` delay in the CLI.  
**Constraints**: Same-origin GET only, no redirects/writes, no fallback scans or comparisons, no credential exposure, no new flags or output modes.  
**Scale/Scope**: One reporting run, one authenticated account/instance and the existing period and discovery boundaries.

## Constitution Check

[Constitution v1.0.0](../../.specify/memory/constitution.md). Pre-research and post-design gates pass; implementation verification is recorded in [verification.md](verification.md), with review status finalized in the freeze note.

| Principle | Design gate and post-design assessment |
| --- | --- |
| I. Existing stack and layout | Existing modules, Python floor, test directories and templates remain; no runtime Git subprocess, migration or dependency. |
| II. Local verification | [Quickstart](quickstart.md) captures the actual baseline command and required regressions plus configured lint/type gates. |
| III. Secrets and artifacts | Keep header-only credentials and existing output protections; decode and shape errors provide safe context, never payload excerpts. Reports, lint output and credentials stay outside tracked paths. |
| IV. Operational safety | Simulated tests by default; no live instance probed in planning. Separately authorized, narrow, read-only smoke check only if claiming support on a particular instance. |
| V. Trustworthy reporting | [Contract](contracts/gitlab-compatibility.md) preserves bounded GET-only collection, incomplete required evidence, verified independent rows and optional-detail isolation. |

## Project Structure

### Documentation (this feature)

```text
specs/004-gitlab-compatibility/
|-- spec.md
|-- plan.md
|-- research.md
|-- data-model.md
|-- quickstart.md
`-- contracts/gitlab-compatibility.md
```

### Source Code (repository root)

```text
src/kuper/
|-- gitlab_transport.py
|-- gitlab_activity.py
`-- cli.py                             # existing external result consumer
tests/
|-- unit/test_gitlab_transport.py
|-- unit/test_push_discovery.py
|-- unit/test_push_evidence.py
|-- unit/test_commit_attribution.py
`-- e2e/test_trustworthy_reporting_offline.py
```

**Structure Decision**: Keep transport responsible for origin, continuation, response decoding, attempts and stopping. Keep discovery, evidence interpretation and gap policy in the collector. Keep CLI flags, renderer and coverage schema unchanged unless a regression exposes a necessary localized integration correction. Reuse existing test fixtures and HTTP seams.

## Design and Implementation Sequence

1. **Transport foundation (FR-001, FR-004, FR-008, FR-009)**: Add focused regressions around `get_json`, `get_paginated`, retry and gate behavior. Use typed internal failure kinds under the existing catchable transport error, safe messages, and no decoder exception disclosure. Guard all public read entry points with the same latch before URL or gate work. Validate paginated origin and route, keep a fixed original filter scope, follow explicit positions, detect canonical cycles and retain all-or-nothing list results. Preserve timeout, clock and fake-HTTP injection seams. Keep the retry policy local to 429 attempts and preserve first terminal failure.
2. **Evidence and gaps (FR-002 through FR-007, FR-009)**: Normalize event/project references before lookup, then validate event evidence using the planned [data model](data-model.md). Keep absent count distinguishable from null. Use explicit probe states and existing per-project/commit and range caches. Marshal typed transport failures to existing stage/reason routes with safe descriptions and stable scopes; preserve normal multi-parent, author, attribution and exclusion decisions. Record the triggering stage's error before breaking on the latch. Finish the required coverage result before optional detail reads and do not let optional errors mutate it.
3. **Offline CLI and contract regression (FR-007, FR-010)**: Exercise the real collector with simulated HTTP and inspect actual terminal and HTML outcomes. Apply the full R/E/T matrix, retain baseline assertions, and record suite and lint results before review. Implementation is complete and frozen; no live instance is part of acceptance.

Phase 0 decisions are in [research.md](research.md). Phase 1 output is [data-model.md](data-model.md), the [GitLab/CLI contract](contracts/gitlab-compatibility.md) and [quickstart.md](quickstart.md). The design requires no constitutional exceptions or changes to the specification.
