# Feature Specification: Redesigned Commit Report Template

**Feature Branch**: `008-report-template-redesign`

**Created**: 2026-12-25

**Status**: Draft

**Input**: User description: "New KUPer HTML report template (--report) that redesigns the existing report layout while preserving the offline contract, secret redaction, native <details>, and exit codes. Requirements: (1) report header with the unchanged verbatim Polish notice stating the report forms a whole together with the author's note — placed directly below the title, prominently styled and visible without expanding; (2) header shows the account/author, the period in ISO format (e.g. 2026-03-16 – 2026-04-15), and the exact generation timestamp in UTC (date and time, e.g. 2026-12-25 18:45 UTC); (3) all report UI chrome (labels, buttons, status) stays in English as today — only the notice remains Polish; (4) coverage status always visible in the header, coverage gaps shown only when the report is incomplete as a prominent alert; (5) remove the Scope section (excludes, projects, branches, author list) and any "cut-off" / "run-start cutoff" wording; (6) move the exact UTC period (including the omitted --end-date semantics, worded without "cut-off") into a discreet technical footer together with the GitLab instance and author account in small print; (7) preserve per-commit expand/collapse and Expand all / Collapse all controls (offline, keyboard and pointer), details collapsed by default; (8) preserve grouping by repository, commit links, date, short SHA, branch, subject, and diff availability state. Reference mockup: /opt/data/cache/scratch/kuper_report_design.html (the mockup shows Polish UI and dd.mm.yyyy dates; decisions in points 2–3 take precedence). Spec 002 is frozen; the new spec must supersede conflicting requirements (FR-004/005/006) and flag the README update."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Identify the report and its companion note at a glance (Priority: P1)

As a report reviewer, I want the report header to state who the report concerns, what dates it covers, when it was created, and — in the unchanged Polish notice — that this report counts only together with the author's note, so the document cannot be read or filed as a standalone statement.

**Why this priority**: The notice carries legal and compensation meaning; burying it or altering it would make the report misleading.

**Independent Test**: Generate reports for explicit and omitted end dates, open them without expanding anything, and compare the rendered notice character-for-character against the supplied Polish text while checking the header fields.

**Acceptance Scenarios**:

1. **Given** any generated report, **When** the reviewer opens it without expanding any section, **Then** the exact Polish notice from FR-002 appears directly below the report title, prominently distinguished from body text, and is identical character-for-character to the supplied text.
2. **Given** a report for an explicit period with an end date, **When** the header is read, **Then** it shows the account being reported, the period as ISO dates (`YYYY-MM-DD – YYYY-MM-DD`), the exact UTC generation timestamp as date and time (`YYYY-MM-DD HH:MM UTC`), and the coverage status.
3. **Given** a report generated from a run without an explicit end date, **When** the header and technical footer are read, **Then** the header shows the ISO start date and the effective inclusive end date, the footer shows the exact UTC start moment and the exact UTC end moment or run-start boundary, and the generation timestamp remains a separate value that can differ across UTC midnight.
4. **Given** a report whose UI chrome is inspected, **When** all visible labels, buttons and statuses are read, **Then** they are in English apart from the Polish notice, which is the only Polish text.

---

### User Story 2 - See coverage status immediately and gaps only when relevant (Priority: P1)

As a report reviewer, I want the coverage status always visible in the header and known coverage gaps called out prominently only when the report is incomplete, so a verified report is not cluttered and an incomplete report cannot be mistaken for a complete one.

**Why this priority**: Trustworthy reporting requires distinguishing complete, incomplete and verified zero-match outcomes at a glance, and incomplete runs must fail.

**Independent Test**: Generate a complete report, an incomplete report with gaps and commits, an incomplete report with no commits, and a verified zero-match report; inspect header status, alert placement, zero-match wording and process exit status.

**Acceptance Scenarios**:

1. **Given** a complete report, **When** the header is read, **Then** the coverage status is visible in the header and no coverage-gap alert or gap listing is shown anywhere.
2. **Given** an incomplete report, **When** the report is opened, **Then** the header shows the incomplete coverage status, a prominent alert listing the known gaps appears near the header, and the run still exits unsuccessfully.
3. **Given** a verified run with no qualifying commits, **When** the report is opened, **Then** it displays `No qualifying commits found within the verified scope.`, distinguishes itself from an incomplete report, and shows no detail controls.

---

### User Story 3 - Scan commits and expand only what needs inspection (Priority: P2)

As a report reviewer, I want commits grouped by repository with their key identity visible and details collapsed until I open them, individually or all at once, so I can scan a report quickly and inspect diffs on demand offline.

**Why this priority**: The report remains a technical listing of commits; readability and per-entry detail control are the daily use case.

**Independent Test**: Open a locally saved report with several commits from multiple repositories, toggle one entry and then all entries using keyboard and pointer, and confirm grouping, metadata and diff availability states stay intact without network access.

**Acceptance Scenarios**:

