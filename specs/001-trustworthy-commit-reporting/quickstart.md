# Validation Quickstart

Run from the repository root with Python 3.9+ and pytest, Requests and PyYAML available. Use a disposable environment for dependencies if needed (`python -m pip install -e '.[dev]'`). No production credentials are needed. The feature cases below are planned, not tests run by this planning command.

```sh
python -m pytest -q -p no:cacheprovider tests/unit
python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py
python -m black --check src tests
python -m isort --check-only src tests
python -m pylint --rcfile=pyproject.toml src/kuper
mypy_report_dir=$(mktemp -d "${TMPDIR:-$HOME}/kuper-mypy.XXXXXX")
python -m mypy --cobertura-xml-report "$mypy_report_dir" src/kuper
```

The four tools after the two pytest commands (Black, isort, pylint, mypy) are the constitution's Development Workflow lint/type gate; record their results alongside the test runs.

The second path is to be added during implementation. Do not select the whole existing E2E suite: it contains credentialed tests that can write to live GitLab. The new suite drives the existing CLI with a fake or loopback GitLab and dummy token. Use an injected clock for date boundaries and a monotonic test clock for request accounting.

| Scenario | Expected check |
| --- | --- |
| UTC boundaries, same-day range, omitted end, 32/33 days | Exact in-period push eligibility; day 32 accepted, day 33 rejected before requests. An older authored commit can qualify; a later push cannot add it to the earlier period. |
| Multiple pushes and page boundaries | Follow a next link even from an empty page. Check all observed ranges per discovered pair, no unrelated/default-member scans, no follow-up for excluded pairs, and no inclusion based solely on current branch history. |
| Repeated activity, forks, squash and short-ID collisions | Compare against an independently enumerated set: one row per full ID, eligible originals preserved whenever verified, no generated merge/squash rows, and distinct full IDs sharing a short ID retained. A qualifying push can appear in another report. |
| Missing ranges and failures | Bulk push with missing ref, unavailable or ambiguous comparison, and late-page failure are incomplete, not verified zero. Verify a separate genuinely empty case. |
| Request measurement | Observe all request starts including profile, pages, retries, and diffs. The fourth start waits until the sliding window permits it. Exercise `Retry-After`, invalid delay, off-origin links, and redirects; no uncounted calls or credential forwarding. |
| CLI, HTML and optional diffs | Check exit codes, matching sets, period/scope/status, no token, commit source link, and optional detail behavior against [the CLI contract](contracts/cli.md). |

## Release validation gate

Local fixtures prove client behavior, not production load or server-version parity. If separately authorized, validate using an operator-approved, narrowly scoped sample on an appropriate GitLab instance: check event date boundaries, ordinary push ranges, API limits/completeness and unresolved cases against independently known push history. Run one collector, stay under 3 starts/s, and stop on unexpected throttling or errors. The read-only validation procedure does not include writes or production load tests; future live validation remains an opt-in, separately authorized procedure. Record version and observed results before claiming live compatibility; otherwise leave it unverified.

**Gate status (historical sample, 2026-12-22; production-impact claim remains unverified; live validation remains opt-in and separately authorized).** With the user-provided `.env` credentials (never displayed), read-only API probes confirmed GitLab.com reported version `19.8.0-pre`, accepted direct commit revision ranges (`ref_name=before..after`, direct `before..to` semantics, empty same-ref probe), returned commit objects with full IDs/author emails, and returned commit-associated merge request classification. A narrow KUPer compatibility run was then performed on `mrachuta-public/kuper-e2e` using temporary branch `test/live-converge-1797978914146747158`, which was created before the run and deleted afterwards; **that run was not read-only and included branch creation/deletion**. KUPer reported `Coverage status: incomplete`, a `push evidence / unverified branch creation` gap, the independently known ordinary commit row (`2ff94bcb…`, observed push date 2026-12-22 22:35), exited 1, and disclosed no token. No separate written authorization record for those write actions is included in this repository. This sample is historical client-compatibility evidence only: future live validation remains an opt-in, separately authorized procedure, and full production service-impact/load evidence was not measured. Offline fixtures do not by themselves close this gate or establish production impact.

**Freeze note (2026-12-23):** default `python -m pytest -q` is offline-only (259 tests); live E2E tests are excluded by default and require `live_e2e` selection plus `KUPER_RUN_LIVE_E2E=1`.
