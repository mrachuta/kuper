# Research: HTML Commit Report

## Reuse the current CLI and coverage result

- **Decision**: Extend the existing `--report` branch in `src/kuper/cli.py`. Pass the same collected rows and scope/coverage metadata to the existing renderer for any returned coverage result, including verified zero. Keep a distinct incomplete exit and never turn a failed collection into verified zero. Preserve the current terminal behavior and filename convention.
- **Rationale**: The CLI already renders nonempty and incomplete results; only verified zero is gated out. Its period summary already handles explicit dates and omitted-end UTC cutoffs. The collector already handles identity, exclusions, optional diffs, and the request budget. Report rendering needs no new external interface or calls.
- **Alternatives considered**: A parallel report command or second collection pass would duplicate logic and could disagree with terminal output. Inferring coverage from the number of rows would conflate two different outcomes.

## Independent generation date and exact notice

- **Decision**: Capture the generation date from an aware UTC clock at report creation, after collection, independently of the period cutoff and legacy local filename timestamp. Put the static UTF-8 notice from FR-005 directly below the title and mark it as Polish within the English page.
- **Rationale**: A collection can cross midnight; the effective cutoff must remain the run start. A static notice needs no configuration and cannot be changed by report data.
- **Alternatives considered**: Deriving the date from the cutoff or filename would yield the wrong date in some cases. A configurable notice adds scope and risks wording drift.

## Reuse the packaged renderer and offline controls

- **Decision**: Keep `KuperOutput.generate_report`, packaged templates, the existing atomic-write path, native `details`/`summary`, and the local bulk toggle script. Render controls only when there are commits; make the script safe when the controls are absent. Keep diff contents behind the disclosure and use a short status for omitted/unavailable details rather than repeating diff contents in the visible summary.
- **Rationale**: The current renderer already walks the collected rows and escapes content. Its commit template has a separate detail state that can repeat an available diff outside the collapsed region. Keeping the controls and templates avoids a new runtime dependency.
- **Alternatives considered**: A new templating engine or frontend bundle is unnecessary. Preserve existing HTML escaping and link validation; fill recognized template slots in a single pass so literal placeholder-like repository content does not participate in substitution. Keep direct renderer callers with optional metadata working and avoid showing unresolved slots when metadata is omitted.

## Baseline verification

- The cached offline test environment ran the unit suite plus `tests/e2e/test_trustworthy_reporting_offline.py`: **139 passed, 2 failed**. The two report-title tests in `tests/unit/test_kuper_unit.py` construct CLI dates from the wall clock while `_result()` hardcodes a different period. The targeted rerun reproduced both failures. Align fixture period, arguments, and test clock during implementation; do not make production code ignore the collector's effective period.
- The first dependency resolution attempt included uncached `lxml`; the selected suites ran without it. No browser acceptance or configured lint checks were run during planning. No live GitLab capability checks were needed or performed; the collector's existing release boundary is unchanged.
