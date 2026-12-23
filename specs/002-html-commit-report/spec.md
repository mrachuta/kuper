# Feature Specification: HTML Commit Report

**Feature Branch**: `develop` (frozen)

**Created**: 2026-12-23

**Status**: Implemented / frozen

**Input**: Generate a local HTML report when KUPer is run with `--report`. Include all commits collected by that run, expand/collapse controls, the reporting period, the generation date, and the revised Polish notice at the top.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Generate a report of collected commits (Priority: P1)

As a KUPer operator, I want a local report of every commit KUPer collected for the run, so I can review the same result outside the terminal.

**Why this priority**: The report is useful only if it represents the actual collection result and its limitations.

**Independent Test**: Run KUPer against simulated data with known commit results, with and without `--report`, and compare the reported entries and coverage against the expected result.

**Acceptance Scenarios**:

1. **Given** a completed collection with commits from multiple repositories, **When** I run KUPer with `--report`, **Then** it writes a local HTML report, prints its path, and lists exactly the same distinct commits as the terminal output from that run.
2. **Given** a verified collection with no matches, **When** I run with `--report`, **Then** the report is written and explicitly states that no qualifying commits were found within the verified scope.
3. **Given** incomplete coverage and a collection result with some verified commits or none, **When** I run with `--report`, **Then** the report lists the verified entries, if any, visibly identifies the incomplete status and known gaps, never claims a verified zero-match result, and the command exits unsuccessfully.
4. **Given** an otherwise successful run without `--report`, **When** the command ends, **Then** it does not create an HTML report or request optional diffs for it, and terminal reporting remains available.
5. **Given** the report cannot be saved, **When** I run with `--report`, **Then** the command exits unsuccessfully, explains the failure, and does not announce a successfully written report.
6. **Given** invalid input or a fatal collection failure before a coverage result exists, **When** I run with `--report`, **Then** the command fails without producing a report or claiming a verified zero-match result.
7. **Given** two distinct commits share a short identifier and one was collected from multiple places, **When** I generate the report, **Then** both distinct entries are visible once each, with their own summaries and source links.
8. **Given** collected content includes Polish characters and markup-like text and the run uses a dummy credential, **When** I generate and open the report, **Then** that content displays as literal text and the credential does not appear in the report or diagnostics.

---

### User Story 2 - Understand the report at a glance (Priority: P1)

As a report reviewer, I want to see the notice, the reporting period, and the date the document was generated before reading the commits, so I understand what the document covers and what it does not establish.

**Why this priority**: The report must not be mistaken for the author's qualification of creative work or for evidence sufficient on its own to document compensation.

**Independent Test**: Open reports made for explicit and implicit end dates, including a verified empty report, and inspect the header without looking at the terminal.

**Acceptance Scenarios**:

1. **Given** any generated report, **When** I open it, **Then** the exact Polish notice in FR-005 is visible directly below the title and is not collapsible.
2. **Given** a report generated after the reporting period ended, **When** I read the header, **Then** I can identify the period and a separately labeled generation date that matches the actual UTC date the report was created.
3. **Given** a run without an explicit end date, **When** I read the header, **Then** I can identify the run-start cutoff in UTC rather than infer an end-of-day cutoff from the generation date.

---

### User Story 3 - Expand and collapse commit details (Priority: P2)

As a report reviewer, I want to show or hide commit details without losing the list of commits, so I can scan the report and inspect individual entries as needed.

**Why this priority**: Keeping summaries visible makes longer reports easier to read without hiding which commits were collected.

**Independent Test**: Open a report locally in a browser with several commits and use the individual and all-entry controls without network access.

**Acceptance Scenarios**:

1. **Given** a report with multiple commits, **When** I open it and toggle one entry by keyboard or pointer, **Then** details start collapsed, only that entry changes state, and all commit summaries remain visible.
2. **Given** a mixture of expanded and collapsed details, **When** I select Expand all and then Collapse all, **Then** each action applies to every entry, while the header and commit summaries remain visible.
3. **Given** an optional diff could not be retrieved, **When** I expand the affected entry, **Then** the details explain that the diff is unavailable, the commit remains listed, and the coverage status is unchanged by that failure alone.

### Edge Cases

