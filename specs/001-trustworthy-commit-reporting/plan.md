# Implementation Plan: Trustworthy GitLab Commit Reporting

**Branch**: `develop` (actual Git branch) | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Input**: [Feature specification](spec.md)

**Status**: Implemented and frozen on branch `develop`; baseline `f985080` plus the feature changes. Current offline baseline: plain `python -m pytest -q` passes 259 offline tests with 6 live E2E tests deselected; Black, isort, pylint and mypy pass.

## Summary

Use Activity to discover repository/branch pairs and bound follow-up queries. Deduplicate report rows by full commit identifier and enforce a combined rate ceiling. Report authored commits that can be tied to observed in-period pushes. Use event timestamps, not authored dates or current branch membership. The user accepted that the same commit may appear in reports for different periods.

## Technical Context

**Language/Version**: Python 3.9+ (existing package requirement)  
**Primary Dependencies**: Requests and PyYAML; GitLab read APIs  
**Storage**: Existing local YAML configuration and optional HTML output; no new persistent data approved  
**Testing**: pytest with fixtures, simulated transport, and an injectable monotonic clock  
**Target Platform**: Existing Python CLI environments and the configured GitLab instance  
**Project Type**: Single-package CLI  
**Performance Goals**: At most 3 combined request starts in any rolling one-second window  
**Constraints**: 32 UTC calendar days maximum lookback for the start date; one active run per instance; read-only; no broad-scan fallback; disclose unverifiable coverage  
**Scale/Scope**: One authenticated developer, one instance, discovered repository/branch pairs, terminal and local HTML outputs

## Constitution Check

Constitution v1.0.0 (ratified 2026-12-23) is satisfied: deterministic offline tests and the configured Black, isort, pylint and mypy gates pass on the current tree; default pytest makes no GitLab network calls; live/destructive validation is opt-in only. The feature keeps processing local and all instance traffic read-only and rate-limited.

## Project Structure

### Documentation (this feature)

- [spec.md](spec.md): existing product requirements
- [research.md](research.md): Phase 0 findings, alternatives, and validation boundaries
- [data-model.md](data-model.md): evidence, rows, and coverage states
- [contracts/cli.md](contracts/cli.md): CLI and reporting contract
- [quickstart.md](quickstart.md): offline acceptance and live-validation gate

### Source Code (repository root)

- `src/kuper/cli.py`: existing entrypoint, validation, and report status
- `src/kuper/gitlab_activity.py`: existing profile, collection, pagination, and report logic; route reads through a single governed transport
- `src/kuper/templates/`: existing local HTML templates
- `tests/unit/` and `tests/e2e/`: add offline acceptance cases before any approved live validation

**Structure Decision**: Extend existing CLI and collection seams. Do not change application code during planning.

## Design Sequence

1. Route all existing GitLab reads through a small sequential transport with a monotonic rolling window, exact-origin checks, explicit pagination and no automatic retries or redirects. Count permitted redirect hops if supported; otherwise fail closed. Honor valid server retry delays and stop on persistent throttling. Verify with a fake clock and transport.
2. Replace broad project discovery with user push events. Validate and filter the UTC window; apply exclusions before branch reads. Group distinct immutable before/after ranges by discovered pair. Resolve bounded commit sets, using branch history or targeted MR evidence only where it supports attribution; do not infer push membership from current branch state. Preserve unresolved evidence as typed coverage gaps. Deduplicate after authorship and exclusions, and keep reporting date and representative branch selection separate.
3. Render a single verified row set with shared status for the terminal and HTML. Fetch optional diffs after determining commit coverage. Validate the reference sets, rate cap, and error paths offline per the quickstart. Defer live compatibility and impact claims until separately authorized validation.

## Complexity Tracking

No constitutional exceptions or new infrastructure.
