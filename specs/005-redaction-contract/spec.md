# Feature Specification: Credential Redaction Contract

**Feature Branch**: Unassigned

**Created**: 2026-12-23

**Status**: Draft

**Input**: Formalize KUPer's credential redaction across terminal output, GitLab diagnostics, malformed local YAML configuration, and HTML reports. Require offline regression coverage for remaining redaction and collision-fallback branches while preserving features 001-004.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Read terminal output without exposing a credential (Priority: P1)

As a KUPer operator, I want to read and share normal output and failure diagnostics without revealing my GitLab token, even when output is split across writes or a replacement collides with it.

**Why this priority**: Both terminal channels can reach logs or support transcripts, including during startup and failure.

**Independent Test**: Use synthetic tokens, captured output streams, and an offline subprocess with simulated collection and transport failures.

**Acceptance Scenarios**:

1. **S1.1** Given absent, empty, whitespace-only, and non-string secret inputs, when text is passed through redaction, then it is unchanged, no marker is inserted, and the secret is not coerced to text. With no redactable secret, terminal stream wrapping leaves both original streams in place. With a valid secret that is absent from input text, the text is unchanged.
2. **S1.2** Given startup, normal output, and simulated service, transport, or unexpected failure diagnostics containing a synthetic token, when emitted, then full occurrences are absent, safe surrounding text remains, and the original outcome and exit status are retained. This includes repeated occurrences, one- and two-character tokens, a text-valued exit, and status or failure wording that collides with the token.
3. **S1.3** Given a token overlapping `***`, another named marker, or surrounding text at a replacement boundary, when a replacement is needed, then the first eligible marker that keeps the completed output free of the token is used consistently. When the named choices collide, the first usable private-use marker is used; a private-use character already in a protected value is skipped. When no safe marker remains, the unsafe output is omitted rather than printed or replaced with an unchecked default. With a nonblank token that includes surrounding whitespace, the exact value is redacted but the same letters without that whitespace, or with a different case, are not treated as that credential.
4. **S1.4** Given a token split over two or more writes, when chunks arrive on one channel or across both channels in either order, then no full token is disclosed in either channel or in the emission sequence. This includes a split spanning more than two alternating writes, overlapping matches, and a completion followed by more text or another token in the same write. Safe text stays on its original channel and accepted text writes report the original input length.
5. **S1.5** Given a proper token prefix at the end of one channel, when unrelated text is written on the other channel and the first channel later receives the rest, then the unrelated text stays on its own channel and the completion is redacted. If no completion ever arrives, the unmatched text is delivered exactly once on its original channel without a spurious marker.
6. **S1.6** Given output delivered via `writelines` with empty and nonempty items, and a flush between chunks of a credential, when captured, then items behave as individual writes without added separators, empty writes add nothing and report zero, and flush delivers safe text without losing the state needed to redact a later completion. Close and exit leave no pending text lost or duplicated, restore the original process streams on context exit, and do not let closing one channel expose a later completion on the other. A close is forwarded when supported; absence of close support does not itself fail.
7. **S1.7** Given a non-string write, when sent to the protected stream, then the original object is forwarded unchanged and the underlying return value or type error is preserved without the wrapper rendering the object. An underlying rejection does not discard tracking for a later valid text write.

### User Story 2 - Diagnose a rejected configuration safely (Priority: P1)

As a KUPer operator, I want a useful configuration error without exposing any token spelling, even if the configuration cannot be parsed.

**Why this priority**: Configuration fails before normal terminal redaction has the validated token.

**Independent Test**: Use temporary local documents with synthetic values and forbid transport creation in subprocess tests. Exercise scalar recovery independently with unit fixtures.

**Acceptance Scenarios**:

1. **S2.1** Given rejected documents with plain, single-quoted, double-quoted, or escaped token keys and plain, quoted, literal-block or folded-block values, when KUPer rejects them, then candidate recovery accounts for source and decoded spellings where available, including doubled quotes, escaped punctuation, and nonblank multiline portions. The diagnostic exposes none of those candidates, exits 1, makes no GitLab calls and creates or announces no report. Include block and flow mappings, explicit keys, anchors, duplicates, and a failure before or after the token is scanned.
2. **S2.2** Given a broken or unterminated quoted scalar, a decoding failure, or a token that cannot reliably be associated with its key, when KUPer reports a parse error, then raw and recoverable decoded forms are treated conservatively, no parser excerpt or source fragment is shown, and the remaining diagnostic identifies the configuration problem. Cover unsuccessful decode fallback, missing or block-only inline values, and unrelated quoted keys that must not be mistaken for token keys.
3. **S2.3** Given a parse failure with a safe position, a position that collides with a candidate, or no usable position at all, when KUPer reports the failure, then it includes one-based line and column when safe, otherwise uses a source-free positionless diagnostic. When preferred wording or its separator collides, the final message is checked against all candidates, including any reintroduced by substitutions. If no wording can safely be shown, KUPer still exits 1 without leaking a candidate.
4. **S2.4** Given a syntactically valid but schema-invalid file with a candidate that overlaps the error wording, when KUPer rejects it, then the diagnostic identifies what to correct if safe, does not expose a credential, and preserves the 003 exit and no-request/no-report behavior. Cover absent, blank and non-string token values and a valid token with another invalid field.

