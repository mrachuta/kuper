# Quickstart: Verify Local YAML Configuration

## Prerequisites

Run from the KUPer checkout root with `uv`, a compatible Python runtime, cached pytest/Requests/PyYAML dependencies, and Git. Use only dummy tokens and simulated GitLab. Pytest places fixture configs and generated HTML in temporary directories, not the checkout.

## 1. Run the offline suite

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
```

Planning baseline: 170 passed. After implementation, run the same suites with the added regression cases. Verify these outcomes against the [contract](contracts/config.md):

**Freeze status (2026-12-23):** implemented and frozen on branch `develop`; plain `python -m pytest -q` passes 259 offline tests (6 live E2E tests deselected), and configured lint/type gates pass.

| Fixture | Expected outcome |
| --- | --- |
| Default and explicit files with distinct dummy tokens and exclusions | Only the selected file controls the authentication header and report scope. A missing explicit file does not use a valid default. |
| Missing, unreadable, undecodable, malformed, or invalid configuration | Nonzero exit with a safe category, zero outbound GitLab calls and no report artifact or announcement. Malformed quoted and multiline fixtures leave no source fragments in captured output. |
| Excluded exact path, namespace descendant and similarly named sibling | No excluded rows or forbidden reads; the sibling remains eligible. Both outputs agree on scope; padded, repeated, blank, and slash-only entries do not change the repository set. |
| Valid token echoed by a simulated response or failure | The token appears only in the captured authentication header, not in terminal output, diagnostics or generated HTML. |

## 2. Verify Git and walk through setup

```sh
git check-ignore -v --no-index -- config.yaml
git check-ignore -q --no-index -- config.example.yaml
git ls-files -- config.yaml config.example.yaml
```

Expect the first command to match the checkout's `.gitignore`, the second to exit `1` (not ignored), and the third to list only `config.example.yaml`. These results were observed at planning time. In a disposable checkout, follow the [README setup](../../README.md) using only a dummy token and one exclusion. Time the walkthrough (target: five minutes); confirm the operator can identify the protected filename and keep a custom override outside source control. Never overwrite an existing local config for verification.

## Release Gates

- **Repository checks**: Run applicable configured Black, isort, pylint and mypy checks before review and record the results. Planning did not run them.
- **Live GitLab**: Not required for the local-config change. Any separately requested live validation needs explicit authorization and must use the existing bounded read-only contract; no credentialed tests were run in planning.
