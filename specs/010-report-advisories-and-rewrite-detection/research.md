# Research: Report Advisories and Rewrite Detection

**Date**: 2026-12-25 | **Baseline**: `develop` at `852165c`

## Advisory model, aggregation and rendering

**Decision**: Collect advisories in `KuperService.get_gitlab_commits` in a dedicated map keyed by `(advisory_type, path_with_namespace, branch)`. Store a positive integer `occurrence_count` and build the result as `advisories` sorted ascending by `(path_with_namespace, branch, advisory_type)`. Confirmed history rewrites add one per qualifying push event; rewritten third-party advisories count unique lowercase third-party commit identifiers per `(path_with_namespace, branch)`. Keep the collection separate from `gaps`; `status` remains `incomplete` only when `gaps` is non-empty. Omit the advisory section from terminal and HTML whenever the collection is empty. Render a shared canonical line (`ADVISORY [<type>] <path> @ <branch>: <count>`) under a dedicated `Advisories` heading in terminal and as an informational `<section class="advisory-section">` in HTML, using only renderer-built markup, HTML escaping and 005 redaction. Pass advisory lines through report metadata so terminal and HTML fields/order come from one formatter.

**Rationale**: The spec fixes key, count semantics and sort order. A separate collection makes non-fatal behavior structurally obvious and keeps existing gap/alert code untouched. A single formatter eliminates terminal/HTML drift and limits template surface to one renderer-built raw slot.

**Alternatives considered**: Reusing `gaps` with an informational flag (would confuse incomplete-coverage logic and alerts); formatting HTML and terminal independently (raises parity drift); storing advisory text directly from API payloads (would risk leaking email addresses/messages and break literal concerns); sorting only in the renderer (collector result would not be deterministic).

## Bounded single-page reverse-range read

**Decision**: Add one transport method for a bounded single-page JSON-list read beside `get_json`/`get_paginated`. It reuses existing origin validation, `_request` (rate gate, retry, timeout, `PRIVATE-TOKEN`, no redirects, terminal latch), JSON decode and list-shape failure handling, issues one GET, and follows no next link. A non-empty list confirms divergence immediately even if a continuation is advertised. For an empty list, inspect the response continuation state using the existing Link parsing semantics; only a completely paginated empty page with no next continuation confirms fast-forward. An advertised/malformed continuation on an empty page fails closed as a continuation/transport error. The collector calls it with `ref_name=<after>..<before>` and `per_page=1` and maps any failure to the existing gap.

**Rationale**: Reusing `get_paginated` would follow `Link` pages for `per_page=1`; a large reverse range could cause many requests and violate the bounded check. A dedicated method keeps transport encapsulation (rate/retry/origin/terminal/token) intact and encodes the 004 rule that an empty page with a continuation is not proof of an empty logical list. A non-empty first page is sufficient evidence for rewrite detection and needs no further page.

**Alternatives considered**: Calling `get_paginated` and stopping after the first page by changing shared semantics (risks existing classification/diff pagination); calling private `_request` from the collector (bypasses encapsulation and duplicates shape/origin rules); using `get_json` (rejects list responses as wrong shape); treating any empty first page as fast-forward (contradicts the 004 pagination-completeness guarantee); reading all pages (unbounded request volume).

## Reverse-range trigger placement, cache and failure mapping

**Decision**: Run the reverse check in the existing per-push loop only after the forward `before..after` range read succeeded and the push branch handled its entries, and only when no terminal stop has latched. Existing control flow already continues before this point for excluded projects, failed metadata, deletion, invalid/zero tips, creation branches, equal tips, unsupported/failed probes and failed forward ranges. Cache outcomes under `(project_id, after, before)` in a run-local dictionary for both successful outcomes and failures. On `rewrite`, increment the history-rewrite advisory for this qualifying push; on `fast_forward`, do nothing; on failure, reuse/add the existing `push evidence / unverified push range` gap scoped to the push's `event_label`. Do not issue a second request for cached outcomes; cached failures still add the gap. The existing post-loop terminal-stop gap handling remains unchanged. Previously verified occurrence rows and earliest-timestamp/date deduplication are untouched.

**Rationale**: This placement enforces every trigger condition in the spec without inventing a new event traversal and avoids reverse reads when forward membership itself is unresolved. Existing throttling and terminal-latch checks already stop the loop. Mapping failures to the established range gap avoids a new gap vocabulary and preserves HTML/terminal rendering and exit 1. Caching matches the existing range/classification caches and repeated sightings in one run.

