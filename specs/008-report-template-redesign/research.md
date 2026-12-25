# Research: Redesigned Commit Report Template

## Baseline verification

- Pre-change offline suite command (scratch cache only, live opt-ins unset):
  `env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN uv run --offline --no-project --with 'pytest>=8' --with PyYAML --with requests python -m pytest -q -p no:cacheprovider`
- Observed result: **802 passed, 7 deselected** in 109.55 s, exit 0. No pre-existing failures.
- Not run during planning: Black/isort/pylint/mypy (environment not provisioned with dev extras), real-browser walkthrough, live GitLab E2E suites. Live tests remain operator-authorized only.

## Reuse the packaged renderer and template slots

- **Decision**: Continue editing `KuperOutput.generate_report`, `src/kuper/cli.py` report metadata, and the two packaged templates. Keep single-pass `{{ slot }}` substitution, HTML escaping and the existing `_report_contains_secret` refusal path. Add only presentation/metadata formatting; no new module or dependency.
- **Rationale**: The renderer already groups rows by repository, escapes literal content, redacts the credential and writes atomically. The CLI already produces period and scope data for terminal output; report metadata can be derived from the same result without new collection.
- **Alternatives considered**: A new templating engine, client-side rendering or a rewritten report generator adds risk and dependencies with no user-visible benefit.

## Header format and notice placement

- **Decision**: Put the unchanged notice as the first block directly after `</h1>` (`<p lang="pl" class="report-notice">…</p>`), prominently styled inside the header region; place account, ISO period dates, UTC generation timestamp and coverage status in the header below it. Preserve the existing label text `Coverage status:`, `Period` and `Generated (UTC)`. This preserves the existing live-harness parser `report_notice()` and the `header_after_title()` test helper contract (notice is the first element after the title).
- **Rationale**: FR-002 mandates the notice directly below the title and verbatim; keeping it first after `</h1>` satisfies both the spec and existing parsers, while a styled header card makes it prominent. The mockup's ordering (metadata between title and notice) is visual reference only.
- **Alternatives considered**: Moving metadata above the notice breaks the existing parser/acceptance helper and weakens "directly below the title". Changing the notice wrapper text would risk wording drift.

## Generation timestamp

- **Decision**: Add a UTC generation timestamp formatter returning `YYYY-MM-DD HH:MM UTC` (aware UTC clock, minute precision) and pass it into `report_meta["report_generated"]`; capture the clock value once in `_run` at report creation. Preserve the legacy local filename timestamp independently. Existing tests currently monkeypatch `utc_generation_date`; plan updates the test helper to the new timestamp formatter (keeping an optional `now` parameter for determinism).
- **Rationale**: FR-003 asks for date and time in UTC; `utc_generation_date` returns only a date. A single captured aware UTC moment avoids inconsistency with the filename's local time and stays independent from an omitted-end run-start boundary across UTC midnight (002 edge case).
- **Alternatives considered**: Showing only the UTC date (rejected by the design interview); deriving the timestamp from the filename (local time, not UTC, and second-level collision risk); showing local time only (spec requires UTC).

## Period presentation: header dates vs exact footer

- **Decision**: Split the existing `_period_summary` logic into two formatters:
  - Header `report_period`: ISO date range `YYYY-MM-DD – YYYY-MM-DD` (for omitted `--end-date`, the effective inclusive end date is the UTC calendar date of the run-start boundary already exposed as `period["end"]`/`period.end_label`).
  - Footer `report_period_exact`: exact UTC boundary moments from `period_info` (`start_at`, `end_at` or `cutoff`), e.g. `2026-03-16 00:00:00 – 2026-04-16 00:00:00 UTC` for explicit end and `2026-12-22 00:00:00 – 2026-12-22 11:15:30 UTC (run start)` for omitted end (fractional seconds retained when present). No `cut-off`/`cutoff` token anywhere.
- **Rationale**: FR-003 wants clean header dates; FR-008 wants exact UTC boundaries discreetly in the footer, with omitted-end wording free of cutoff jargon. Terminal `_period_summary` output remains unchanged for terminal/HTML status parity where required.
- **Alternatives considered**: Keeping the old `(UTC)`/`run-start cutoff` summary string in the report (violates FR-007/FR-008); omitting exact boundaries altogether (loses audit information and the omitted-end semantics).

