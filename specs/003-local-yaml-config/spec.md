# Feature Specification: Local YAML Configuration

**Feature Branch**: `develop` (frozen)

**Created**: 2026-12-23

**Status**: Implemented / frozen

**Input**: Check and update KUPer's local YAML configuration for a GitLab token and repository path exclusions. Keep the private config out of Git source control.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Reuse Local Settings (Priority: P1)

As a KUPer operator, I want to save my read-access token and optional exclusions once so I can reuse them without putting the token on the command line.

**Why this priority**: Routine reporting should not require re-entering credentials or repository choices.

**Independent Test**: Use two local configs with distinct dummy tokens and exclusions against simulated GitLab, then run with and without a file override.

**Acceptance Scenarios**:

1. **Given** a valid `config.yaml` in my working directory, **When** I run KUPer without `--config`, **Then** it authenticates using that file and applies its exclusions without asking me to enter the token.
2. **Given** a default file and a different valid file, **When** I supply the latter with `--config PATH`, **Then** KUPer uses only the chosen file's token and exclusions. If the chosen file is missing, it does not fall back to the default.
3. **Given** an otherwise valid config, **When** `excludes` is omitted or explicitly empty, **Then** neither form removes repositories from the normal reporting scope. Existing valid `author_emails` settings continue to apply.
4. **Given** a missing or unreadable file, invalid YAML, an empty or non-mapping document, a missing, blank or non-text token, or an exclusions value other than a list of text entries, **When** I run KUPer, **Then** it names the problem in a safe diagnostic, exits unsuccessfully before contacting GitLab and neither writes nor announces a report.

---

### User Story 2 - Exclude Repositories by Path (Priority: P1)

As a report operator, I want to omit selected GitLab projects or namespaces without accidentally omitting similarly named projects.

**Why this priority**: The report must reflect the scope I choose without losing eligible work.

**Independent Test**: Run against simulated push and merge-request evidence with known commits in selected paths, their descendants and similarly named siblings.

**Acceptance Scenarios**:

1. **Given** `team/repo` and `archive/old` are excluded, **When** KUPer sees activity for those paths, `archive/old/child`, and `team/repo-tools`, **Then** neither terminal nor requested HTML contains commits from excluded paths, `team/repo-tools` remains eligible, and both outputs agree on the effective exclusions.
2. **Given** a repository is known to be excluded, **When** KUPer encounters it through push or merge-request evidence, **Then** it does not fetch its branch histories, merge-request details or diffs. The intentional exclusion does not by itself make coverage incomplete.
3. **Given** exclusion entries are duplicated or padded with surrounding spaces or slashes, **When** KUPer evaluates scope, **Then** the affected repository set is the same as for the plain path listed once, and similarly named siblings are still eligible. An entry containing only spaces or slashes does not exclude any repository.

---

### User Story 3 - Keep the Config Private (Priority: P1)

As a contributor, I want to keep my local configuration out of source control while retaining a shareable example.

**Why this priority**: The private file contains a reusable credential.

**Independent Test**: Use only dummy values in a disposable copy. Check ordinary Git discovery and output from simulated successful and failing runs.

**Acceptance Scenarios**:

1. **Given** a dummy `config.yaml` in the checkout root and the credential-free `config.example.yaml`, **When** Git considers untracked files, **Then** the private file is untracked and ignored by `.gitignore`, and the sample is not ignored.
2. **Given** a dummy token and a simulated service that repeats it in a result or error message, **When** KUPer runs successfully or fails, **Then** neither terminal output, diagnostics nor generated HTML contains the token; the token is sent only to authenticate read requests to the selected GitLab instance under the existing contract.
3. **Given** malformed YAML with a dummy credential in the offending line, **When** KUPer rejects the file, **Then** the diagnostic identifies invalid YAML without echoing file contents or any part of the credential.
4. **Given** a fresh checkout, **When** an operator follows the setup instructions, **Then** they can create the private file from a placeholder-only sample, add an exclusion, and identify which filenames are protected and what precautions apply to a custom path.

