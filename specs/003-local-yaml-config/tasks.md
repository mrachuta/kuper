---
description: "Implementation and verification tasks for Local YAML Configuration"
---

# Tasks: Local YAML Configuration

**Input**: `specs/003-local-yaml-config/`

**Prerequisites**: [Plan](plan.md), [specification](spec.md), [research](research.md), [data model](data-model.md), [CLI and configuration contract](contracts/config.md), and [quickstart](quickstart.md).

**Tests**: Required by the constitution and specification. Confirm RED for an observed defect before applying its fix; compatibility tests may already pass and must not be made to fail artificially.

**Organization**: Tasks are grouped by user story. Paths are relative to the repository root. `[P]` identifies tasks that can start together in the named groups below. Dependencies are shown as `After:`.

> **Post-freeze scope change (2026-12-23):** Docker/container distribution was withdrawn from this solution. `.dockerignore` was removed and the Docker build-context gate is retired/not applicable; Docker-related wording in historical task descriptions below is retained as the original execution record and is not an open requirement.

## Phase 1: Setup (Shared Infrastructure)

- [X] T001 Run the offline command in `specs/003-local-yaml-config/quickstart.md` from the checkout root and record commands, counts and any baseline failures in `specs/003-local-yaml-config/verification.md`; compare with the 170-pass planning baseline without reverting or staging existing work.

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T002 Identify the reusable temporary working-directory, fixed-period, and simulated HTTP request-recording fixtures in `tests/e2e/test_trustworthy_reporting_offline.py` and `tests/unit/support.py`; confirm they can exercise the real CLI and loader in `src/kuper/cli.py` with dummy config values and no live service. Keep the existing dependencies and record the chosen fixtures in `specs/003-local-yaml-config/verification.md`. (After: T001)

## Phase 3: User Story 1 - Reuse Local Settings (Priority: P1)

**Goal**: Load the selected private config and fail safely before collection when it cannot be used.

**Independent Test**: Using the Phase 2 fixture setup, run the real CLI with two temporary config files and simulated GitLab, then repeat with invalid inputs; observe chosen authentication and scope or a safe exit with no network or report.

- [X] T003 [P] [US1] Add focused CLI contract regressions in `tests/e2e/test_trustworthy_reporting_offline.py` for missing, unreadable, undecodable, malformed, empty and non-mapping config, missing/blank/non-text token and invalid exclusions. Simulate an unreadable file via a deterministic read error, not permissions alone. Include malformed quoted and multiline dummy values and a non-credential source sentinel; assert exit 1, safe categories, no raw source/traceback, no recorded GitLab calls and no report or success announcement with `--report`. Record the relevant failures against the old loader. (After: T002)
- [X] T004 [US1] Fix safe failures in `src/kuper/gitlab_activity.py`: keep `safe_load`; handle access and decoding errors, and replace parser exception text and guessed-token redaction with a controlled diagnostic (at most numeric position detail). Preserve the model constraints `token`: Required, “Nonblank string. A credential used unchanged by the existing read transport; never a report field.”; `excludes`: Optional, “List of strings; absent or empty means no additional exclusions. Each entry is interpreted as an exclusion path.”; `author_emails`: Optional, “Existing list-of-strings validation and authorship behavior remain unchanged.” In `tests/unit/test_kuper_unit.py`, replace the malformed-config `***` assertion with a safe category and no source snippet assertion; rerun the focused checks through the existing CLI until green. (After: T003)
- [X] T005 [US1] Verify S1.1-S1.4 and SC-001 using `tests/e2e/test_trustworthy_reporting_offline.py`: add passing-path cases with distinct tokens and exclusion lists in the default and override configs, a missing override despite a valid default, and omitted versus empty exclusions with a valid alias. Confirm header, effective scope, unchanged alias attribution, no credential prompt and zero network/report side effects for rejected input. Record the focused test outcomes in `specs/003-local-yaml-config/verification.md`. (After: T004)

**Checkpoint**: A local operator can reuse settings and safely diagnose invalid files offline.

## Phase 4: User Story 2 - Exclude Repositories by Path (Priority: P1)

**Goal**: Exclude listed projects and namespace descendants without affecting similarly named siblings or falsely marking coverage incomplete.

**Independent Test**: Use a valid dummy config and fixed simulated push and merge-request evidence. Compare both reports and the request trace with independently enumerated eligible commits.

