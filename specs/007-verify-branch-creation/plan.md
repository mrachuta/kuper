# Implementation Plan: Verify Branch-Creation Pushes

**Branch**: `develop` (actual Git branch, unchanged) | **Date**: 2026-12-25 | **Spec**: [spec.md](spec.md)

**Input**: `specs/007-verify-branch-creation/spec.md`; Spec Kit logical feature `007-verify-branch-creation`.

## Summary

An eligible GitLab Activity creation with count zero adds no commits. For counts 1-20, verify the recorded tip and each required single-parent step using read-only commit-by-ID requests. Feed only a fully verified span into KUPer's existing contribution pipeline. For unverifiable membership, record the scoped gap without adding any occurrences from that push. See [research](research.md) and the [interface contract](contracts/branch-creation.md).

## Technical Context

**Language/Version**: Python 3.9+; existing tooling targets as configured in `pyproject.toml`.

**Primary Dependencies**: Requests and PyYAML; no new dependencies.

**Storage**: Run-local evidence only; existing local HTML behavior and configuration are unchanged.

**Testing**: pytest collector tests with a simulated GitLab, fake clock and recorded requests; CLI subprocess tests against a loopback fixture; default offline suite and configured static checks.

**Target Platform**: Existing Python CLI environments and supported GitLab instances.

**Project Type**: Single-package CLI.

**Performance Goals**: Check at most 20 object positions per creation; no new evidence reads for a verified zero or invalid count. Preserve the shared rolling limit of three request starts per second, including retries, classification and optional details.

**Constraints**: Same-origin read-only transport, no redirects or fallback membership evidence. No classification or occurrence creation from a failed walk. Safe scoped diagnostics only.

**Scale/Scope**: One existing report run for one developer and GitLab instance; only eligible branch creations change.

## Constitution Check

| Gate | Pre-research | Post-design |
| --- | --- | --- |
| I. Stack and layout | Pass: use the existing package and test layout. | Pass: no dependency or runtime change; docs under `specs/`. |
| II. Local verification | Pass for planning: regressions and offline gates required. | Pass for design: [quickstart](quickstart.md) defines scenarios and gates. Feature tests and static gates remain required before implementation review. |
| III. Secrets and artifacts | Pass: no live credentials needed. | Pass: fixed diagnostic text, existing credential and HTML guards, and scratch artifact paths. |
| IV. Operational safety | Pass: require offline validation by default. | Pass: public documentation and deterministic tests only during planning; live gate requires separate authorization. |
| V. Trustworthy reporting | Pass: read-only evidence and explicit gaps. | Pass: atomic membership, preserved independent rows and classification gaps, existing throttling and report semantics. |

## Project Structure

### Documentation (this feature)

```text
specs/007-verify-branch-creation/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/branch-creation.md
└── tasks.md                      # Future /speckit-tasks output
```

### Source Code (repository root)

```text
src/kuper/
├── gitlab_activity.py            # Activity, verification, occurrences
└── gitlab_transport.py           # Reuse existing transport without broadening policy
tests/
├── unit/support.py               # Fake GitLab and fixture support
├── unit/test_push_evidence.py     # Collector-level evidence regressions
└── e2e/test_offline_reporting_e2e.py  # Terminal and HTML outcomes
```

**Structure Decision**: Keep membership verification alongside existing push handling in `gitlab_activity.py`. Reuse the transport, classification, deduplication and output code. Do not change the live harness for this feature.

## Implementation Sequence

1. Add offline regressions for creation eligibility, count boundaries, full-object validation, exact traversal, and absence of fallback reads. Extend fake GitLab support for the single-object route; keep existing ordinary push fixtures and assertions intact.
2. Preserve raw creation metadata at parsing. Add bounded membership verification using `get_json`. Keep deletion and tip checks ahead of the creation path; leave ordinary range capability and handling unchanged. Stage the results until the whole walk verifies, then submit that span to existing eligibility and occurrence processing.
3. Exercise CLI/HTML parity, scoped gaps, report dates, redaction and throttling. Document the revised push-evidence rule in `README.md`; record verification for this feature without rewriting frozen baseline evidence. Run the [offline and static gates](quickstart.md) before review.
