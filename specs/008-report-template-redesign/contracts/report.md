# Report Contract: Redesigned Commit Report Template

`kuper --instance URL --start-date YYYY-MM-DD [--end-date YYYY-MM-DD] [--config PATH] [--report]`

No new flags, config keys or endpoints. This extends the [existing report contract](../../002-html-commit-report/contracts/cli.md) and supersedes its displayed-layout rules where [spec.md](../spec.md) says so.

## Outcomes and exit codes (unchanged)

| Outcome | Exit | With `--report` |
| --- | --- | --- |
| Verified matches | 0 | Write report with header/footer/commit entries; announce path only after success. |
| Verified zero matches | 0 | Write report containing `No qualifying commits found within the verified scope.`, header status and no detail controls; announce path. |
| Incomplete, with or without rows | 1 | Write report with incomplete status in header, prominent gaps alert, any verified entries; announce path; never imply complete or verified zero. |
| Invalid input or fatal collection | Nonzero | Explain failure; create/announce no report. |
| Local write failure | Nonzero | Explain failure; do not announce a successful path. |

## HTML document structure

- Single self-contained UTF-8 HTML document; same local directory and `commit_report_<safe_username>_<timestamp>.html` filename convention; opens and toggles offline with no external assets; atomic publication retained.
- **Header**: title (`<h1>`) followed immediately by the verbatim Polish notice (`<p lang="pl">`, identical to [spec.md](../spec.md) FR-002, visible and non-collapsible). Below it in the header: reported account, period as ISO `YYYY-MM-DD – YYYY-MM-DD`, generation timestamp `YYYY-MM-DD HH:MM UTC`, and always-visible `Coverage status:` value.
- **Interface language**: English chrome (title, labels, buttons, statuses, messages); the notice is the only Polish text.
- **Gaps alert**: rendered only when coverage is incomplete, placed prominently near the header, listing known gaps; complete and verified-zero reports contain no gaps block.
- **Commit list**: grouped by repository (`<h2>`), one entry per distinct collected commit with subject + validated source link, reporting date, short identifier, branch, and optional-diff availability state. Optional diffs live only inside collapsed details. Details (`Details and Diff`) start collapsed; per-entry native disclosure and `Expand all`/`Collapse all` buttons work by keyboard and pointer offline; no controls when there are zero entries.
- **Technical footer**: muted small-print `<footer>` with exact UTC period boundaries (explicit end or run-start boundary for omitted `--end-date`, labeled without `cut-off`/`cutoff`), GitLab instance, reported account and optional-details summary. Visually secondary to the header.
- **Removed content**: no Scope section and no display of `excludes`, projects, branches or author aliases anywhere in the report source or rendered text; the token `cut-off` and token `cutoff` MUST NOT appear in any report text, label or attribute. Terminal output/coverage semantics are otherwise unchanged.
- **Safety**: all collected text is rendered literally via existing escaping; credentials never appear; existing mandatory-markup/credential refusal and atomic-write behavior remain in force. `report_scope` is no longer a consumed slot; unknown slots remain untouched and tests guard against leftover `{{` tokens.

## Template slot contract

- Existing escaped slots (`report_status`, `report_status_class`, `report_period`, `report_generated`, `report_zero`, `report_detail`, etc.) keep single-pass substitution and HTML escaping/redaction.
- Raw HTML slots (`commits`, `report_controls`, `report_gaps_alert`) are produced only by the packaged renderer from already escaped/redacted values; callers cannot inject arbitrary markup via metadata.
- Default metadata values for omitted slots remain empty strings so direct renderer callers without metadata do not emit unresolved placeholders.
