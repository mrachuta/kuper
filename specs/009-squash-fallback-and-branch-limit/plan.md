# Implementation Plan: Squash/Merge Fallback and Expanded Branch-Creation Limit

**Branch**: `develop` (actual Git branch, unchanged) | **Date**: 2026-12-25 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/009-squash-fallback-and-branch-limit/spec.md`; Spec Kit logical feature `009-squash-fallback-and-branch-limit`.

## Summary

Raise the bounded branch-creation verification ceiling from 20 to 30 object positions while preserving every existing 007 creation invariant. Add a second-stage classification fallback: only after an author-matched, non-merge commit's commit-scoped merge-request list succeeds as an empty list, parse GitLab's default `See merge request <path_with_namespace>!<iid>` reference from the full commit message, verify each distinct referenced merge request with one cached same-origin read, and apply the existing strict `merge_commit_sha`/`squash_commit_sha` validation. A matching identifier excludes the commit as generated; a valid non-match leaves it normal; any lookup failure fails closed with the existing commit-classification gap and incomplete report. See [research](research.md), the [data model](data-model.md), and the [interface contract](contracts/squash-fallback.md).

## Technical Context

**Language/Version**: Python 3.9+; existing tooling targets as configured in `pyproject.toml`.

**Primary Dependencies**: Requests and PyYAML; no new dependencies.

**Storage**: Run-local caches only (`(pid, sha)` for commit-scoped lists and `(project path, iid)` for merge-request details); no persistence or new configuration.

**Testing**: pytest collector tests with a simulated GitLab, fake clock and recorded requests; existing loopback CLI/HTML subprocess tests; default offline suite and configured static checks; opt-in `live_e2e` case in the existing sandbox group.

**Target Platform**: Existing Python CLI environments; GitLab.com and self-managed GitLab 16+.

**Project Type**: Single-package CLI.

**Performance Goals**: At most 30 commit-object positions per branch creation; at most one merge-request detail read per distinct referenced project path and merge-request number per run; zero detail reads for non-triggering commits. Preserve the shared rolling limit of three request starts per second, including retries and classification reads.

**Constraints**: Same-origin read-only GET transport with no cross-origin redirects; strict fail-closed field validation; preserved 001/002/004/005/007/008 reporting, redaction, exit-code and terminal/HTML parity contracts; no diff fetches without `--report`; credential-safe diagnostics.

**Scale/Scope**: One existing report run for one developer and GitLab instance; only branch-creation verification capacity and empty-list commit classification change.

## Constitution Check

| Gate | Pre-research | Post-design |
| --- | --- | --- |
| I. Stack and layout | Pass: existing package, tests and `specs/` layout; no dependency change. | Pass: changes stay in `gitlab_activity.py`, unit/e2e tests and project documentation. |
| II. Local verification | Pass: planning baseline runs recorded; regressions and offline gates required. | Pass: [quickstart](quickstart.md) defines offline matrices, CLI/HTML parity and static checks; no measured feature results claimed. |
| III. Secrets and artifacts | Pass: dummy credentials in simulated tests; no live secrets. | Pass: fixed safe diagnostics, existing redaction and HTML guards, scratch outputs. |
| IV. Operational safety | Pass: offline validation default; no live GitLab calls in planning. | Pass: live scenario is an explicit, separately authorized gate; no sandbox writes during implementation or planning. |
| V. Trustworthy reporting | Pass: read-only evidence and explicit incomplete coverage. | Pass: fail-closed fallback gaps with preserved independent rows, existing throttle policy, read-only endpoint only. |

## Project Structure

### Documentation (this feature)

```text
specs/009-squash-fallback-and-branch-limit/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/squash-fallback.md
├── checklists/requirements.md
└── tasks.md                      # Future /speckit-tasks output
```

### Source Code (repository root)

```text
src/kuper/
├── gitlab_activity.py            # Creation cap, fallback reference parsing, lookup cache, classification
└── gitlab_transport.py           # Reuse existing get_json/same-origin/rate/retry policy
tests/
├── unit/support.py               # FakeGitLab path-based MR detail route and fixtures
├── unit/test_push_evidence.py    # Creation count boundary and fallback regressions
├── unit/test_commit_attribution.py  # Classification validation/fallback unit coverage as appropriate
├── e2e/test_offline_reporting_e2e.py  # Terminal/HTML outcomes, redaction, throttling, parity
└── e2e/test_kuper_e2e.py + tests/e2e/kuper_live_harness.py  # 7th opt-in live case
README.md                         # Push-evidence count, fallback rule and documented limitations
```

**Structure Decision**: Extend the existing collector in `src/kuper/gitlab_activity.py` next to the current branch-creation walk and `classify_commit`, reusing the transport, occurrence, deduplication, redaction and output code. Extend `FakeGitLab` support and add regressions; adapt the existing squash live case and add one new live case rather than creating a new harness.

## Implementation Sequence

1. Add offline regressions first: creation counts 20, 21, 30 accepted; 31 and malformed counts rejected without reads; fallback trigger isolation; reference parsing (multiline, malformed, multiple, leading zeros); URL encoding; valid match/non-match; HTTP, decode, shape and field failures; caching of valid and failed lookups; terminal throttle; CLI/HTML parity and redaction.
2. Extend `FakeGitLab` with a path-based `GET /projects/<url-encoded-path>/merge_requests/<iid>` route, request recording, and configurable valid/failure responses, plus commit message fixtures for the new trigger. Keep existing routes and fixtures intact.
3. Raise the branch-creation count ceiling from 20 to 30 and update the diagnostic wording; preserve all walk and staging behavior unchanged.
4. Implement message-reference parsing and merge/squash fallback in the classification path: parse from the full commit message, gate on empty successful commit-scoped list and fewer than two parents, fetch each distinct referenced merge request once through `get_json` with URL-encoded path, validate both required fields strictly, cache outcomes per run, and return the existing classification success/unavailable/malformed shapes. Route failures through the existing commit-classification gap path.
5. Update `README.md` push-evidence, classification, count range and documented limitation text. Add the sanctioned live scenario without making live calls during implementation. Run the [offline and static gates](quickstart.md) before review.