### User Story 3 - Receive a safe report or no new artifact (Priority: P1)

As a report reviewer, I want a local report that protects credentials without silently altering the required notice or the meaning of the collection result.

**Why this priority**: Reports persist on disk and may be shared. A modified notice or unsafe artifact is not an acceptable success.

**Independent Test**: Generate local reports from synthetic results, inspect their source and rendered content offline, and use an isolated output directory to verify refusal and cleanup.

**Acceptance Scenarios**:

1. **S3.1** Given report data containing a dummy credential and markup-like text, when HTML is generated, then each dynamic field is redacted and safely rendered in context, unredacted surrounding text remains literal, and no credential appears in source or rendered values (including link attributes). Cover title, repository, branch, date, displayed ID, subject, link, diff/detail fields, and report metadata. Distinct commits that acquire equal display values after redaction still have separate summaries.
2. **S3.2** Given safe verified-match, verified-zero and incomplete results, when their reports are opened, then the rendered notice matches FR-010 character-for-character directly below the title without expanding any section. The notice stays distinct from the author's reporting note, and the artifact makes no qualifying-work classification. Preserve the applicable 001-004 result, coverage, and exit rules.
3. **S3.3** Given a token found in required markup or the fixed notice, or recreated only after escaping or document assembly, when KUPer requests the report, then it refuses publication rather than editing mandatory content. The CLI exits nonzero with a credential-free failure indication if safe wording is available, prints no success path, creates no final or temporary artifact, and leaves a pre-existing destination unchanged.

### Edge Cases

- Exact matching includes short tokens, Unicode, punctuation, and surrounding whitespace in an otherwise nonblank token. Whitespace-only values are not credentials; this does not relax validation of configuration values (S1.1-S1.3, S2.4).
- A replacement can recreate the credential at the boundary with retained text, or reintroduce another candidate in a diagnostic (S1.3, S2.3). Escaping or document assembly can recreate a token after safe field-level redaction (S3.3).
- A proper but unmatched prefix is not a full credential; preserve it on its own channel when it is safe to do so (S1.5-S1.6).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Treat every nonblank string, including a one-character string, as eligible for case-sensitive, exact credential redaction. Blank, absent and non-string secret inputs MUST be ignored without stringification and permit passthrough. Do not trim an eligible credential when matching it.
- **FR-002**: For normal replacements, choose the first safe marker in this order: `***`, `[REDACTED]`, `REDACTED`, `###`, `HIDDEN`, `MASKED`, `xxxx`, `____`, `%%%%`. Skip `***` for any token containing `*`, skip any marker containing a protected value, and reject substitutions that re-create a protected value in their context. If these choices are exhausted, consider three repetitions of the first usable character in ascending order in the U+E000 through U+F8FF Private Use Area, skipping characters present in active credentials and checking the resulting text again. If no replacement is safe, withhold the unsafe output rather than falling back to an unchecked marker.
- **FR-003**: Apply credential protection to KUPer-controlled normal output and diagnostics from startup after configuration through service and transport errors, unexpected exception output, and exit messages. Prefer alternate wording that preserves the status, reason, and next action; if necessary, redact or withhold unsafe wording without changing the underlying outcome or exit status.
- **FR-004**: Across stdout and stderr, block full credentials within writes and across chunk boundaries, both in each channel's text and in application write order, including multi-chunk or interleaved writes. Retain the state needed to recognize completions despite unrelated writes on the other channel. Keep safe text and unmatched prefixes on their original channel and in channel order; redact a matched span or the still-unemitted portion if a safe prefix has already been delivered. Return the original input length for accepted text writes.
- **FR-005**: Treat `writelines` as repeated writes without inserted separators. Flush MUST deliver output that is safe to release without discarding matching information; close and context exit MUST deliver any remaining safe unmatched text exactly once and retire finished state without endangering a still-active channel. Forward close where supported, restore original streams at context exit, and preserve the underlying non-string write behavior without coercion. Without an eligible credential, do not wrap the process streams.
- **FR-006**: Recover and deduplicate possible credentials from decoded and raw token keys and scalar values, including scanner output available before failure, key and scalar decoding fallbacks, and nonblank components of multiline values. Consider both encoded and decoded forms when recoverable; when association is unreliable after a parse failure, also treat recoverable document scalars as candidates. Process candidates deterministically, longest first with ties in discovery order; do not treat block indicators on their own as scalar values.
- **FR-007**: Configuration rejection MUST follow 003 and never include raw configuration material, parser exception text or excerpts. Prefer safe, actionable wording with a one-based parse position when available; try safe positionless wording if a position cannot be used. Verify the complete diagnostic against all active candidates, including separator and substitution boundaries; if no safe message remains, suppress unsafe text and preserve exit 1, with no collection or report.
- **FR-008**: Redact each dynamic report value before escaping it for its context, without changing row identity, scope or coverage. Keep the existing rules for safe links and literal presentation of collected text; apply redaction to metadata and optional detail as well as visible summaries.
- **FR-009**: Verify the assembled HTML before creating any output file. If the credential remains in the source or is recreated in a rendered field or the fixed notice, including collisions with required markup, refuse the report rather than changing the required content. Refusal MUST preserve any existing destination, leave no partial or temporary file, and produce no successful report announcement. Treat the refusal as an unsuccessful report-output operation under 002; any failure wording MUST itself be credential-free.
- **FR-010**: Every published report MUST display the following text verbatim directly below the title, visible without expanding any section. The report MUST NOT classify individual commits as creative work or substitute for the author's reporting note.

  > Niniejszy raport ma charakter zestawienia technicznego i może obejmować commity dodatkowe (kontekstowe, porządkowe lub inne niż działalność twórcza). Wykaz commitów zakwalifikowanych jako praca twórcza określa powiązana notatka autora w systemie raportowania — wyłącznie oba dokumenty łącznie (wraz z właściwą akceptacją/ewidencją wg umowy lub regulaminu) stanowią podstawę do dokumentowania honorarium autorskiego.

