# CLI and Report Contract

`kuper --instance URL --start-date YYYY-MM-DD [--end-date YYYY-MM-DD] [--config PATH] [--report]`

Keep `-s` and `-e`, the local YAML configuration (`token`, optional `excludes`), and the existing Python launcher compatibility. `--report` requests local HTML and optional diffs; terminal-only runs make no diff requests. Tokens never appear in diagnostics or report artifacts.

| Outcome | Exit | Observable behavior |
| --- | --- | --- |
| Verified matches | 0 | Report the verified rows and the period, scope and complete status. Print the path if HTML is successfully written. |
| Verified zero matches | 0 | Explicitly report no qualifying commits within the verified scope; an empty HTML artifact is not required. |
| Incomplete coverage | 1 | Show incomplete status, reason and affected scope where known. Verified rows may be shown. If HTML is produced, it must visibly carry the same status and commit set. Never use the verified-zero message. |
| Invalid input or local output failure | Nonzero | Explain the error. Invalid dates make no GitLab calls; a write failure must not announce an HTML path as successfully written. |

Rows use an observed qualifying push date. The same full ID counts once in one report, even across forks; a qualifying observed push may appear in a different period. Optional detail failures retain the row and distinguish unavailable from not requested. Missing scope/dates in output are contract failures even if the row set happens to be correct.

**Supersession note:** `002-html-commit-report` supersedes the verified-zero empty-artifact rule above when `--report` is passed. With `--report`, verified zero produces an HTML artifact containing the explicit verified-zero message; the "empty HTML artifact is not required" rule remains only for runs without `--report`.