- [X] T006 [US2] Add a focused matcher regression in `tests/unit/test_kuper_unit.py` for exact and descendant paths, case-sensitive distinction, similar siblings, padded/repeated paths, and blank or slash-only entries. Require empty normalized entries to be absent from effective scope and show the current slash-only defect before fixing it. (After: T005)
- [X] T007 [US2] Adjust normalization in `src/kuper/gitlab_activity.py` and rerun T006. Preserve model rules: “A case-sensitive GitLab project or namespace path. Strip surrounding whitespace and outer slashes, then discard empty results. Repeated entries do not change the affected scope; keep first-seen ordering if deduplicating the effective list. A normalized entry applies to the identical project path or to a descendant with `/` immediately after the prefix.” Preserve collection guards, existing read limits and coverage outcomes. (After: T006)
- [X] T008 [US2] Verify S2.1-S2.3 and SC-002 in `tests/e2e/test_trustworthy_reporting_offline.py`: use simulated push and merge-request evidence for `team/repo`, `archive/old`, `archive/old/child`, and `team/repo-tools`; compare terminal and HTML scope and rows, confirm intentional exclusions alone are not coverage gaps, and check the recorded calls for no branch-history, merge-request-detail or diff reads once a project is known excluded. Compare the plain and padded/repeated/empty-entry cases; fix only demonstrated wiring or scope gaps in `src/kuper/gitlab_activity.py` or `src/kuper/cli.py` and record results in `specs/003-local-yaml-config/verification.md`. (After: T007)

**Checkpoint**: Both outputs and the request trace honor scope without dropping eligible sibling commits.

## Phase 5: User Story 3 - Keep the Config Private (Priority: P1)

**Goal**: Keep the default private file out of Git; keep credentials out of output and the sample shareable.

**Independent Test**: With dummy configs, check Git ignore behavior, exercise terminal and HTML redaction through simulated success and failures, and walk through initial setup without accessing a live account.

- [X] T009 [P] [US3] Establish the distribution contract before editing `.dockerignore`: verify `.gitignore` and the index using the Git commands in `specs/003-local-yaml-config/quickstart.md`; with an available explicitly local Docker builder, prepare the scratch context described there and run the native context check against the existing rules to show the missing exclusion. Use only a dummy `config.yaml` and the placeholder `config.example.yaml`. If the builder is unavailable, record that blocker and the missing rule; do not claim a native RED run. (After: T002)
- [X] T010 [US3] Add a rule in root `.dockerignore` that excludes `config.yaml` but not `config.example.yaml`; retain the existing working `.gitignore` rule and leave `config.yaml` untracked. Do not add a repository Dockerfile or ignore all YAML files. (After: T009)
- [X] T011 [P] [US3] Update setup and exclusions in `README.md`: explain exact/descendant matching, default filename protection, and how to keep custom `--config` paths out of Git and build contexts. Verify the existing `config.example.yaml` against the data model: “The tracked `config.example.yaml` is a template for the private file and uses placeholder-only values. It remains eligible for both source control and Docker build contexts.” Do not use any live token or inspect a private config. (After: T002)
- [X] T012 [US3] Verify S3.2-S3.3 and the non-disclosure part of SC-003 in `tests/e2e/test_trustworthy_reporting_offline.py`: reuse or extend the offline success and service-error tests with a replayed dummy token, plus the malformed-YAML tests from T003. Verify the token is sent only in the `PRIVATE-TOKEN` header of bounded read requests to the selected host, stdout/stderr and generated HTML do not disclose it, and malformed config includes neither source snippets nor an artifact. Record the checks in `specs/003-local-yaml-config/verification.md`. (After: T008)
- [X] T013 [US3] Verify S3.1 and the distribution part of SC-003 by rerunning the Git checks and performing the local `FROM scratch` copy/export check in `specs/003-local-yaml-config/quickstart.md`. Use a fresh fixture context and export directory, with no pulls, pushes or real credentials. Record the example present and private file absent in `specs/003-local-yaml-config/verification.md`, or leave the Docker gate open and record the exact blocker if no local builder is available. (After: T010, T012)
- [X] T014 [US3] Verify S3.4 and SC-004 in a disposable checkout: follow `README.md` and `config.example.yaml` to create a private config with one dummy token and one exclusion within five minutes; confirm the operator can identify the protected path and explain custom-path precautions. Record elapsed time and findings in `specs/003-local-yaml-config/verification.md`; do not overwrite any existing private file. (After: T011, T013)

**Checkpoint**: The default config stays private and the setup instructions are usable.

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T015 Run the full deterministic suite from `specs/003-local-yaml-config/quickstart.md` and applicable Black, isort, pylint and mypy checks with the settings in `pyproject.toml`; record exact commands, test counts and failures or blockers in `specs/003-local-yaml-config/verification.md`. Do not run credentialed GitLab tests without explicit authorization. (After: T005, T008, T014)
- [X] T016 Review the feature diff and run `git diff --check`; confirm there are no credentials, local YAML configs, generated reports, or unrelated worktree changes in the feature diff. Record final gate status in `specs/003-local-yaml-config/verification.md`, including any unresolved Docker or lint gate. Do not treat static checks as native Docker evidence or claim live validation. (After: T015)

