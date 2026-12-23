# Phase 0 Research: GitLab Compatibility and Degraded Evidence

## 1. Supported GitLab evidence and capability detection

**Decision:** Keep the existing REST v4 paths and query scope. For a run with a usable distinct-tip push, keep the once-per-run synthetic `before..before` probe and require a complete empty list before reading actual `before..after` ranges. Cache actual lookups by project and full tips, including failures. Evaluate valid equal-tip events locally and do not conflate them with probes. Do not retry a failed capability probe in another project.

**Rationale:** GitLab documents `ref_name` as a branch, tag or revision range, the commit-scoped MR endpoint, and the optional commit diff endpoint.[1]
It also documents a current-user read and project metadata with `path_with_namespace`.[6][7]
Activity documentation describes bulk events that can omit usable per-ref information, including null tip and ref fields.[2]
These interfaces can support the accepted requirements; they do not prove any deployed instance implements the required semantics. An empty synthetic probe screens for obvious incompatibility, not for every possible API defect. Use the existing degraded outcomes for missing or untrustworthy evidence.

**Alternatives considered:** Version checks do not prove behavior or permissions. Branch/default history, merge-base comparisons and MR membership do not prove this push's direct range; they are rejected, not substituted as proxies. A second project probe adds requests and breaks the run-wide decision.

## 2. Bounded pagination, response shapes and gap mapping

**Decision:** Retain Requests and the existing explicit pagination loop. Keep the original route and filter scope as invariants, resolve next links against the page that supplied them and use the server-supplied page position. Reject redirects, unrelated paths, changing filters, conflicting query keys, off-origin links and cycles before another request. Retain unchanged original filters for a same-route continuation that omits them; do not infer a next page without a supplied next link. Apply the same gate to all pages. Distinguish invalid JSON from a decoded wrong shape with typed safe transport errors; do not expose decoder text or body. Keep stage/reason routing in the collector, including the baseline distinction between a non-list MR page and a malformed item in a complete list.

**Rationale:** GitLab documents following its pagination links rather than guessing next URLs; its Commits API does not include `x-total` and `x-total-pages`.[1][3] Existing offline Activity fixtures intentionally use a same-route `?page=2` without repeating the original time filters. Inheriting those filters preserves the query boundary and existing fixture behavior. Existing commit-range continuation fixtures also cover an explicitly repeated `ref_name`. A failed page invalidates the logical list, not previously completed independent lookups.

**Alternatives considered:** Origin-only validation permits unrelated routes/filters; blind next-link following can omit original bounds. Requiring every next link to repeat every filter would reject compatible sparse continuations. Generating missing pages from totals is not supported. Changing the public result schema or replacing the Requests client is unnecessary.

## 3. Deterministic reference and MR validation

**Decision:** Separate positively identified tags and verified out-of-period events before project validation. Use explicit positive integer/ASCII decimal ID checks, a stable event ordinal fallback, and small pure Python validators for Git branch syntax and MR generated identifiers. Preserve absent versus explicit null for equal-tip counts and for required MR fields. Treat branch labels as hints, not push proof.

**Rationale:** Git's branch-name restrictions are stricter than generic ref syntax, and the Git command can expand previous-checkout syntax.[5] A local check accepted `feature/a`, rejected `a..b`, `-dash` and `a//b`, and resolved `@{-1}` using repository state: that last behavior is inappropriate for validating a literal API value. Full tip and MR ID equality is case-insensitive; do not infer a verified classification from a malformed record even when a different record matches.

**Alternatives considered:** Do not invoke Git per event or require Git on the runtime path. Do not stringify arbitrary IDs into URLs or infer branch identity from an unexpected ref namespace or a project default. Do not treat omitted classification fields as explicit null.

## 4. Retry and terminal latch policy

**Decision:** Preserve the existing synchronous transport, injected clocks, shared rolling gate, bounded timeouts and disabled automatic retries/redirects. Use case-insensitive header lookup, finite nonnegative numeric seconds or an HTTP-date, a 60-second inclusive cap in the CLI, at most one retry per request/page, and an immutable first terminal reason. Use controlled clock tests rather than waiting in real time.

**Rationale:** RFC 9110 defines HTTP-date or nonnegative integer seconds, and specifies three accepted date formats; KUPer's finite fractional seconds support is a deliberate compatibility extension specified by FR-008.[4] Wall time interprets the server's date; monotonic time governs request pacing. Only a terminal 429 stops the run, and a stop during optional details cannot change finalized commit coverage. Existing transport seams already support fake clocks, a fake HTTP client and request recording; do not add a mocking framework or other dependency.

**Alternatives considered:** Clamping an excessive delay would retry earlier than authorized. Adapter retries or ungated sleeps obscure attempts and can exceed the shared ceiling. Treating every read failure as terminal would suppress independent evidence and violate the specification.

## Verification provenance

- **Baseline:** `develop` at `8eb87ea`; Python 3.14.9 in the cached ephemeral environment. In this planning run, from the checkout root:

  ```sh
  uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess
  ```

  Result: **259 passed, zero failures** in 60.46 s. The selected launcher test uses loopback with a dummy credential; the other selected tests use offline fixtures. No fixture failure required a change.
- **Documented behavior:** Public vendor/standards documentation was read without credentials. A local Git reference-syntax check did not access a remote. No instance capability or metadata checks, credentialed/live E2E, browser validation, or lint/type reruns were performed during planning. The baseline does not exercise new feature behavior; [quickstart](quickstart.md) defines the implemented-feature gate and separates any optional live certification.
- **Open design questions:** None. No change to the accepted specification or the 001-003 contracts is needed.

## Sources

[1] https://docs.gitlab.com/api/commits
[2] https://docs.gitlab.com/api/events
[3] https://docs.gitlab.com/api/rest
[4] https://www.rfc-editor.org/rfc/rfc9110.txt
[5] https://git-scm.com/docs/git-check-ref-format
[6] https://docs.gitlab.com/api/users
[7] https://docs.gitlab.com/api/projects
