# Implementation Plan: Automated Live E2E Verification

**Branch**: `develop` (actual checkout; feature branch unassigned) | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature `006-automated-live-e2e`; baseline commit `791bf14`.

## Summary

Add a separately selected read-only real-CLI smoke case and replace the old sandbox flows with six targeted cases. Both groups are excluded by default and guarded before any credentials or I/O. Only user-initiated runs after convergence may access GitLab. Do not edit `src/kuper/`.

## Technical Context

**Language/Version**: Python 3.9+; keep the existing tooling targets.  
**Primary Dependencies**: Existing pytest, Requests and PyYAML; Git/OpenSSH for the sandbox only; no new dependencies.  
**Storage**: Private scratch config, report and sanitized evidence per subprocess; no persisted credentials or raw transcripts.  
**Testing**: Default offline pytest suite, harness-boundary regressions, collect-only marker checks, configured linters/type checker.  
**Target Platform**: Current CLI environments; provisioned Git/SSH operator workstation for actual sandbox execution.  
**Project Type**: CLI test harness only.  
**Performance Goals**: Serial live cases, bounded evidence polling and subprocess deadlines; preserve KUPer's 3-starts-per-rolling-second ceiling and pace harness requests separately without overlapping collector requests.  
**Constraints**: Fail closed on non-GET/off-origin collector traffic, invalid sandbox identity, unsafe or unowned refs, and credential disclosures.  
**Scale/Scope**: One smoke check; six sandbox cases in one project; no offline product-matrix duplication.

## Constitution Check

- **I. Stack/layout**: Existing runtime and test layout; no production or dependency changes.
- **II. Local verification**: Offline baseline passes. Require the exact [offline gates](quickstart.md#offline-verification) after implementation; report failures and unavailable checks.
- **III. Secrets/artifacts**: Gated credential loading, redaction-safe process boundary, private scratch and explicit cleanup. No raw tokens in reports, pytest diagnostics or Git.
- **IV. Operational safety**: Live stages prohibited through convergence; the operator separately opts in to read-only checks or guarded sandbox writes. Sandbox setup and cleanup do not change default/protected/pre-existing refs or settings.
- **V. Trustworthy reporting**: Real collector GETs only, unchanged pacing and existing results including incomplete coverage. Compare independently established evidence with the actual CLI output.

**Post-design recheck**: The [contract](contracts/live-e2e.md) and [ownership model](data-model.md) satisfy the design gates without exceptions. The configured offline implementation gates and the separate operator live gate are not claimed as passed by this plan.

## Project Structure

### Documentation (this feature)

```text
specs/006-automated-live-e2e/
├── plan.md
├── research.md
├── data-model.md
├── contracts/live-e2e.md
└── quickstart.md
```

### Source Code (repository root)

```text
pyproject.toml                          # marker registration and default filter
tests/e2e/test_kuper_e2e.py              # offline subprocess; one smoke and six sandbox cases
tests/e2e/kuper_live_harness.py          # planned: subprocess guard and sandbox ownership
tests/e2e/test_live_harness_offline.py  # planned: isolated safety and fault tests
```

**Structure Decision**: Keep live cases together and share only their safety-critical primitives with offline harness tests. No production shim, shared-service test runner, or default network fixture.

## Implementation Sequence

1. **Isolation and smoke (S1, S2)**: Declare the two markers and default expression from the contract. Make both live fixture paths explicitly depend on the opt-in gate. Load only named credential keys after gating; keep raw secrets and I/O in a private worker boundary. Test fixtures return safe summaries, not tokens, Requests objects, or raw subprocess results. Run the installed CLI entry point under an in-child Requests send guard; preflight the guard, fail on a denial even if KUPer catches it, and verify exact rendered notice/output from a fresh run directory. Keep the existing loopback subprocess case offline; use a controlled loopback fixture if needed to avoid relying on an arbitrary local port.
2. **Sandbox (S3)**: Split nonmutating preflight from a per-case context-managed fixture: enter `finally` before creating refs/MRs. Use verified origins, identities and expected state for every write, bounded GET confirmation, one submission per intent, and read-back cleanup. Record ownership before write, reconcile uncertain outcomes, then close MRs and delete temporary refs in that order. Keep known results independent from KUPer output: exact Activity/range/time/dedup, multi-parent exclusion, observed squash lookup, deleted-ref evidence or scoped incomplete outcome, explicit alias and verified-zero exclusion, and credential-safe subprocess output. Create setup refs using the separate actor to avoid polluting the collection user's Activity. For S3.2/S3.3, arrange primary-account eligibility of the generated commit and verify it independently rather than accepting a missing row. Use distinct run markers and UTC dates derived from observed events, not from author dates or independent wall-clock reads at midnight.
3. **Offline handoff**: Simulate target denial before writes, method denial, credential leaks and timeouts (including pytest local displays), lost acknowledgment, partial setup, failed cleanup with continued cleanup, and post-cleanup state. Validate selectors without executing live cases; run default pytest and scoped lint/type checks. Use [quickstart](quickstart.md) for the operator-only live commands and capability gates. Research and tradeoffs are in [research.md](research.md).
