# CLI and HTML Report Contract

`kuper --instance URL --start-date YYYY-MM-DD [--end-date YYYY-MM-DD] [--config PATH] [--report]`

This extends the [existing CLI contract](../../001-trustworthy-commit-reporting/contracts/cli.md), including launcher compatibility and `-s` / `-e`. No new flags, configuration, or network endpoints. The one change to the original coverage outcomes is that verified zero with `--report` now requires an HTML artifact.

| Outcome | Exit | With `--report` |
| --- | --- | --- |
| Verified matches | 0 | Report the collected entries and announce the written path. |
| Verified zero matches | 0 | Write a report saying `No qualifying commits found within the verified scope.` and announce its path. |
| Incomplete result, with or without verified entries | 1 | Write a report showing incomplete coverage and known gaps with any verified entries. Announce the written path but never imply complete coverage or verified zero. |
| Invalid input or fatal collection before a result | Nonzero | Explain the failure; do not generate or announce a report for the attempt. |
| Local write failure | Nonzero | Explain the write failure and do not announce a successfully written path. |

Without `--report`, terminal-only behavior remains unchanged and makes no optional diff requests. Reporting consumes the same result and does not change required collection or its request limits.

## Local HTML

- Preserve the current local output location and `commit_report_<safe_username>_<timestamp>.html` naming convention. The document opens offline without external assets.
- Directly under the title, show the exact Polish text in [FR-005](../spec.md), outside any disclosure. Separately show the actual effective UTC period and labeled UTC generation date, plus scope, coverage status and known gaps.
- Keep one visible summary per distinct collected commit, with repository, reporting date, short ID, branch, subject and source link. Details start closed. Each entry has a keyboard- and pointer-operable disclosure; Expand all and Collapse all affect all entries without hiding summaries or header. No actionable controls for zero rows.
- Keep optional diffs inside details. Unavailable details are indicated without altering coverage or the row set; retain the distinction between unavailable and omitted. Render collected text literally and never expose access credentials. Source links are user-initiated and may require connectivity and permissions.