1. **Given** a report with commits across repositories, **When** it is opened, **Then** commits are grouped by repository and each entry visibly preserves its subject with source link, reporting date, short identifier, branch, and optional-diff availability state.
2. **Given** any report with entries, **When** it is first opened, **Then** every entry's details start collapsed while the header, notice and all entry summaries remain visible.
3. **Given** any entry, **When** the reviewer activates its expand/collapse control by pointer or keyboard, **Then** only that entry's details toggle.
4. **Given** a report with entries, **When** the reviewer activates `Expand all` and then `Collapse all` by pointer or keyboard, **Then** every entry opens and then closes respectively, and no entry summary is hidden.
5. **Given** an entry whose optional diff was unavailable or not requested, **When** its details are expanded, **Then** the details state that condition instead of omitting the entry or changing coverage status.

---

### User Story 4 - Keep scope noise out and technical particulars discreet (Priority: P3)

As a report reviewer, I want the report body to omit exclusion/scope listings and cutoff jargon, with exact UTC period, instance and account relegated to a small technical footer, so the document reads cleanly while remaining traceable.

**Why this priority**: Cleanup improves readability and removes details the reviewer neither needs nor wants prominent, without losing audit-relevant facts.

**Independent Test**: Open generated reports with configured excludes and with both explicit and omitted end dates; confirm the Scope section and its values are absent from the report, no `cut-off`/`cutoff` wording appears, and the footer carries the exact UTC period, GitLab instance and account in small print.

**Acceptance Scenarios**:

1. **Given** a run with configured `excludes` and multiple projects or branches, **When** the report is inspected in full rendered text, **Then** the Scope section and any listing of excludes, projects, branches or author aliases are absent.
2. **Given** any generated report, **When** all rendered and source text is searched, **Then** the wording `cut-off` and `cutoff` does not appear.
3. **Given** a report with an explicit end date, **When** the technical footer is read, **Then** it displays the exact UTC period as start and end boundary, the GitLab instance and the author account in visually muted small print.
4. **Given** a report from a run without `--end-date`, **When** the technical footer is read, **Then** it identifies the exact UTC start moment and the actual UTC run-start end boundary without using the term `cut-off`, while remaining distinct from the generation timestamp.

---

### Edge Cases

- A report generated after UTC midnight following an omitted-end run shows a generation date one day later than the effective end boundary; both values remain separately visible and correct.
- A report for a same-day period shows the same ISO date on both sides of the header range and a valid exact UTC interval in the footer.
- A report with zero entries has no expand/collapse controls; verified zero-match and incomplete-no-entries remain distinguishable.
- Distinct commits sharing the same short identifier remain separate entries with their own summaries and links.
- Commit subjects, branches and diff text containing Polish characters or markup-like text render as literal text; credentials never appear in the report or diagnostics.
- Incomplete runs with some verified entries still show those entries alongside the alert and exit unsuccessfully.
- Long repository paths and long branch names wrap without hiding commit metadata.
- A report containing no optional-diff detail available (all unavailable or not requested) still preserves each entry and its per-entry availability state.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: KUPer MUST continue to write the local HTML report only when `--report` is supplied and a coverage result exists, announce the path only after a successful write, and preserve all existing exit-code behavior for complete, incomplete and invalid runs.
- **FR-002**: The report header MUST display the following text verbatim directly below the report title, prominently distinguished from ordinary body text, visible without expanding any section and not collapsible:

  > Niniejszy raport ma charakter zestawienia technicznego i może obejmować commity dodatkowe (kontekstowe, porządkowe lub inne niż działalność twórcza). Wykaz commitów zakwalifikowanych jako praca twórcza określa powiązana notatka autora w systemie raportowania — wyłącznie oba dokumenty łącznie (wraz z właściwą akceptacją/ewidencją wg umowy lub regulaminu) stanowią podstawę do dokumentowania honorarium autorskiego.

