# Report Data Model

No persistence schema or collector changes. Project the existing collection result into the current HTML renderer.

| Entity | Fields and rules |
| --- | --- |
| Collection result | Existing ordered commit list, coverage status (`complete` or `incomplete`), scope, known gaps, effective period, and optional-detail status. A fatal failure before this result is available is not an empty result. |
| Report header | Title; fixed notice from spec FR-005; separately labeled generation date (`YYYY-MM-DD`, UTC); the same effective period, scope and coverage status shown in the terminal; known gaps and optional-detail summary. |
| Commit entry | Full ID (`sha`) is the existing identity; displayed short ID, repository, branch, reporting date, first-line subject and source link stay visible. Detail state and optional diff are disclosed on demand. Ordered rows are rendered once, without new filtering, deduplication or sorting. |
| Local artifact | UTF-8 HTML in the current working directory, using the existing username-safe timestamped filename. Its path becomes reportable only after successful replacement of the destination. |

## State Rules

- Complete plus no rows is verified zero. Incomplete plus no rows is not verified zero; retain the status and gaps.
- Optional diff state is independent of completeness. An unavailable diff never removes a row. Do not copy available diff text into the visible summary.
- An explicit end date is inclusive in UTC; an omitted end uses the actual UTC run-start cutoff. Generation date is sampled separately at the report write stage.
- Text fields are rendered as literal text. Only the existing permitted web-link schemes are rendered as navigable source links. Credentials are not report fields; guard output and diagnostics against disclosure.
- With at least one entry, each disclosure starts closed and may be changed independently or in bulk until the page is reloaded. With zero entries, there are no actionable controls.
- CLI flow: validate and collect; if a result exists and `--report` is set, render and write locally; announce the path on success only; then return the coverage-based status. A failed write is an error regardless of coverage.
