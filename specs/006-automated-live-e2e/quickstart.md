# Quickstart: Verify Automated Live E2E

Run from the KUPer repository root. See the [operator contract](contracts/live-e2e.md) for input formats, credential precedence and cleanup behavior. These are validation instructions, not authorization for the agent to invoke either live group.

## Offline Verification

Baseline and post-change regression gate, using cached packages and fresh scratch output (ran during planning):

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"
```

Expect all offline tests to pass and both live groups to be deselected after implementation. This baseline does not install KUPer's entry point: use an offline scratch entry point or install into an already provisioned environment to test the child bootstrap against loopback. Keep the live selection contract tied to the installed entry point.

Collect-only matrix (no fixtures or live requests):

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest --collect-only -q -p no:cacheprovider --basetemp "$(mktemp -d)"
for selector in 'not live_e2e and not live_e2e_readonly' live_e2e_readonly live_e2e; do
  env -u PYTEST_ADDOPTS KUPER_RUN_LIVE_E2E=1 API_TEST_TOKEN=dummy-only API_E2E_TEST_SA_TOKEN=dummy-only KUPER_E2E_SANDBOX_PROJECT=mrachuta-public/kuper-e2e uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest --collect-only -q -p no:cacheprovider --basetemp "$(mktemp -d)" -o addopts= -m "$selector" tests/e2e/test_kuper_e2e.py
  printf 'collection exit=%s\n' "$?"
done
```

After implementation, default selection contains no live nodes; the explicit selectors choose one read-only case and eleven sandbox cases (seven pre-010 sandbox cases—six baseline plus the 009 branch-creation/reference-fallback case—plus the two 010-amended scenarios and the two 011-amended cherry-pick/rebase content-deduplication scenarios), twelve live cases / fourteen collected nodes total, with no overlap. The offline expression retains the existing offline subprocess case. The unmarked offline harness regressions must prove invalid opt-ins cannot load credentials, a denied method cannot reach the server, and no secret-bearing failure reaches pytest, including with local displays. The fake server that accepts a write then drops the response must record one submission, no replay on repeated callbacks or fresh runs, and verified cleanup or an explicit unresolved-state failure. Do not run live-marked cases to verify these guards.

Configured lint and type gates; the commands below were run on the existing feature test module. After implementation add the new harness and regression paths to each final file argument list:

```bash
scratch=$(mktemp -d)
FILES="tests/e2e/test_kuper_e2e.py tests/e2e/kuper_live_harness.py tests/e2e/test_live_harness_offline.py"
uv run --offline --no-project --with 'black>=24' python -m black --check $FILES
uv run --offline --no-project --with 'isort>=5' python -m isort --check-only $FILES
uv run --offline --no-project --with 'pylint>=3' --with requests --with 'pytest>=8' --with PyYAML python -m pylint --rcfile=pyproject.toml $FILES
uv run --offline --no-project --with 'mypy>=1.8' --with requests --with 'pytest>=8' --with PyYAML python -m mypy --config-file pyproject.toml --cache-dir "$scratch/cache" --cobertura-xml-report "$scratch/mypy" $FILES
```

Require exit 0 from each command, record checks/results, and keep scratch artifacts out of Git. Do not treat a skipped or unavailable gate as a pass.

## Operator-Only Live Validation After Convergence

These commands define the future live interface; **neither was executed during planning**. Use an environment with pytest and the installed KUPer CLI (see the [repository installation instructions](../../README.md)). Load credentials via protected environment or project-root `.env` without echoing them; do not enable shell tracing or wire logging. Run one selection at a time.

1. **Read-only**: Supply `API_TEST_TOKEN` with read-only privileges covering profile, Activity and required project reads. Verify that the previous UTC day is a suitable window, or set `KUPER_E2E_READONLY_DATE` to another supported UTC date with independently verifiable coverage. No sandbox token is required. Run:

   ```bash
   env -u PYTEST_ADDOPTS KUPER_RUN_LIVE_E2E=1 python -m pytest -q -rs -p no:cacheprovider --basetemp "$(mktemp -d)" -o addopts= -m live_e2e_readonly tests/e2e/test_kuper_e2e.py
   ```

   Expect one passing case, observed GET-only traffic, verified exit/summary, one new matching HTML report and the exact visible notice. A skip, coverage gap, forbidden method, or leak does not pass this gate.

2. **Mutating sandbox**: Set `KUPER_E2E_SANDBOX_PROJECT_ID` to the independently confirmed numeric ID and `KUPER_E2E_AUTHOR_EMAIL` to the confirmed primary-account alias. Supply sandbox-authorized primary and setup actor credentials plus the contract's pinned SSH identities. Confirm capacity for regular and squash merges into temporary refs and no unrelated collection-account activity in the measured window. Run only after approving sandbox writes:

   ```bash
   env -u PYTEST_ADDOPTS KUPER_RUN_LIVE_E2E=1 KUPER_E2E_SANDBOX_PROJECT=mrachuta-public/kuper-e2e python -m pytest -q -rs -p no:cacheprovider --basetemp "$(mktemp -d)" -o addopts= -m live_e2e tests/e2e/test_kuper_e2e.py
   ```

   Expect eleven passing sandbox cases (seven pre-010 sandbox cases—six baseline plus the 009 branch-creation/reference-fallback case—plus the two 010-amended scenarios and the two 011-amended cherry-pick/rebase content-deduplication scenarios; twelve live cases / fourteen collected nodes total), including independently confirmed Activity, exact direct-range and squash-classification evidence, the contract-appropriate deletion outcome, force-push history-rewrite and rewritten third-party advisory evidence, cherry-pick/rebase duplicate content collapse with `duplicate_content_merged` advisories, and a valid verified-zero artifact for the exclusion case. Confirm zero open run-owned MRs and zero remaining temporary branches. Unsupported/missing evidence, skips or unresolved teardown do not pass; keep only sanitized status and resource references for manual follow-up. Do not retry an uncertain write or an interrupted run by reusing its identifiers.
