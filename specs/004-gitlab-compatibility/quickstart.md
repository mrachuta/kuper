# Quickstart: Offline Validation

Run from the KUPer checkout root with `uv`, a supported Python, and cached pytest, Requests and PyYAML. Use only dummy credentials, fake HTTP and controlled clocks; use the existing pytest temporary directories for configs and HTML files. Do not use the operator's private config. The single launcher compatibility test connects only to loopback.

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py tests/e2e/test_kuper_e2e.py::test_cli_accepts_end_date_in_real_subprocess
```

This command passed the 259-test baseline during planning and discovers all added regression cases. **Freeze status (2026-12-23):** implemented and frozen on branch `develop`; plain `python -m pytest -q` passes 511 offline tests (6 live E2E tests deselected), and configured lint/type gates pass.

| Scenario group | Validation and expected result |
| --- | --- |
| R1-R6: range and scope | Feed support, unsupported and failure responses (including later pages), divergent history and equal tips. Check exact query bounds, request counts, typed gaps, retained independent matches and no fallback. Verify refused continuation and redirect targets never receive a request. |
| E1-E5: malformed evidence | Inject decoder errors and separately use valid JSON with an invalid shape at each applicable stage. Validate MR list/record/field distinctions, explicit null, invalid refs and project identities, and retained independent evidence. |
| E6: CLI and HTML | Use the real collection path against fake HTTP, with a scratch config and temporary output directory. Compare terminal and requested HTML, including an incomplete report with no rows, profile failure with no artifact, dummy-token suppression and literal rendering. |
| T1-T5: retries and rate gate | Use controlled wall and monotonic clocks for header cases, exact and excessive cap, timing and request-window checks. Simulate terminal failures at each required stage and optional diffs. Assert no later starts or waits after a latch, clean state on a new run, and unchanged optional coverage. |

Use the detailed [acceptance matrix](spec.md#user-scenarios--testing-mandatory) and [boundary contract](contracts/gitlab-compatibility.md) to review expected results. Keep the existing 001-003 tests; if a fake response needs to represent a newly tightened contract, correct the fixture without weakening its expected result. The implementation review record must list the actual offline test count and all configured Black, isort, pylint and mypy results. The project's [existing verification record](../003-local-yaml-config/verification.md) provides the documented lint commands; direct generated reports, including mypy coverage output, to a fresh scratch directory. Report missing tools or failed checks rather than marking them passed.

## Separate live validation gate

No live GitLab capability, E2E behavior or impact was verified in planning. Offline tests are the feature acceptance gate. Before claiming support on a particular instance, obtain separate approval for a narrowly scoped, read-only smoke check using an operator-selected known push and project, the same request controls, and a private read-only credential. Confirm the empty probe, exact known range, supported pagination and required MR evidence. Stop at any terminal throttle or unexpected scope. Do not use the credentialed E2E suite for this check: it has write flows. Without approval and observed results, leave instance certification unverified.