- **FR-011**: Use offline branch measurement of the existing tests to inventory every currently unexercised redaction and collision-fallback branch in the terminal, configuration/diagnostics, transport and HTML paths. Add deterministic unit tests for those branches and subprocess regressions for externally observable stream, diagnostic and report behavior, in addition to retaining the 001-004 regression suite. Exercise all retained or replacement safety branches; for a removed branch, document the removal and its verified replacement behavior. Use only dummy secrets and simulated services. Leave `live_e2e` unchanged and do not run it.

### Key Entities *(include if feature involves data)*

- **Protected credential**: An exact, nonblank string from the active run, or a candidate representation of a potential credential during config rejection.
- **Redaction marker**: A deterministic substitute whose eligibility depends on the credential and surrounding output.
- **Pending stream tail**: Text or matching information at a channel boundary that could still join later output to form a full credential.
- **Report candidate**: The assembled local document that must pass credential and mandatory-content checks before publication.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In 100% of offline terminal and transport acceptance cases, no complete synthetic credential appears in protected output, and channel routing and exit status match the expected outcome.
- **SC-002**: In 100% of rejected configuration cases, KUPer exits 1 with zero GitLab requests, zero new report artifacts, and zero exposed credential candidates or parser excerpts. In ordinary non-exhaustion cases, a reviewer can identify the configuration problem from the diagnostic alone.
- **SC-003**: In 100% of successful report cases, no synthetic credential appears in the source or rendered report values, the notice matches exactly, and the row set retains its expected identities. In 100% of collision refusals, there is no success announcement, no new report or partial file, and any pre-existing destination is unchanged.
- **SC-004**: Each inventoried redaction or collision-fallback gap has a passing offline regression, or documented removal with passing replacement behavior, with zero live test runs and no live test changes.

## Assumptions

- Existing behavior is governed by [001 CLI and report](../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML](../002-html-commit-report/contracts/cli.md), [003 configuration](../003-local-yaml-config/contracts/config.md), and [004 compatibility](../004-gitlab-compatibility/contracts/gitlab-compatibility.md). This spec makes redaction and safe report refusal explicit; it does not change attribution, coverage, request policy, config selection/schema, CLI flags, or normal exit rules. It follows the [KUPer constitution](../../.specify/memory/constitution.md), especially secret hygiene and offline verification.
- Current redaction, scalar recovery, stream tracking and report verification are the starting point, not evidence that all cases already pass. In particular, output that exhausts wording or marker choices must fail safe rather than relying on an unchecked last substitution.
- Scope is KUPer-controlled text and generated HTML. This does not add arbitrary encoding discovery, shell history or binary-stream filtering, or remediate credentials already written by another process. A text diagnostic for unreadable input must not quote input bytes; ordinary path reporting for a missing or unreadable file remains governed by 003.
- The author's reporting note, its linkage, approvals, recordkeeping and compensation decisions stay out of scope. A published report remains a technical summary, not a compensation determination.