- A report with no commit entries has no actionable detail controls. Verified zero matches and incomplete collection with no verified entries remain distinguishable.
- Two distinct commits with the same displayed short identifier remain separate entries; duplicate occurrences already removed by KUPer are not reintroduced.
- Commit messages and details containing non-ASCII characters or markup-like text stay readable as literal text. Access credentials are never included in the report or diagnostics.
- If a run crosses UTC midnight, the generation date can differ from the date of the effective cutoff. These fields retain their independent meanings.
- Invalid input or a fatal collection failure before KUPer can produce a coverage result is not a verified empty run; the command fails without producing a report for that attempt.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: KUPer MUST write a local HTML report and print its path only after a successful write when `--report` is supplied and the collection produces a coverage result. Without the flag it MUST preserve terminal-only behavior and MUST NOT request optional report diffs.
- **FR-002**: The report MUST contain one visible summary per distinct commit in the run's collected result, and no other entries. It MUST preserve the repository, reporting date, displayed identifier, branch, subject, and source link shown for that commit, including separately listed commits whose displayed short identifiers match.
- **FR-003**: The report MUST agree with the terminal on effective period, scope and coverage status. It MUST explicitly distinguish a verified zero-match result from incomplete coverage, show known coverage gaps, and retain the unsuccessful exit status for incomplete coverage even if the file is written.
- **FR-004**: The header MUST show the effective reporting period and a separate, labeled UTC calendar date for report generation. The period MUST identify the start and inclusive end date in UTC when supplied or the actual UTC run-start cutoff when the end date is omitted.
- **FR-005**: The report MUST display the following text verbatim directly below the title, visible without expanding any section. The report MUST NOT classify individual commits as creative work or substitute for the author's reporting note.

  > Niniejszy raport ma charakter zestawienia technicznego i może obejmować commity dodatkowe (kontekstowe, porządkowe lub inne niż działalność twórcza). Wykaz commitów zakwalifikowanych jako praca twórcza określa powiązana notatka autora w systemie raportowania — wyłącznie oba dokumenty łącznie (wraz z właściwą akceptacją/ewidencją wg umowy lub regulaminu) stanowią podstawę do dokumentowania honorarium autorskiego.

- **FR-006**: Commit details MUST start collapsed. The reviewer MUST be able to expand and collapse one entry or all entries by keyboard or pointer in a locally opened report without network access. The notice, header and commit summaries MUST remain visible regardless of detail state. If there are no entries, detail controls MUST be absent or disabled.
- **FR-007**: If optional detail is unavailable, the report MUST identify it as unavailable for the affected entry rather than omit the commit or change the coverage status. Report generation MUST NOT broaden commit collection or bypass existing request limits.
- **FR-008**: KUPer MUST report a local write failure as unsuccessful without announcing a successfully written path. Invalid input or fatal collection failures without a coverage result MUST fail without generating a report for that attempt.
- **FR-009**: KUPer MUST display collected messages and details as literal text and MUST NOT expose access credentials in the report or diagnostics.

### Key Entities *(include if feature involves data)*

- **HTML report**: A local document for one KUPer run, with the Polish notice, effective period, UTC generation date, scope, coverage status, known gaps, and zero or more commit entries.
- **Commit entry**: A distinct collected commit with a visible summary and collapsible details, including the optional diff or its availability status.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Across representative successful and incomplete runs with a collection result, the report shows 100% of the commits in that run's result, with zero missing, extra, or duplicate entries. Each verified empty and incomplete case is correctly labeled.
- **SC-002**: In 100% of generated acceptance reports, including verified empty reports and a run that crosses midnight, the visible notice matches the supplied Polish text exactly and the displayed period and generation date match their independent expected values.
- **SC-003**: In an offline browser review, a reviewer identifies the period, generation date, and purpose of the notice on the first attempt without terminal output, then successfully opens a selected entry and collapses all details in no more than two control activations.
- **SC-004**: In every flag-omitted, invalid-input, fatal-collection and unwritable-destination acceptance case, no new report is announced as successfully written; flag-omitted runs make zero optional diff requests.

## Assumptions

- This feature extends `001-trustworthy-commit-reporting`. "All commits" means every distinct commit in the current run's result under that existing collection contract, not all commits on the GitLab instance or all commits qualifying as creative work.
- `--report` requests a document even for verified zero matches. The existing reporting contract does not require an empty artifact; this feature adds that requirement without changing the coverage rules.
- The current CLI already offers `--report` and the packaged report already displays the period and all-entry controls. The baseline does not display a labeled generation date, the revised Polish notice, or a verified-empty artifact. Preserve the existing local workflow and use its current report location and naming convention.
- Only the notice is required in Polish. The author's note, its linkage in the reporting system, approvals, recordkeeping, and compensation decisions are outside KUPer's scope. Report display and toggles work locally; opening a source link may require network access and existing permissions.
