# Quickstart: Redesigned Commit Report Template Validation

## Prerequisites

- Repository at `/workspace/python/kuper`; Python 3.9+ runtime (tooling target 3.12).
- Offline dependency resolution via cached `uv` packages (no network). Live opt-in variables unset.
- Do not run credentialed/live GitLab E2E suites; this is a presentation-only change.

## Baseline recorded during planning

Pre-change offline suite (scratch cache only, live opt-ins unset):

```sh
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN \
  uv run --offline --no-project --with 'pytest>=8' --with PyYAML --with requests \
  python -m pytest -q -p no:cacheprovider
```

Observed pre-change result: **802 passed, 7 deselected** in 109.55 s, exit 0. This is a baseline, not verification of the new template. See [research.md](research.md).

## Validation after implementation

1. Focused report/CLI regression suites:

   ```sh
   env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN \
     uv run --offline --no-project --with 'pytest>=8' --with PyYAML --with requests \
     python -m pytest -q -p no:cacheprovider \
     tests/unit/test_report_html_safety.py tests/unit/test_report_details.py \
     tests/unit/test_kuper_unit.py tests/e2e/test_offline_reporting_e2e.py
   ```

2. Full offline suite (same command as baseline).

3. Configured static checks once dev extras are provisioned (per constitution; these were not run in planning):

   ```sh
   python -m black --check src/kuper tests
   python -m isort --check-only src/kuper tests
   python -m pylint src/kuper/cli.py src/kuper/gitlab_activity.py
   python -m mypy src/kuper
   ```

## Acceptance checks

- **Header**: offline E2E reports show the verbatim notice directly after `</h1>`, account, ISO period dates, `Generated (UTC): YYYY-MM-DD HH:MM UTC`, and `Coverage status:` always visible; interface labels are English.
- **States**: complete report has no gaps block; incomplete report shows a prominent gaps alert and exit code 1; verified-zero keeps its exact sentence and shows no detail controls.
- **Footer**: exact UTC period boundaries (including omitted-end run-start wording, no `cut-off`/`cutoff` anywhere), instance and account appear in muted small print; no Scope section or excludes/projects/branches listing appears in source or rendered text.
- **Interaction (manual offline browser)**: open a saved report artifact in a browser with network disabled; notice/header/status readable before expanding; one entry toggles by pointer and keyboard; `Expand all`/`Collapse all` affect all entries within two activations; summaries stay visible; diff text appears only inside details; zero-row report has no toggles.
- **Safety**: credential never appears in report or diagnostics; literal Polish/markup content stays escaped; existing refusal behavior leaves prior destination untouched.

## Explicitly not required

- No live GitLab capability checks or writes; existing opt-in live harness notice parser compatibility is preserved by keeping the notice first after `</h1>` and is covered by offline harness tests only.
- No new browser framework or dependency installation.