- **FR-003**: The report header MUST show the reported account, the period as ISO dates (`YYYY-MM-DD – YYYY-MM-DD`; using the effective inclusive end date when `--end-date` was omitted), the exact UTC generation timestamp as date and time (`YYYY-MM-DD HH:MM UTC`), and the coverage status.
- **FR-004**: All report interface text — title chrome, labels, buttons, status wording and error/zero-match messages — MUST remain in English as in the existing report; the Polish notice in FR-002 MUST be the only Polish text.
- **FR-005**: The coverage status MUST always be visible in the header. Known coverage gaps MUST be listed only when coverage is incomplete, where they MUST appear as a prominent alert near the header; a complete report MUST NOT show a gaps listing. A verified zero-match report MUST retain the wording `No qualifying commits found within the verified scope.` and remain distinguishable from incomplete coverage.
- **FR-006**: The report MUST NOT contain the former Scope section or list configured excludes, projects, branches or author aliases in its body. The GitLab instance and reported account MUST instead appear in the technical footer in visually muted small print.
- **FR-007**: The report MUST NOT contain the wording `cut-off` or `cutoff` anywhere, including labels and explanatory text, in any coverage state.
- **FR-008**: A discreet technical footer MUST show the exact UTC reporting period at precise boundary moments (start time and end boundary; when `--end-date` is omitted, the actual UTC run-start boundary), worded without `cut-off`, with the run-start boundary remaining a value independent from the generation timestamp.
- **FR-009**: Commits MUST remain grouped by repository, and each entry MUST preserve the subject with source link, reporting date, short identifier, branch, and optional-diff availability state (available, unavailable or not requested) as in the existing report.
- **FR-010**: Commit details MUST start collapsed on first open. The report MUST provide, offline and by keyboard as well as pointer, a per-entry expand/collapse control and `Expand all` and `Collapse all` controls that affect all entries; the header, notice, summaries and footer MUST remain visible regardless of detail state.
- **FR-011**: A report with zero entries MUST NOT present detail controls; verified-empty and incomplete outcomes MUST stay distinguishable.
- **FR-012**: The report MUST remain a single self-contained local HTML document with no external assets required to render or toggle, and MUST render collected content as literal text while applying the existing secret-redaction and report-refusal contract without exposing credentials.
- **FR-013**: Report output MUST remain deterministic in structure across runs: one entry per distinct collected commit, no added or omitted entries, and the same coverage status, effective period and diff availability states as the run's result.
- **FR-014**: The README section describing the HTML report artifact MUST be updated to describe this redesigned layout (header contents, technical footer, absence of the Scope section and cutoff wording) instead of the superseded layout.

### Key Entities *(include if feature involves data)*

- **Report header**: Top section containing the report title, the verbatim Polish notice, the reported account, the ISO period dates, the UTC generation timestamp, and the always-visible coverage status.
- **Coverage alert**: Prominent, conditionally displayed block near the header listing known coverage gaps when and only when coverage is incomplete.
- **Commit entry**: One distinct collected commit with repository grouping, visible identity summary and source link, optional-diff availability state, and initially collapsed details toggled individually or in bulk.
- **Technical footer**: Visually muted small-print block holding the exact UTC period boundaries, the GitLab instance and the reported account.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In 100% of generated acceptance reports, the rendered notice matches the FR-002 text character-for-character, appears directly below the report title, and is readable without expanding any section.
- **SC-002**: In 100% of reports, the header shows the account, ISO period dates, UTC generation date and time, and coverage status; reports with explicit and omitted end dates both present correct values, including across UTC midnight.
- **SC-003**: In 100% of reports, no Scope section or scope listing appears, and no report text contains `cut-off` or `cutoff`; in 100% of reports the technical footer shows the exact UTC period, instance and account in muted small print.
- **SC-004**: In 100% of reports, coverage status is in the header; incomplete reports show a prominent gaps alert and fail with a nonzero exit status, while complete reports show no gaps listing and verified zero-match reports show the fixed zero-match wording without detail controls.
- **SC-005**: In offline browser review, a reviewer can identify the notice, account, period, generation timestamp and status without expanding anything, and can expand and collapse a selected entry, then all entries, using only keyboard or only pointer in no more than two control activations per action.
- **SC-006**: Across representative runs, the report lists exactly the distinct commits of that run with unchanged subjects, links, dates, short identifiers, branches and diff availability states, and no credential appears anywhere.

## Assumptions

- This feature extends the HTML report contract of `specs/002-html-commit-report/spec.md` and `specs/001-trustworthy-commit-reporting/spec.md`. All guarantees not explicitly changed here — report creation conditions, filename convention, offline self-containment, literal-text escaping, secret redaction and refusal, coverage collection rules, request limits and exit codes — remain in force.
- This specification supersedes conflicting parts of spec 002: it supersedes FR-003's requirement that the report display scope details (scope values are no longer listed in the report; coverage status/period/row parity with the terminal remains), FR-004 (header period ISO dates plus UTC generation date and time; exact boundary moments move to the footer), FR-005's positioning (notice stays verbatim and becomes a prominent header block directly below the title), and FR-006's control labeling if needed to keep English chrome while adding the same per-entry and all-entry behavior. Spec 002's Key Entities are updated accordingly: "scope" is no longer a displayed report element.
- The Polish notice is legally meaningful supplied text and must never be reworded, translated, shortened or reformatted; only its presentation and placement change.
- The reference mockup at `/opt/data/cache/scratch/kuper_report_design.html` conveys visual intent only; its Polish interface chrome and `dd.mm.yyyy` header dates are rejected in favour of English chrome and ISO header dates, as recorded in the feature input.
- "Exact generation timestamp" means UTC date and time to at least minute precision (`YYYY-MM-DD HH:MM UTC`); whether seconds are also shown in the footer is left to implementation but must not contradict FR-003's header format.
- Header period dates use the effective inclusive end date: when `--end-date` is omitted, the header shows the UTC calendar date of the run-start boundary as the end date, while the footer preserves the exact UTC moment and its independence from the generation timestamp.
- The author's companion note, its linkage in the reporting system, approvals, recordkeeping and compensation decisions remain outside KUPer's scope; the report only displays the notice.
- The technical footer is visually secondary (smaller, muted text) and may also carry the global optional-details summary, but it must never outrank the header or reintroduce excluded scope lists.
