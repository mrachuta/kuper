## Project name
kuper - a python script that collects users' commit history and detailed commit information from GitLab instances.

## Table of contents
- [Project name](#project-name)
- [Table of contents](#table-of-contents)
- [General info](#general-info)
- [What a report covers](#what-a-report-covers)
- [Technologies](#technologies)
- [Setup](#setup)
- [Usage](#usage)
- [Testing](#testing)
- [Thanks](#thanks)

## General info
KUPer collects a developer's verified GitLab commit contributions for a reporting period using only read-only GitLab API calls. It discovers repositories and branches from the authenticated developer's Activity push events, verifies the commits each observed push added, and reports each full commit identifier once per report.

## What a report covers

- **Scope**: one GitLab instance and one authenticated developer account. The authenticated account's primary email is used for authorship, plus any explicitly confirmed aliases listed under `author_emails` in the local YAML config. Configured `excludes` match whole project paths or namespace descendants (a path such as `group/repo` also excludes `group/repo/sub`, but not a similarly named sibling).
- **Reporting dates**: a commit row uses the timestamp of the earliest qualifying observed in-period push from the developer's Activity timeline, in UTC. It does not use the commit author date, committer date, merge request timestamps or current branch membership. A commit authored earlier can qualify when it was pushed in the period; a commit merely present in branch history does not qualify without verified push evidence. No history is persisted between runs, so a qualifying re-push may appear in a later report as well, but the same full commit identifier appears at most once in any one report (including across projects and forks). Distinct full identifiers that share a short display identifier remain separate rows.
- **Push evidence**: support is capability-based, not a claim about a minimum GitLab release, edition or all instances. For the first otherwise eligible distinct-tip push in a run, KUPer probes that project once with an empty synthetic direct range; only a completely fetched empty list enables actual `before..after` direct revision-range reads (commits reachable from the new tip and not the previous tip), including rewritten or divergent histories. A completely fetched nonempty probe reports direct ranges unsupported and a failed probe reports them unavailable; each affected push is reported as an incomplete coverage gap, and KUPer does not probe a second project or fall back to a broad scan, project/branch/default history, diff-producing comparison or merge-request-only attribution. Actual range results and failures are cached by project and full tips for the run; a failed range discards all pages of that lookup and affects only its scope while independently verified rows remain. Equal valid full tips (compared case-insensitively) are verified locally without a probe, range or classification read: an absent `commit_count` or an integer zero adds no commits, while any other declared count (including null, a boolean, a non-integer, or a positive or negative number) reports a `contradictory equal-tip evidence` gap. Malformed or zero tips and deletion signals follow the existing creation, deletion and invalid-tip rules, and a consistently confirmed branch deletion adds no commits. Generated merge and squash results are classified with commit-scoped merge-request evidence across every page, regardless of when the merge request was last updated; every associated merge request must expose explicit `merge_commit_sha`/`squash_commit_sha` fields (null or a full SHA) or coverage is reported incomplete. Multi-parent merge commits are excluded from verified parent evidence even without an associated merge request, and missing/invalid parent or classification evidence is reported as a gap rather than counted. Contradictory or insufficient deletion metadata is reported as a scoped coverage gap.
- **Period**: explicit dates form the half-open UTC interval `[start midnight, day after end midnight)`; a same-day range is valid. Omitted `--end-date` uses the run's start time as the cutoff. The start date must be no more than 32 UTC calendar days before today; older or reversed/invalid ranges are rejected before any GitLab request.
- **Incomplete coverage**: if required evidence cannot be verified, KUPer reports `Coverage status: incomplete`, lists the affected gaps, exits with code 1 and never presents the run as a verified zero-match report. Malformed responses distinguish invalid JSON, wrong JSON shape (`null` or a non-object for a singular read, or a non-list for a paginated read), HTTP/network and continuation failures with safe fixed diagnostics that omit response bodies and decoder excerpts; each read stage maps to its existing gap (authenticated profile is fatal with no report, while Activity discovery, project metadata, range capability, actual push range and commit-scoped classification report their named incomplete gaps). Invalid or missing project/branch references are skipped as scoped gaps without initiating repository reads for the invalid event. Verified rows may still be shown, and an HTML report produced for the same run carries the same status, period, scope (including all accepted author identities) and row set.
- **Optional details**: `--report` writes local HTML and requests diffs only after commit coverage has been determined. Without `--report`, no diff requests are made, and push-range evidence is read from paginated commit lists rather than diff-producing comparisons. Optional diffs never change the commit set or coverage status; the output distinguishes not-requested details from requested-but-unavailable details.
- **HTML report artifact**: with `--report`, KUPer writes a UTF-8 HTML file in the current directory using the existing `commit_report_<safe_username>_<timestamp>.html` naming convention for every returned coverage result, including a verified zero-match result (`No qualifying commits found within the verified scope.`). The report lists only the distinct commits collected for that run and carries the same coverage status, known gaps, scope and effective UTC period as the terminal; it does not imply broader commit coverage or classify commits as creative work. Directly under the title is the fixed Polish notice, and the header shows a separately labeled `Generated (UTC)` date for the report write, which can differ from an omitted-end run-start cutoff across UTC midnight. The file opens offline without external assets; commit details start collapsed with native disclosures and local Expand all/Collapse all controls for keyboard and pointer use, and reports with zero entries have no detail controls. Optional diff text appears only inside collapsed details, while unavailable and omitted states remain distinguishable. An incomplete run still exits with code 1 even when its report is written.
- **Load limit**: all reads for a run (profile lookup, Activity pages, project metadata, direct push ranges, commit classification, retries and optional diffs) share one rolling ceiling of at most 3 request starts in any one-second window using elapsed monotonic time; when the oldest start reaches one second it leaves the window. Redirects are not followed, pagination only follows validated same-origin next links that keep the same route and original filters while advancing the server-supplied page position (including compatible sparse links), and collection stops rather than exceeding the limit, following an invalid/unrelated/cyclic target, or scanning undiscovered repositories/branches. `Retry-After` is matched case-insensitively and trimmed: the first 429 may retry the same GET/page once, no earlier than a finite nonnegative delay in seconds (fractional allowed) or a valid HTTP-date, capped at 60 seconds inclusive with elapsed dates treated as zero and zero delay causing no retry sleep; the retry still passes through the rate gate. Missing, empty, unparseable, negative, NaN, infinite or over-cap values latch distinct terminal causes (`unusable retry delay`, `retry delay exceeds cap`) and a second 429 latches `repeated throttle`. Any terminal throttle during required collection issues no further GitLab requests or waits for the run (including remaining pages, later items and requested diffs), preserves already verified rows and reports the triggering gaps plus `terminal throttling stop`; a run starts with a fresh latch. If the terminal throttle occurs only during optional diff retrieval after coverage was finalized, verified covered rows, gaps and status remain unchanged and the affected/remaining details are marked unavailable.
- **Credentials**: the GitLab token is sent only as the `PRIVATE-TOKEN` header for read requests and never appears in terminal output, diagnostics, coverage gaps or HTML reports. Every nonblank configured token, including one- and two-character values, is matched exactly and case-sensitively without trimming; absent, blank and non-string secrets are ignored. Protected output across terminal streams, transport diagnostics, rejected-configuration diagnostics and HTML report fields uses one deterministic marker policy: `***`, `[REDACTED]`, `REDACTED`, `###`, `HIDDEN`, `MASKED`, `xxxx`, `____`, `%%%%`, then three repetitions of the first usable U+E000-U+F8FF private-use character, checking context so neither a marker nor its joins recreate a protected value. If no marker is safe, unsafe output is withheld rather than replaced with an unchecked default. Terminal streams also block tokens split across writes and stdout/stderr while preserving safe text's channel and unmatched prefixes; a replacement marker for the remainder of a write is chosen against the retained channel and emission-order tails so safe trailing text stays on its channel. Terminal throttle diagnostics prefer a verified alternative description over redaction so the failure reason and latched terminal cause remain meaningful when the token collides with the wording. Direct transport callers use `GitLabTransport.protected_tracebacks()` around calls: any exception escaping the guarded block (including unexpected client or response-decoding failures) is written once to stderr as a credential-safe summary and the process exits with status 1 instead of letting the interpreter render traceback frames, source lines or exception names that may contain the token. The complete stderr payload, including its terminating newline and any join with earlier guarded emissions on that stream from any transport instance in the process, is verified against the token first; an unverifiable payload is withheld.
- **Report refusal**: before staging any report, KUPer verifies the completed HTML source and decoded rendered text/attributes, including required markup and the fixed notice. A remaining or reassembled token is refused without editing mandatory content: the command exits nonzero with credential-free wording when safe wording exists, prints no report path, creates no final or temporary artifact and leaves a pre-existing destination unchanged. Template-read and report-write failures report credential-free wording without chaining raw filesystem or decoding causes into direct-caller tracebacks.

## Technologies
- python

## Setup

1) Generate a Personal GitLab token with read API permissions
2) Set up the environment
    ```
    pip install -r requirements.txt
    cp config.example.yaml config.yaml
    pip install -e .
    ```
3) Edit `config.yaml` and replace the placeholder token with your read-only token. `excludes` (optional) is a list of project paths or namespaces to skip; `author_emails` (optional) lists explicitly confirmed alias emails for authorship.

### Local configuration and privacy

- Without `--config`, KUPer reads `config.yaml` from the current working directory. With `--config PATH`, it reads only that file; a missing or invalid override is an error and never falls back to `config.yaml`.
- The default `config.yaml` is ignored by Git (`.gitignore`); it is never tracked. The tracked `config.example.yaml` uses placeholder values only and stays available to source control — keep it credential-free.
- Protection applies only to the default filename at the repository root. Any file passed with `--config` or saved under another name is not ignored automatically: keep custom config paths outside the repository (for example `~/.config/kuper/config.yaml`), or add your own local ignore rule, and never commit them.
- `excludes` entries are case-sensitive GitLab project or namespace paths, matched exactly or as a slash-delimited descendant: `group/repo` excludes `group/repo` and `group/repo/sub`, but not `group/repo-tools`. Surrounding whitespace and outer slashes are ignored, duplicate entries do not change the scope, and blank or slash-only entries exclude nothing.
- Invalid or unreadable configuration stops the run before any GitLab request or report with a short diagnostic; the diagnostic never repeats file contents, even for malformed YAML or a document whose parse or construction fails through deep nesting.

## Usage

```
kuper --instance https://gitlab.com/ --start-date 2026-04-12 --report
```
required arguments:
```
--instance INSTANCE      GitLab instance URL (e.g., https://gitlab.com)
--start-date YYYY-MM-DD  Start date for commit search (YYYY-MM-DD), at most 32 UTC calendar days before today.
```
optional arguments:
```
--end-date YYYY-MM-DD    End date for commit search (YYYY-MM-DD), inclusive UTC day. Defaults to the run-start cutoff.
--config PATH            Configuration file path. Defaults to config.yaml in the current directory.
--report                 Generate a local HTML report and request optional commit diffs (also written for verified zero-match runs).
```

Exit codes: `0` for a complete report with verified matches or a verified zero-match result; `1` for incomplete coverage or invalid input/output errors. An HTML report path is printed only after the file was written successfully.

## Testing

Default `pytest` runs the offline suite only: `pyproject.toml` deselects `live_e2e_readonly` and `live_e2e` in `addopts`, and the existing offline `e2e` loopback subprocess case remains part of it. Both live groups independently require `KUPER_RUN_LIVE_E2E=1` in the process environment and otherwise skip before reading credentials, starting a child process or making a request.

- `live_e2e_readonly`: one installed-CLI `kuper --report` smoke check with a GET-only child guard. It uses `API_TEST_TOKEN` and optionally `KUPER_E2E_READONLY_DATE` (`YYYY-MM-DD`, default previous UTC day).
- `live_e2e`: six sandbox cases in `mrachuta-public/kuper-e2e` on `https://gitlab.com`. It requires `API_TEST_TOKEN` (primary collection actor), `API_E2E_TEST_SA_TOKEN` (setup/teardown actor), `KUPER_E2E_SANDBOX_PROJECT=mrachuta-public/kuper-e2e`, an independently confirmed `KUPER_E2E_SANDBOX_PROJECT_ID`, `KUPER_E2E_AUTHOR_EMAIL` for the alias case, and operator-managed SSH aliases `kuper-e2e-primary` / `kuper-e2e-setup` with pinned GitLab.com host keys. Writes are confined to run-owned temporary branches and merge requests in that sandbox; teardown closes run-owned MRs and removes run-owned branches.

Live execution is operator-owned after convergence and requires explicit approval; do not run either live group during agent delivery. The operator-only commands, offline verification gates and safety boundaries are documented in [`specs/006-automated-live-e2e/quickstart.md`](specs/006-automated-live-e2e/quickstart.md) and [`specs/006-automated-live-e2e/contracts/live-e2e.md`](specs/006-automated-live-e2e/contracts/live-e2e.md).

## Thanks

To Gemini and Codex for fantastic job over the code.