### Edge Cases

- An explicit file override is authoritative even when invalid or missing; the default is not a fallback.
- Exclusions are deliberate scope boundaries, not coverage failures; similarly named siblings are not excluded by prefix alone.
- Ignore rules do not protect arbitrary filenames supplied through `--config` or remove a file already tracked or a credential already disclosed.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: KUPer MUST read the operator's local YAML from `config.yaml` in the current working directory by default and use only the selected file when `--config PATH` is supplied. The file MUST provide a nonblank text `token`, used for read authentication to the selected GitLab instance without requiring a token argument or prompt.
- **FR-002**: The file MUST support optional `excludes` as a list of text repository or namespace paths. Omitted and empty lists MUST leave the default scope unchanged. Existing valid `author_emails` settings MUST remain supported.
- **FR-003**: KUPer MUST exclude exact GitLab paths and their slash-delimited descendants, not similarly named siblings. Surrounding whitespace and outer slashes MUST NOT affect matching, duplicate entries MUST NOT change the affected scope, and empty or slash-only entries MUST NOT exclude any repository.
- **FR-004**: KUPer MUST apply the existing exclusion and request-boundary contract across discovery routes, show the effective exclusions consistently in terminal and requested HTML output, and not treat intentional exclusions as gaps.
- **FR-005**: Missing, unreadable or malformed configuration, invalid document shape, and invalid `token` or `excludes` values MUST result in an actionable diagnostic and an unsuccessful exit before any GitLab request. KUPer MUST NOT write or announce a report for these attempts.
- **FR-006**: KUPer MUST NOT disclose the configured credential in terminal output, diagnostics or report artifacts. A configuration parse failure MUST NOT display snippets from the private file, even if its credential cannot be parsed.
- **FR-007**: The checkout's `.gitignore` MUST exclude the default private `config.yaml` at the repository root without excluding `config.example.yaml`, and the default private file MUST NOT be tracked.
- **FR-008**: KUPer MUST keep the shareable sample credential-free (placeholder only) and document setup, path matching, and the operator's responsibility to keep any custom config filename outside source control. The instructions MUST NOT ask for a real credential in a shared file, command line or example.

### Key Entities *(include if feature involves data)*

- **Private configuration**: A local YAML file holding the GitLab token and optional scope preferences.
- **Exclusion path**: A GitLab project or namespace path that defines which repositories to omit.
- **Example configuration**: A shareable setup template containing placeholder values, never a live credential.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In all valid acceptance runs, the chosen settings determine authentication and exclusions without a command-line credential or a prompt. In every invalid configuration case, collection makes zero GitLab requests and produces no report.
- **SC-002**: Across representative simulated reports, zero excluded commits appear, all independently verified eligible commits from similarly named siblings remain eligible, and zero branch-history, merge-request-detail or diff reads target projects already known to be excluded.
- **SC-003**: The source-control distribution check excludes the default private file while leaving the sample available. Across success, service-error and malformed-config cases, there are zero credential disclosures in terminal output, diagnostics or reports.
- **SC-004**: In an offline first-use walkthrough, an operator following the instructions can prepare a private config with a dummy token and one exclusion within five minutes and correctly identify where custom config files may be stored safely.

## Assumptions

- The [trustworthy reporting contract](../001-trustworthy-commit-reporting/contracts/cli.md), its [exclusion rules](../001-trustworthy-commit-reporting/spec.md#functional-requirements), and the [HTML report contract](../002-html-commit-report/contracts/cli.md) already cover local config, report scope, credential handling, coverage outcomes and request limits. This feature preserves those guarantees and makes config privacy, safe config failure and distribution checks explicit.
- The current CLI and sample already support `config.yaml`, `--config`, `token`, `excludes` and `author_emails`. Git already ignores the default file; the feature preserves that protection.
- The operator supplies a read-capable GitLab token and edits the file locally. Automated token creation or rotation, protection for arbitrary custom filenames, secret-history remediation, and container build or deployment workflows are out of scope.