## Coverage status and gaps-only alert

- **Decision**: Keep `Coverage status: <status>` always in the header using the existing redaction-safe display status. Render a prominent alert block containing known gaps only when `report_status_class == "alert"` (incomplete); for complete reports emit no gaps markup at all. Build the alert HTML inside `generate_report` from the redacted/escaped gap lines so literal markup stays escaped. Preserve the verified-zero sentence `No qualifying commits found within the verified scope.` and its placement.
- **Rationale**: FR-005 requires gaps only when incomplete as a prominent alert; existing tests and operators rely on the status wording and zero-match text. Escaping in the renderer keeps the refusal/redaction contract intact even for gap text containing secret-like tokens.
- **Alternatives considered**: Leaving an empty "Coverage gaps: None" block on complete reports (violates "only when incomplete"); moving the alert into `cli.py` as raw HTML (bypasses renderer escaping and single-pass slot rules).

## Remove Scope section; muted technical footer

- **Decision**: Drop `report_scope` from `report_meta` and remove the Scope paragraph from `template.html`; keep `_scope_summary` only for terminal output. Pass `report_instance` (from `scope.instance`/CLI instance) and `report_account` (reported account email) into `report_meta` and render them in a small muted `<footer class="tech-footer">` with `report_period_exact` and the existing optional-details summary (`report_detail`). Values stay escaped/redacted through normal slots.
- **Rationale**: FR-006/FR-008 move instance/account to the footer and remove excludes/projects/branches/author listings. Reusing the existing `report_detail` summary preserves per-report detail state without adding new collection or metadata.
- **Alternatives considered**: Keeping a collapsed Scope section (contrary to "remove"); dropping instance/account entirely (loses traceability the user chose to retain in small print).

## Controls, styling and commit entry preservation

- **Decision**: Keep native `<details>`/`<summary>` per commit, with details collapsed by default; keep the `Expand all`/`Collapse all` buttons and local script, updating the script to stay safe when controls are absent (zero rows). Modernize CSS/markup for a header card, alert styling, responsive wrapping and print-friendly output using no external assets. Preserve commit grouping (`<h2>` repository heading), link, subject, date, short SHA, branch (`<strong>Branch:</strong>`, `<strong>Details and Diff</strong>` labels) and per-entry `Optional detail:` availability states in `commit_template.html`.
- **Rationale**: FR-009–FR-012 demand the same interaction model offline; existing tests assert repository headings, metadata labels and escaped diff content. CSS-only visual redesign avoids JS framework or external fonts.
- **Alternatives considered**: Custom JS disclosure widgets (native details already offer keyboard/pointer behavior); loading external CSS/fonts (violates offline self-containment).

## Tests and documentation impacted

- **Decision**: Update the existing expectations that encode the old layout: `tests/e2e/conftest.py` (`fixed_generation`, `header_generated_date`, `header_after_title`), `tests/e2e/test_offline_reporting_e2e.py` (scope-in-report assertions, old period strings, header date/time assertions, gaps alert assertions), `tests/unit/test_report_html_safety.py` (slot/meta fixtures and `Coverage status` expectations as needed), and `tests/unit/test_kuper_unit.py` (report_meta keys/title expectations where scope keys are asserted). Add regression assertions for: notice still first after `</h1>` and verbatim, ISO header dates, UTC timestamp date+time, footer exact period without `cut-off`/`cutoff`, instance/account only in footer, no Scope listing, gaps alert present only when incomplete, no footer/alert regression for verified zero, zero-row reports without controls, and unchanged redaction/refusal. Update README's "HTML report artifact" bullet for FR-014. The live harness notice parser is preserved by keeping the notice wrapper first after `</h1>`; no live tests are run.
- **Rationale**: Several tests explicitly assert the old Scope/Period/cutoff layout; they must be updated to the superseding contract rather than left failing. Adding explicit negative assertions (`cut-off`, `cutoff`, excludes) prevents regressions.
- **Alternatives considered**: Relaxing assertions broadly (rejected; must keep meaningful regression checks); changing production formatting to satisfy stale fixtures (not applicable; baseline is green at 802 passed).
