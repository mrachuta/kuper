# KUPer Constitution

## Core Principles

### I. Existing Stack and Layout

KUPer MUST retain Python 3.9+ compatibility unless the declared runtime requirement is
explicitly amended. The setuptools `src/kuper/` package provides the `kuper` CLI, uses
Requests and PyYAML, and includes HTML templates in `src/kuper/templates/`. Tests belong
in `tests/unit/` or `tests/e2e/`; feature artifacts belong in `specs/`.

### II. Local Verification

Every change MUST pass the applicable deterministic local tests and configured linters
before review. Bug fixes MUST include a regression test that exercises the defect.
Failures or unavailable checks MUST be reported; they do not satisfy the gate.

### III. Secrets and Artifacts

Credentials, tokens, and live environment secrets MUST NOT be committed or exposed in
logs, diagnostics, or generated reports. Scratch files, local configurations, generated
reports, and other transient artifacts MUST NOT be committed.

### IV. Operational Safety

Validation MUST default to offline tests with simulated services and dummy credentials.
Live applies, deployments, and destructive actions MUST receive explicit user approval
before execution. Live validation MUST be separately authorized and narrowly scoped.

### V. Trustworthy Reporting

GitLab collection MUST use read-only API requests and report unverifiable required
evidence as incomplete rather than as a verified empty result. Tokens MUST be sent only
in the `PRIVATE-TOKEN` header and MUST NOT appear in output.

## Project Constraints

- Runtime dependencies are declared in `pyproject.toml`; `requirements.txt` records
  pinned installation dependencies. Python tooling targets 3.12 for mypy and Black,
  while the package declares Python 3.9 as its minimum.
- GitLab access is read-only; generated HTML is local output. Preserve the existing
  request-rate limit and evidence-based reporting contract documented in `README.md`.

## Development Workflow

- Run the deterministic offline unit and offline E2E tests before review; do not run
  credentialed E2E tests without explicit authorization.
- Run the applicable configured Black, isort, pylint, and mypy checks before review,
  using the settings in `pyproject.toml`. Record commands and results for reviewers.
- Review changes for regression coverage, secret hygiene, operational approval, and
  compliance with this constitution. Obtain explicit user approval for exceptions.

## Governance

This constitution governs project changes. Amendments MUST document the proposed change,
its rationale, and any migration needed, and MUST be approved by the project owner.
Version amendments use semantic versioning: MAJOR for incompatible principle removals or
redefinitions, MINOR for additions or material expansion, and PATCH for clarifications.
Preserve the ratification date and update the amendment date when content changes.
Reviewers MUST check each change against these principles and record approved exceptions.

**Version**: 1.0.0 | **Ratified**: 2026-12-23 | **Last Amended**: 2026-12-23
