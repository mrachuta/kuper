# Data Model: Redesigned Commit Report Template

Presentation-only model derived from the existing collection result; no persisted state or new collection data.

## Report Header

| Field | Source | Validation / display rule |
| --- | --- | --- |
| Title | CLI `report_title` (escaped, redacted) | Single `<h1>`; existing report title semantics retained. |
| Polish notice | Static constant matching [spec.md](spec.md) FR-002 verbatim | Exactly one `<p lang="pl">` element, first block directly after `</h1>`, non-collapsible, visible without expanding; never translated, trimmed or reworded. Only Polish text in the report. |
| Account | `scope.account` (reported account email) | Shown in header and again in muted footer; escaped/redacted slot. |
| Period dates | `period.start` and effective inclusive end (`period.end`, already equal to explicit `end` or UTC date of omitted-end boundary) | ISO `YYYY-MM-DD – YYYY-MM-DD`; no `(UTC)` suffix requirement; no `cut-off` wording. |
| Generation timestamp | Aware UTC clock captured at report creation | `YYYY-MM-DD HH:MM UTC`; independent from filename local time and omitted-end boundary. |
| Coverage status | Existing redaction-safe display status (`complete` / `incomplete` or approved variant) | Always visible in header with existing `Coverage status:` label; status class drives alert presence. |

Ordering in header: title, notice, then account/period/generation/status metadata. Footer content must not outrank header.

## Coverage Alert

| Field | Source | Validation / display rule |
| --- | --- | --- |
| Presence | `report_status == incomplete` / `report_status_class == alert` | Present only for incomplete reports; complete and verified-zero reports contain no gaps markup. |
| Gap lines | Existing `_gap_lines(gaps)` strings | Rendered as a prominent alert near the header; each line HTML-escaped and credential-redacted by renderer. |
| Zero-match state | Existing fixed sentence `No qualifying commits found within the verified scope.` | Kept verbatim for verified zero; never shown for incomplete runs. |

## Commit Entry

| Field | Source | Validation / display rule |
| --- | --- | --- |
| Repository group | `commit.repo_name` | Single `<h2>` heading per contiguous repository group, unchanged grouping behavior. |
| Subject + link | `commit.message` first line, `commit.url` (validated http/https, else `#`) | Visible in entry summary; escaped and redacted. |
| Reporting date | `commit.date` | Preserved text, e.g. `2026-12-22 09:00`. |
| Short identifier | `commit.short_sha` | Preserved; distinct commits sharing short ID remain separate entries. |
| Branch | `commit.branch` | Preserved with existing `Branch:` label. |
| Optional detail state | `commit.detail` (`not_requested` / `available` / `unavailable`) | Per-entry status preserved; details body contains diff or omission/unavailability message, never outside collapsed region. |
| Details disclosure | Native `details`/`summary` | Collapsed on first open; per-entry toggle; `Details and Diff` label retained; keyboard and pointer operable offline. |

## Technical Footer

| Field | Source | Validation / display rule |
| --- | --- | --- |
| Exact UTC period | `period.start_at` and `period.end_at` (explicit end) or `period.cutoff` (omitted end) | Precise UTC boundary moments; omitted end labeled e.g. `(run start)`; must not contain `cut-off` or `cutoff`. |
| Instance | `scope.instance` / CLI instance URL | Muted small print; escaped/redacted. |
| Account | `scope.account` | Muted small print; escaped/redacted. |
| Optional details summary | Existing `report_detail` label (`optional diffs available/unavailable/not requested`) | Optional muted line; rendered only through escaped slot. |
| Scope listings | `scope.excludes`, `scope.projects`, `scope.pairs`, `scope.aliases`, `scope.authors` | MUST NOT appear anywhere in the report. |

## Report Metadata Slot Map

| Slot | Kind | Value origin |
| --- | --- | --- |
| `report_title`, `report_status`, `report_status_class`, `report_zero`, `report_period`, `report_period_exact`, `report_generated`, `report_instance`, `report_account`, `report_detail` | escaped/redacted via `report_meta` | CLI/formatters |
| `commits`, `report_controls`, `report_gaps_alert` | raw pre-built safe HTML | Renderer (`generate_report`) |
| `report_scope` | removed | Not supplied; absence asserted by tests |

## State Transitions

No new states: the existing run-result states (`complete` with rows, `complete` verified zero, `incomplete` with or without rows, fatal before result, write failure) keep their HTML/exit behavior; only rendered fields change. Report lifecycle remains collect → build metadata → render/validate slots → atomic write → announce path.
