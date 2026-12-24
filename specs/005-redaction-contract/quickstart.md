# Offline Validation: Credential Redaction Contract

Run from the KUPer checkout root with `uv`, a supported Python, and cached pytest, Requests and PyYAML. Use temporary files, dummy tokens and injected service/transport doubles. Do not open the operator's private config, contact a GitLab instance, or select `live_e2e`; the existing launcher smoke case uses only loopback.

```bash
scratch=$(mktemp -d "${TMPDIR:-/opt/data/cache/scratch}/kuper-005-plan.XXXXXX")
printf 'Scratch: %s\n' "$scratch"
/opt/data/bin/uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml python -m pytest -q -p no:cacheprovider --basetemp "$scratch/pytest" tests/unit tests/e2e -m 'not live_e2e'
```

This command ran successfully in planning: **511 passed, 6 deselected**. After implementation it also discovers the new offline tests. The baseline count does not establish feature correctness. Test outputs and generated fixture reports belong under the fresh scratch path, not in the repository.

## Acceptance Walkthrough

| Scenario | What to exercise | Expected evidence |
| --- | --- | --- |
| S1.1-S1.3 | Synthetic no-op, short/overlapping secret, marker-order and exhaustion fixtures; normal and exceptional transport/CLI output | Exact eligibility and deterministic safe replacement; no complete token; correct exit and safe wording. |
| S1.4-S1.7 | Record individual sinks and chronological emission with local unit doubles; run offline subprocesses for real stdout/stderr and controlled exits | Split and overlapping tokens never complete; retained prefixes and safe remainder keep their channel; lifecycle and delegated writes preserve their stated behavior. |
| S2.1-S2.4 | Reject valid-schema failures and malformed YAML forms; inject marked and unmarked parser failures; forbid transport and request a report | Exit 1; position only when safe; no candidates, parser excerpts, reads, new files or announcements. |
| S3.1-S3.3 | Generate match, verified-zero and incomplete reports; parse source and rendered text/attributes offline; test markup/notice and assembly-only conflicts with empty and pre-existing destinations | Verify the notice character-for-character under the title, row parity, and literal rendering. Refusal leaves no scratch file and preserves the prior destination; the CLI does not announce a report. |

Use the [boundary contract](contracts/redaction.md) and [acceptance scenarios](spec.md#user-scenarios--testing-mandatory) as the oracle. If doing a manual render review, open only a successful synthetic fixture offline and do not follow links.

## Implementation Review Gate

- Provision declared coverage tooling offline. Capture branch results from the unmodified baseline and final offline runs, including subprocess paths (verify child participation). Store coverage outputs in scratch, and attach the in-scope branch-to-test/removal mapping to review evidence. No planning coverage measurement was possible; the dependency could not resolve from the available offline cache.
- Run the configured Black, isort, pylint and mypy gates using the [project's recorded check commands](../004-gitlab-compatibility/verification.md) and put generated type reports in fresh scratch. Record the actual commands and results; unavailable gates do not pass.
- Confirm unchanged `live_e2e` tests and unchanged request/coverage outcomes under 001-004. No live validation is needed for this local-output feature.
