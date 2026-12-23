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
- [Thanks](#thanks)

## General info
KUPer collects a developer's verified GitLab commit contributions for a reporting period using only read-only GitLab API calls. It discovers repositories and branches from the authenticated developer's Activity push events, verifies the commits each observed push added, and reports each full commit identifier once per report.

## What a report covers

- **Scope**: one GitLab instance and one authenticated developer account. The authenticated account's primary email is used for authorship, plus any explicitly confirmed aliases listed under `author_emails` in the local YAML config. Configured `excludes` match whole project paths or namespace descendants (a path such as `group/repo` also excludes `group/repo/sub`, but not a similarly named sibling).
- **Reporting dates**: a commit row uses the timestamp of the earliest qualifying observed in-period push from the developer's Activity timeline, in UTC. It does not use the commit author date, committer date, merge request timestamps or current branch membership. A commit authored earlier can qualify when it was pushed in the period; a commit merely present in branch history does not qualify without verified push evidence. No history is persisted between runs, so a qualifying re-push may appear in a later report as well, but the same full commit identifier appears at most once in any one report (including across projects and forks). Distinct full identifiers that share a short display identifier remain separate rows.
- **Push evidence**: each ordinary push range is verified from the GitLab commits API using the direct revision range `before..after` (commits reachable from the new tip and not the previous tip), including rewritten or divergent histories. Merge-request membership alone is never accepted as proof that a commit belonged to an observed push; if a base is missing, comparison evidence fails, or the deployed API does not support direct revision ranges, the affected scope is reported as an incomplete coverage gap instead of falling back to a broad scan or diff-producing repository comparison. Generated merge and squash results are classified with commit-scoped merge-request evidence across every page, regardless of when the merge request was last updated; every associated merge request must expose explicit `merge_commit_sha`/`squash_commit_sha` fields (null or a full SHA) or coverage is reported incomplete. Multi-parent merge commits are excluded from verified parent evidence even without an associated merge request, and missing/invalid parent or classification evidence is reported as a gap rather than counted. Branch deletions are treated as adding no commits only when the event metadata consistently confirms a deletion (deletion action/name, no after commit, zero commit count, and a full previous tip); contradictory or insufficient deletion metadata is reported as a scoped coverage gap.
- **Period**: explicit dates form the half-open UTC interval `[start midnight, day after end midnight)`; a same-day range is valid. Omitted `--end-date` uses the run's start time as the cutoff. The start date must be no more than 32 UTC calendar days before today; older or reversed/invalid ranges are rejected before any GitLab request.
- **Incomplete coverage**: if required evidence cannot be verified (missing push metadata, unverifiable push range, unavailable direct-range evidence, malformed range entries or commit identifiers, unavailable classification, pagination failure, missing project metadata), KUPer reports `Coverage status: incomplete`, lists the affected gaps, exits with code 1 and never presents the run as a verified zero-match report. Verified rows may still be shown, and an HTML report produced for the same run carries the same status, period, scope (including all accepted author identities) and row set.
- **Optional details**: `--report` writes local HTML and requests diffs only after commit coverage has been determined. Without `--report`, no diff requests are made, and push-range evidence is read from paginated commit lists rather than diff-producing comparisons. Optional diffs never change the commit set or coverage status; the output distinguishes not-requested details from requested-but-unavailable details.
- **HTML report artifact**: with `--report`, KUPer writes a UTF-8 HTML file in the current directory using the existing `commit_report_<safe_username>_<timestamp>.html` naming convention for every returned coverage result, including a verified zero-match result (`No qualifying commits found within the verified scope.`). The report lists only the distinct commits collected for that run and carries the same coverage status, known gaps, scope and effective UTC period as the terminal; it does not imply broader commit coverage or classify commits as creative work. Directly under the title is the fixed Polish notice, and the header shows a separately labeled `Generated (UTC)` date for the report write, which can differ from an omitted-end run-start cutoff across UTC midnight. The file opens offline without external assets; commit details start collapsed with native disclosures and local Expand all/Collapse all controls for keyboard and pointer use, and reports with zero entries have no detail controls. Optional diff text appears only inside collapsed details, while unavailable and omitted states remain distinguishable. An incomplete run still exits with code 1 even when its report is written.
- **Load limit**: all reads for a run (profile lookup, Activity pages, project metadata, direct push ranges, commit classification, retries and optional diffs) share one rolling ceiling of at most 3 request starts in any one-second window. Redirects are not followed, pagination only follows same-origin next links, retry timing honors GitLab's `Retry-After` at most once when it can be honored, and collection stops rather than exceeding the limit or scanning undiscovered repositories/branches. After a terminal throttle (a second throttle, a missing/invalid delay, or a delay beyond the honored bound) during required collection, KUPer issues no further GitLab requests for the run, preserves already verified rows and reports the coverage gap; if the throttle occurs only during optional diff retrieval, verified commit coverage remains complete and the affected details are marked unavailable.
- **Credentials**: the GitLab token is sent only as the `PRIVATE-TOKEN` header for read requests and never appears in terminal output, diagnostics, coverage gaps or HTML reports.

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
- Invalid or unreadable configuration stops the run before any GitLab request or report with a short diagnostic; the diagnostic never repeats file contents, even for malformed YAML.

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

## Thanks

To Gemini and Codex for fantastic job over the code.
