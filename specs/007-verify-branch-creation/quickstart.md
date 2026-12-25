# Validation Guide: Verify Branch-Creation Pushes

## Prerequisites

Run from the KUPer checkout root with `uv`, a supported Python interpreter, and cached pytest, Requests and PyYAML packages. The offline runs need no GitLab account or network service; CLI tests use loopback fixtures, dummy credentials and fresh scratch output. Do not opt in to live tests.

## Run the offline regressions

After implementation, run the focused collector and CLI/HTML suites, then the full default offline suite. These commands ran during planning against the unchanged baseline; the new regressions must be added before these commands can verify the feature.

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)" tests/unit/test_push_evidence.py tests/e2e/test_offline_reporting_e2e.py

env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"
```

Compare the collector's recorded reads and CLI outputs with the [acceptance scenarios](spec.md#user-scenarios--testing-mandatory) and [boundary contract](contracts/branch-creation.md). Expected after implementation:

| Scenario | Verification |
| --- | --- |
| Valid zero, 1, intermediate and 20 counts; valid final root | No unnecessary evidence reads, exact full-ID traversal, no probe or fallback, and only eligible rows dated by the observed push. |
| Invalid count, bad/missing object, premature root, repeated ID or multiple parents | Recognizable creation gap, no partial event rows and no classification from that event. A successful independent push keeps its row and date. |
| Valid span with an unavailable classification | Existing classification gap, no affected unclassified row and no membership fallback. |
| Actual CLI with simulated verified-zero or incomplete outcomes | Assert exit 0 or 1 respectively, terminal/HTML row and status parity, no verified-zero message on incomplete runs, and safe literal gap rendering without credentials or raw response text. A reviewer can identify the affected scope without logs. |
| Simulated request limits and scope controls | Existing rate ceiling, retry and terminal-stop policy hold; no reads after a terminal stop; existing ordinary updates, deletions, exclusions and out-of-period behavior still pass. |

## Static checks before implementation review

Use the Black, isort, pylint and mypy commands from the [project's verification guide](../006-automated-live-e2e/quickstart.md), setting its `FILES` variable to the changed Python files. Retain the checked-in settings and put tool reports in scratch. Record the commands, exit statuses and new test counts separately from the [planning baseline](research.md#planning-evidence).

## Separately authorized live gate

Live compatibility has not been exercised. Before claiming that this path works on a specific instance, obtain separate approval for a narrowly scoped, read-only validation using existing Activity events and known expected commits. Confirm the observed creation payload, the single-object reads through the configured instance path, and the CLI's in-period rows and push timestamps against that evidence. Use the existing read-only guard, protected credentials, scratch output and request limits. Do not create branches or merge requests to obtain a sample. If no suitable event or permission exists, record live coverage as unverified, not passed.