## Dependencies & Execution Order

- Shared setup: `T001 -> T002` before any story work.
- CLI sequence: `US1 -> US2 -> US3 credential acceptance`. US2 uses a valid config from US1; US3's config diagnostics reuse the US1 regression and run after US2 to avoid writing to the same offline test file.
- Distribution and docs: `T002 -> T009 -> T010` and `T002 -> T011`; these can start before CLI changes. US3's final acceptance combines both tracks at `T013 -> T014`. Polish follows story checks; blocked mandatory gates remain open.

### Parallel Opportunities

One safe starting group after T002: T003, T009 and T011. They have no dependencies on each other and use separate write locations (offline CLI test file, Git fixtures, and README respectively).

| Story | Parallel example |
| --- | --- |
| US1 | Start T003 alongside the US3 baseline and README tasks after T002; pair T003 with T004 before starting the next CLI slice. |
| US2 | Keep T006 through T008 sequential; the US3 distribution task T010 can overlap them once T009 finishes. |
| US3 | Start T009 and T011 together; the former uses scratch fixtures while the latter edits documentation. Defer T012 until the CLI test-file edits finish. |

## Implementation Strategy

### MVP First

US1 is the smallest offline demo. The smallest releasable increment includes US2 and US3: configured exclusions must work and the config must be protected by Git and safe diagnostics. Close the offline test, lint and setup walkthrough gates before claiming readiness. No live GitLab action is required.

### Incremental Delivery

Prove safe local file selection first, then verify the exclusion matcher and request boundaries, then combine the distribution and docs work with credential non-disclosure checks. Keep release evidence separate from the task checklist.


## Phase 7: Convergence

- [X] T017 CRITICAL: Prevent configured credential disclosure in startup output and config-validation diagnostics, including tokens colliding with fixed banner or error text; preserve actionable failures, zero GitLab requests and no report, and add real subprocess regression tests per Constitution III and FR-006 (contradicts)


## Phase 8: Convergence

- [X] T018 CRITICAL: Prevent credential disclosure in malformed-config diagnostics for YAML flow mappings, quoted keys, and other representations without relying on incomplete source-pattern guesses; add real subprocess regressions with colliding dummy credentials and verify no network calls or report per Constitution III and FR-006 (contradicts)
- [X] T019 CRITICAL: Preserve an actionable invalid-field diagnostic when a credential collides with diagnostic wording, without disclosing the credential; add a real subprocess regression for invalid exclusions with a colliding token per FR-005 and US1/AC4 (contradicts)


## Phase 9: Convergence

- [X] T020 CRITICAL: Prevent credential disclosure in malformed-config diagnostics when YAML scanning stops before an escaped quoted token key; handle credentials that cannot be reliably extracted and add real subprocess regressions per Constitution III and FR-006 (contradicts)
- [X] T021 CRITICAL: Preserve an actionable invalid-field diagnostic without credential disclosure for short colliding tokens, including token e with invalid excludes; add a real subprocess regression per FR-005 and US1/AC4 (contradicts)


## Phase 10: Convergence

- [X] T022 CRITICAL: Prevent disclosure of every accepted nonblank credential, including one- and two-character tokens, across startup, config diagnostics, service errors, terminal output and HTML reports; preserve actionable failures or fail safely without writing or announcing an unsafe report, and add real subprocess and report-writer regressions with replayed short dummy credentials per Constitution III, Constitution V and FR-006 (contradicts)


## Phase 11: Convergence

- [X] T023 CRITICAL: Prevent accepted credentials that equal or overlap the redaction marker (including *** and shorter asterisk values) from appearing in terminal diagnostics and HTML output; preserve actionable failures or fail safely without writing or announcing an unsafe report, and add real subprocess and report-writer regressions per Constitution III, Constitution V and T022 (contradicts)


## Phase 12: Convergence

- [X] T024 CRITICAL: Prevent configured credentials from appearing across adjacent stdout and stderr writes, including flush, exceptions and stream shutdown, while preserving safe output; add real CLI subprocess regressions that replay split dummy credentials per Constitution III, Constitution V and T022 (contradicts)


## Phase 13: Convergence

- [X] T025 Preserve safe nonmatching credential-prefix text on its original stdout or stderr stream across cross-stream writes, flushes and shutdown while preventing split-credential disclosure; add real subprocess regressions for stream routing and unmatched suffix finalization per T024 and plan: preserve CLI behavior (contradicts)
