# Research: Verify Branch-Creation Pushes

**Date**: 2026-12-25 | **Baseline**: `develop` at `2e996a8`

## Preserve the distinction between explicit null and missing evidence

**Decision**: Capture creation-base evidence before the existing Activity parser strips strings and collapses missing or malformed values to `None`. Require a branch event with `push_data.action=created`, an explicitly null or full all-zero `commit_from`, and the existing valid pushed-tip check. Keep old normalization and behavior for ordinary pushes, equal tips, and deletions. Validate `commit_count` on its raw decoded value; do not coerce it.

**Rationale**: GitLab shows the event fields `commit_count`, `action`, `ref_type`, `commit_from`, and `commit_to`. Bulk events can have zero count and null commit/ref fields, so a zero count alone does not establish a verified empty push.[1] The [current collector](../../src/kuper/gitlab_activity.py) already preserves count presence and applies discovery, scope, exclusion and deletion checks. It currently treats creation with no verified base as a gap. The creation-specific check must distinguish the explicit marker without changing the existing behavior for other events.

**Alternatives considered**: Accept any normalized missing base, infer creation from `action_name` alone, use the legacy fallback `before` value as proof, or coerce counts. All can mistake incomplete or incompatible metadata for valid creation evidence.

## Obtain a single commit object by immutable identifier

**Decision**: Use the existing transport's `get_json` for `GET /projects/:id/repository/commits/:sha`, by full ID with `stats=false`. Start at the event tip; read only the required count and stage results locally until every required object passes validation. A valid final root needs no extra read. Retain the existing shared throttle and retry behavior.

**Rationale**: The documented single-commit route accepts a commit hash and returns the full ID, author email, parent IDs, and display fields. The optional `stats` flag can omit diff statistics.[2] The [transport](../../src/kuper/gitlab_transport.py) already checks object response shape and enforces the same-origin, no-redirect and terminal-stop policies. The count is bounded corroboration, not a basis for a root search or proof of historical ref membership on its own.

**Alternatives considered**: Listing commits by ref, trying a direct range against an invented base, using MR membership, or traversing every parent. None establishes the requested bounded event evidence. Streaming accepted objects into report rows also fails the spec because a later ancestry failure must invalidate the entire event's membership.

## Share only the post-verification eligibility path

**Decision**: Route a fully verified creation span into the existing author filtering, commit-scoped MR classification and occurrence processing. Use the existing branch label rules, timestamp, deduplication and output. A failed walk contributes no occurrences; a classification failure after a successful walk remains an independent classification gap.

**Rationale**: The collector already separates commit entry validation from filtering, classification and occurrence creation. Reuse the latter path to prevent creation and ordinary push reporting from drifting. Creation validation is stricter and atomic; ordinary range entry handling and diagnostics need not change. Use fixed, safe descriptions for new failures; the existing renderer and credential protections handle the report surfaces.

**Alternatives considered**: Duplicating the report pipeline, counting before classification, or consulting classification after a failed walk. These risk divergent author and date semantics, generated rows, or false membership.

## Planning evidence

- Vendor documentation was inspected in a browser. It supports the request and response shape but does not establish which events or objects a particular instance will expose. No live instance capability check, authenticated Activity lookup, or live end-to-end report was run. See the [release validation gate](quickstart.md#separately-authorized-live-gate).
- The commands below ran at the baseline commit with cached dependencies and scratch test output. They measure existing behavior only, not the planned feature. No test failures were observed. Lint, static typing, browser-based report validation, and all credentialed or live tests were not run during planning.

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)" tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py
```

Focused baseline: **110 passed**.

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"
```

Full offline baseline: **747 passed, 7 deselected**.

## Sources

[1] https://docs.gitlab.com/api/events — GitLab Events API
[2] https://docs.gitlab.com/api/commits — GitLab Commits API
