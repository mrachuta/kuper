# Implementation Plan: Redesigned Commit Report Template

**Git branch**: `develop` | **Feature**: `008-report-template-redesign` | **Date**: 2026-12-25 | **Spec**: [spec.md](spec.md)

**Status**: Planned; no production code changed yet. Pre-change offline baseline: `802 passed, 7 deselected` (see [research.md](research.md)).

## Summary

Redesign the packaged `--report` HTML artifact in `src/kuper/templates/` and the metadata the CLI hands to `KuperOutput.generate_report`. Move the unchanged Polish notice into a prominent header block directly below the title, put the account, ISO period dates, exact UTC generation timestamp and coverage status in the header, show coverage gaps only for incomplete runs as an alert, remove the Scope section and all `cut-off`/`cutoff` wording, and move the exact UTC period with the GitLab instance and account into a muted technical footer. Keep the collector, report gating, coverage semantics, exit codes, offline self-containment, redaction, commit grouping and per-entry/bulk detail controls unchanged.

## Technical Context

- **Language/Version**: Python 3.9+ runtime; Python 3.12 tooling target. Existing packaged HTML, CSS, and vanilla JavaScript in `src/kuper/templates/`.
- **Primary Dependencies**: No change. Continue using the existing setuptools package, PyYAML and Requests. No new runtime dependency or browser test framework.
- **Storage**: Local UTF-8 HTML in the current working directory, same `commit_report_<safe_username>_<timestamp>.html` naming convention and atomic write path.
- **Testing**: Existing offline pytest unit/E2E suites, configured Black/isort/pylint/mypy checks, and a real-browser offline walkthrough. Planning baseline command and counts are recorded in [research.md](research.md); browser and lint checks were not run during planning.
- **Target Platform**: Existing CLI hosts and browsers capable of opening local HTML files.
- **Project Type**: Packaged CLI producing a local HTML artifact.
- **Performance Goals**: One render pass over collected rows, proportional to report content; no additional collection requests or latency targets.
- **Constraints**: Preserve terminal-only behavior, report gating, coverage status/incomplete exit behavior, request limits, offline rendering, literal escaping and credential redaction. No live GitLab validation or writes are authorized by this plan.
- **Scale/Scope**: One report per existing KUPer run; no new GitLab queries, storage, integrations or reporting-system workflows.

## Constitution Check

| Gate | Pre-research and post-design result |
| --- | --- |
| I. Existing stack and layout | Pass. Edits stay in `src/kuper/` templates and `KuperOutput`; no Python version or packaging change. |
| II. Local verification | Pass by plan. Update existing deterministic offline tests, add coverage for redesigned header/footer/alert states, and run the configured lint/type checks after implementation. |
| III. Secrets and artifacts | Pass by design. All new slots pass through existing redaction/escaping and the report refusal check; validation artifacts stay in scratch and generated reports are not committed. |
| IV. Operational safety | Pass by design. Verification uses simulated transport and local files only; no live requests or service writes. |
| V. Trustworthy reporting | Pass by design. Coverage status, known gaps, verified-zero wording, incomplete exit status and collection behavior are preserved; only presentation and displayed metadata change. |

## Project Structure

### Documentation (this feature)

```text
specs/008-report-template-redesign/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/report.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md              # Created later by /speckit-tasks
```

### Source Code (repository root)

```text
src/kuper/
├── cli.py                            # Header/footer metadata, generation timestamp, period formatting
├── gitlab_activity.py                # KuperOutput rendering, alert assembly, slot escaping
└── templates/
    ├── template.html                 # Header, notice, status, alert, controls, footer, CSS/JS
    └── commit_template.html          # Repository entry summary and collapsed details
tests/
├── unit/test_kuper_unit.py           # CLI report metadata/title expectations
├── unit/test_report_html_safety.py   # Template slots, escaping, redaction/refusal, controls
├── unit/test_report_details.py       # Optional diff detail states
└── e2e/
    ├── conftest.py                   # Notice/header helpers, fixed generation clock
    ├── test_offline_reporting_e2e.py # Report content across complete/incomplete/zero/omitted-end
    └── kuper_live_harness.py         # Existing notice parser (notice stays first after </h1>)
README.md                             # HTML report artifact description (FR-014)
```

**Structure Decision**: Keep the existing renderer/template split. `cli.py` computes display metadata and passes it through `report_meta`; `KuperOutput.generate_report` performs all HTML assembly, escaping and redaction. No new module or collector change. Legacy root-level generated reports and the sample mockup are not touched. Details are in the [report contract](contracts/report.md) and [data model](data-model.md).

## Implementation Sequence

1. **Renderer and template structure (FR-002–FR-009, FR-012–FR-013)**: Replace the template's summary section with a header block (notice immediately after `</h1>`, then account, ISO dates, UTC generation timestamp and status), a conditional gaps alert, the commit list and a muted technical footer. Update `cli.py` helpers to format header ISO dates, exact UTC period boundaries without `cut-off`/`cutoff` wording, and the UTC generation timestamp (`YYYY-MM-DD HH:MM UTC`), still independent of the omitted-end boundary. Pass instance/account/footer metadata, drop `report_scope` from `report_meta`, and assemble the gaps alert in the renderer only for incomplete runs. Keep all values escaped and redacted through the existing slot path. Exit gate: focused unit and offline E2E tests prove header/footer content, verbatim notice placement, absence of Scope/cutoff wording, zero-match and incomplete states with exit codes.
2. **Controls, styling and documentation (FR-001, FR-010–FR-011, FR-014)**: Keep native `details`/`summary`, collapsed-by-default details, per-entry toggle, `Expand all`/`Collapse all`, keyboard/pointer operability and absent controls for zero rows; modernize CSS/markup for readability and print/responsive behavior without external assets. Preserve existing commit labels and diff availability states. Update README's HTML report artifact section. Exit gate: full offline test suite and configured lint/type checks pass, and an offline browser walkthrough passes the quickstart checks; record actual outcomes and do not claim live validation.

## Complexity Tracking

No constitutional exceptions or new infrastructure are planned.