**Alternatives considered**: Running the reverse check before the forward range (would waste requests on pushes whose range fails); creating a new `history rewrite verification` gap reason (diverges from 004 gap vocabulary); keying cache by branch or `(path, branch)` (spec fixes project ID + tips; branch copies with same tips should reuse evidence); counting cached rewrites only once globally (spec counts qualifying rewrite pushes; each qualifying event increments its branch's advisory).

## Rewritten third-party commit detection

**Decision**: Extend `record_valid_entries` — the single shared path called only after a full verified range or a fully verified 1–30 creation walk — with a non-author branch check before the existing author filter's `continue`. When `author_email` is not in the accepted lower-cased email set, inspect `committer_email` from the already-fetched entry: only a string containing `@` whose stripped, case-insensitive value is in the accepted set records a `rewritten_third_party_commits` advisory. Track unique canonical commit identifiers per `(path_with_namespace, branch)`. Do not read any additional API evidence, do not alter author qualification or classification, and do not emit gaps for missing, null, non-string, blank or non-`@` committer values. Because creation entries are staged and `record_valid_entries` is called only after the whole walk validates, a failed creation walk naturally emits only its existing `unverified branch creation` gap and no advisory.

**Rationale**: Reusing the shared verified-entry path guarantees identical behaviour for both range and creation evidence and prevents any advisory from unverified or partially walked commits. The already-validated entry model carries `committer_email`; inspecting it adds no requests. Keeping exclusion and qualification author-only satisfies FR-008/FR-009 and preserves strict `author_email` validation.

**Alternatives considered**: Scanning raw range/creation response entries before validation (could emit advisories from failed walks/malformed records); checking committer in the range parser only (misses verified creation walks); treating missing/malformed committer as a coverage gap (spec forbids); counting duplicate SHA occurrences per occurrence (spec requires unique SHAs per project+branch).

## Bounded live e2e amendment

**Decision**: Add two new `live_e2e` sandbox cases: an 8th case that creates a run-owned branch and force-rewrites only that run-owned non-protected branch with an expected prior/result tip, confirms the force-push Activity event and checks the `history_rewrite` advisory, complete status and exit 0; and a 9th case that advances a run-owned branch with a commit whose author email is a third-party value and whose committer email is the primary accepted identity, confirms the commit remains excluded and a `rewritten_third_party_commits` advisory is displayed in terminal and HTML (with complete status/exit 0 and verified-zero wording when no row qualifies). Extend the live harness with a narrowly constrained owned-branch force-push operation: reject any ref outside the run namespace, any protected/default/preexisting/moved branch, require expected prior and resulting SHAs, use `--force-with-lease`/explicit lease against that run-owned ref, register an `update_ref` intent, and reconcile via fresh branch reads. Explicitly amend the 006 live contract and spec ceiling from seven to nine sandbox cases (ten live cases including read-only) through the 010 contract; update README, quickstart references and `test_live_harness_offline.py` selection-matrix expectations (nine sandbox nodes, twelve collected nodes overall). No live execution during planning/implementation; live outcomes remain a separately authorized release gate.

**Rationale**: The spec requires opt-in live scenarios for both detections, but the prior 006 contract forbids force-push and caps the sandbox group at seven cases. An explicit, narrowly scoped amendment satisfies the requirement without weakening the sandbox safety boundary. The third-party scenario needs no force-push because Git's author/committer identities and a normal branch advance already expose the commit fields. The 009 experience shows live cases must not fabricate server associations; here the service state is produced directly by Git pushes and fresh GET evidence.

**Alternatives considered**: Folding both checks into existing cases (avoids a ceiling change but makes existing cases overloaded and force-push still needs an authorization change); adding two cases silently beyond the ceiling (forbidden by the "never silently exceed" rule); adding assertions without force-push (cannot verify rewrite detection live); running live scenarios during delivery (constitution and 006 forbid it).

## Planning evidence

**Decision**: Extend `FakeGitLab` with reverse-range handling triggered by the reverse request contract (`per_page=1`, distinct tips), separate `reverse_calls` recording, default fast-forward outcome and configurable rewrite/failure/continuation responses; preserve existing forward range recording for legacy assertions. Update existing tests that assert exact total request traces/rate windows or `range_calls` counts because every eligible forward-range push now legitimately performs one reverse read; assertions must reflect the new bounded contract rather than suppressing detection. Add a focused `tests/unit/test_advisories_and_rewrites.py`, transport tests in `test_gitlab_transport.py`, HTML/CLI tests in existing report files and e2e assertions in `test_offline_reporting_e2e.py`.

**Baseline commands and results** (cached dependencies, scratch output, live opt-ins unset; pre-change baseline, not feature verification):

```bash
cd /workspace/python/kuper
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan010/tmp_focused \
  tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS \
  uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML \
  python -m pytest -q -p no:cacheprovider --basetemp /opt/data/cache/scratch/plan010/tmp_full
```

- Focused baseline: **189 passed**.
- Full offline baseline: **898 passed, 8 deselected** in 49.36s.
- Collect-only baseline with dummy opt-in: `-m live_e2e` → **7/10 collected (3 deselected)**; `-m live_e2e_readonly` → **1/10 collected (9 deselected)**; unfiltered `tests/e2e/test_kuper_e2e.py` → **10 collected**.
- Not run: Black, isort, pylint, mypy, browser report review, and all credentialed/live tests. No failures observed in the offline runs above.

## Sources

- Repository source inspected during planning: `src/kuper/gitlab_activity.py` (discovery, probe/range cache, creation walk, classification, result and report rendering), `src/kuper/gitlab_transport.py` (`get_json`, `get_paginated`, origin/rate/retry/terminal handling), `src/kuper/cli.py` (terminal/HTML metadata and gap lines), `src/kuper/templates/template.html`, `tests/unit/support.py`, `tests/unit/test_push_evidence.py`, `tests/unit/test_report_html_safety.py`, `tests/e2e/test_offline_reporting_e2e.py`, `tests/e2e/test_kuper_e2e.py`, `tests/e2e/kuper_live_harness.py`, `tests/e2e/test_live_harness_offline.py`, `README.md`.
- Baseline contracts: `specs/001-trustworthy-commit-reporting/contracts/cli.md`, `specs/002-html-commit-report/contracts/cli.md`, `specs/004-gitlab-compatibility/contracts/gitlab-compatibility.md`, `specs/005-redaction-contract/contracts/redaction.md`, `specs/006-automated-live-e2e/contracts/live-e2e.md`, `specs/007-verify-branch-creation/spec.md`, `specs/008-report-template-redesign/contracts/report.md`, `specs/009-squash-fallback-and-branch-limit/spec.md`.
- No external network requests were made during planning; live GitLab behavior remains unverified until separately authorized live execution.
