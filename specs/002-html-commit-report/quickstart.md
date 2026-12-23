# Validation Quickstart

Run from the KUPer repository root. Use an isolated development environment with Python 3.12 for the configured lint tools and preserve Python 3.9 runtime compatibility. Install `.[dev]` into that environment if needed. The test commands target only offline suites; do not run the whole E2E directory or use live credentials.

```sh
python -m pip install -e '.[dev]'
python -m pytest -q -p no:cacheprovider tests/unit/test_kuper_unit.py tests/e2e/test_trustworthy_reporting_offline.py
python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
python -m black --check src/kuper/cli.py src/kuper/gitlab_activity.py tests/unit/test_kuper_unit.py tests/e2e/test_trustworthy_reporting_offline.py
python -m isort --check-only src/kuper/cli.py src/kuper/gitlab_activity.py tests/unit/test_kuper_unit.py tests/e2e/test_trustworthy_reporting_offline.py
python -m pylint src/kuper/cli.py src/kuper/gitlab_activity.py
mypy_report_dir=$(mktemp -d "${TMPDIR:-$HOME}/kuper-mypy.XXXXXX")
python -m mypy --cobertura-xml-report "$mypy_report_dir" src/kuper
```

Keep generated output outside version control. An already provisioned environment can omit the install command. For an offline test-only run using the packages cached in this checkout's environment:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
```

## Acceptance checks

Use existing in-process fake GitLab transport, a dummy credential, deterministic UTC clocks, and pytest temporary output directories. Extend the existing offline suite during implementation; at least one acceptance run should drive the real collector and renderer with only the HTTP boundary simulated.

| Case | Expected outcome |
| --- | --- |
| Known nonempty collection across repositories, duplicate evidence, short-ID collision | Compare the artifact's summaries and links to the independently expected commit set and terminal result; identical short IDs do not merge distinct entries. |
| Verified zero and incomplete with zero or some verified rows | Compare generated artifact text, gap information and exit codes to the [contract](contracts/cli.md). |
| Explicit end, omitted end, and run crossing UTC midnight | Compare report header and terminal period against the fixture, and verify the separate generation date and exact notice under the title. |
| Optional diffs available, unavailable or omitted | Keep the collected rows and coverage unchanged. Verify request accounting and that available diffs appear only inside disclosures. |
| Flag omitted, invalid dates, fatal collection, write failure | No new report is announced or produced; flag-omitted runs make zero optional diff requests. Exercise the write failure at the filesystem boundary, without writing outside test scratch. |
| Literal text and dummy credentials | Verify rendered text and safe links, including Polish characters and template-marker-like text, and check that the dummy credential is absent from both file and diagnostics. |

## Offline browser check

Retain the multi-commit and verified-empty fixture artifacts from the offline suite with pytest `--basetemp` set to a new disposable scratch directory. Open the saved HTML in a real browser with network disabled. Confirm that the notice and dates are visible without expanding anything, and verify pointer and keyboard toggling for one entry and all entries, including the two-activation review in SC-003. Confirm summaries stay visible, diffs do not repeat outside closed details, and empty reports have no actionable toggles.

Planning ran the baseline tests only: 139 passed and two existing period fixture assertions failed, as recorded in [research.md](research.md). Implementation is complete and frozen: the implementation tests, browser check, and lint gates passed (see [verification.md](verification.md)); current plain `python -m pytest -q` baseline is 259 offline tests with 6 live E2E tests deselected. New live GitLab validation was not required for this presentation-only change; any optional live smoke test remains opt-in, requires separate authorization, and inherits the [baseline release constraints](../001-trustworthy-commit-reporting/quickstart.md).
