# CLI and Configuration Contract

`kuper --instance URL --start-date YYYY-MM-DD [--end-date YYYY-MM-DD] [--config PATH] [--report]`

This extends the [trustworthy reporting CLI contract](../../001-trustworthy-commit-reporting/contracts/cli.md) and [HTML contract](../../002-html-commit-report/contracts/cli.md) without new flags, endpoints, or output modes. Launcher compatibility, request limits, date handling, post-collection exit codes and report behavior are unchanged.

- Without `--config`, read `config.yaml` relative to the invocation working directory. With it, read only the supplied path; a missing or invalid override does not fall back.
- The selected file must satisfy the [configuration model](../data-model.md). Use the token only as the `PRIVATE-TOKEN` header for existing authenticated read requests to the selected GitLab instance. Do not echo it in normal output, diagnostics, or generated HTML.
- A config access, decoding, parsing or validation failure yields exit status `1` and an actionable, source-free diagnostic. Make no GitLab requests and create or announce no report for that attempt.
- The effective exclusions are the same in terminal and requested HTML, subject to existing secret redaction. Never fetch branch histories, merge-request details or diffs for projects already known to be excluded. Existing discovery can still resolve project identity when needed to determine whether it is excluded.
- In normal Git use the private `config.yaml` at the repository root is untracked and ignored by `.gitignore`; `config.example.yaml` stays tracked. Arbitrarily named overrides are outside this guarantee.
