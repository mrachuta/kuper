# Phase 0 Research: Credential Redaction Contract

## Baseline and evidence

Checkout `develop` at `6a70c37`. Existing behaviors are governed by [001 CLI](../001-trustworthy-commit-reporting/contracts/cli.md), [002 HTML](../002-html-commit-report/contracts/cli.md), [003 configuration](../003-local-yaml-config/contracts/config.md), and [004 transport](../004-gitlab-compatibility/contracts/gitlab-compatibility.md). No new GitLab integration or live capability check is needed: the feature changes local output and validation, not authenticated reads.

From the repository root, ran:

```bash
scratch=$(mktemp -d "${TMPDIR:-/opt/data/cache/scratch}/kuper-005-plan.XXXXXX")
printf 'Scratch: %s\n' "$scratch"
/opt/data/bin/uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml python -m pytest -q -p no:cacheprovider --basetemp "$scratch/pytest" tests/unit tests/e2e -m 'not live_e2e'
```

Result: **511 passed, 6 deselected** (48.80 seconds). The launcher compatibility case uses loopback only; other selected service cases use doubles. No new feature tests, linters, browser checks, or live tests were run. `uv run --offline --no-project --with 'coverage[toml]>=7' python -m coverage --version` could not resolve the declared coverage package. Existing `.coverage` and XML files have not been attributed to this run and cannot establish the baseline. Scope and likely gaps below are from inspection, not branch measurements. Provision the declared test tooling from an approved local cache or wheelhouse for the FR-011 gate; no runtime dependency or spec exception is needed.

## Shared marker policy

**Decision**: Centralize exact eligibility and ordered candidate selection in one internal redaction policy shared by transport, CLI, configuration diagnostics, and report values. Accept the active credential set and actual output context. Validate a complete candidate output against every active value. Model exhaustion explicitly and let each caller withhold the unsafe unit or refuse publication. Never turn exhaustion into an unchecked default marker.

**Rationale**: [`gitlab_transport.py`](../../src/kuper/gitlab_transport.py) has separate marker-only and substitution routines; the marker-only choice does not see surrounding text, and both have unchecked last choices. [`gitlab_activity.py`](../../src/kuper/gitlab_activity.py) sequentially replaces configuration candidates without a final check against all of them. Literal Python string matching is sufficient; no normalization or new runtime dependency is needed. A private-use marker must still pass final context checks and be writable on the target text stream. An encoding failure must not trigger unredacted replay.

**Alternatives considered**: Always use `***`; return the old fallback unconditionally; run independent replacements per credential without verifying the result. All can emit a complete credential at a boundary or reintroduce another candidate.

## Stream boundaries and exit diagnostics

**Decision**: Keep `_StreamRedactionState` and `_RedactingTextStream` as the CLI seam. Track suffixes of safely emitted text for each destination and for application emission order. Inspect the next write against both relevant suffixes, resolving overlapping matches before forwarding any completion. Verify the proposed emitted chunk and its joins before advancing state. Stream all definitely safe text; a proper prefix may be emitted while its matching state remains, preserving existing prefix behavior. Preserve the active destination's tracking when the other closes, and keep enough global context to prevent a later cross-channel completion. Route controlled traceback and string-valued exit text, including its terminator, through the guarded stream once; propagate the corresponding numeric outcome without a duplicate interpreter message.

**Rationale**: [`cli.py`](../../src/kuper/cli.py) currently remembers per-channel suffixes but has no single emission-order suffix for multi-chunk alternating writes. Its close path clears all tails, and a string-valued exit is re-raised for the interpreter after stream restoration. Existing [offline subprocess tests](../../tests/e2e/test_trustworthy_reporting_offline.py) require safe unmatched prefixes to stay on their original channel, including with unrelated output on the other channel. Test chronological order with an ordered recording sink; separately captured pipes cannot reconstruct chronology reliably.

**Alternatives considered**: Redact each write independently, use only a combined suffix, buffer the entire run, or delegate text-valued exit to the interpreter. These miss boundaries, lose per-channel context, delay all output, or leave a path outside the guard. Do not claim control over arbitrary file descriptors or external writers.

## Rejected YAML and useful messages

**Decision**: Use PyYAML's available scanner/decoded values and conservative raw recovery separately from validation. Keep scan results obtained before failure; recover raw and decoded scalar spellings and block components; when token association is uncertain, use independently recovered document scalars. Deduplicate and process longer candidates first, preserving discovery order for ties. Choose from controlled message variants, preferring safe one-based position forms, then positionless forms; check the fully assembled message and any fallback before display. Use no message if no safe option remains, without changing exit 1.

**Rationale**: The config loader already distinguishes access, decoding, syntax, and schema errors. Diagnostics must never interpolate parser exception text or raw document material, regardless of recovery success. Recovery identifies potential collisions with fixed wording; it does not turn a rejected YAML document into a config. Position and exception helpers can be driven with injected parsers to cover absent and unusable metadata without depending on parser-version quirks.

**Alternatives considered**: Report the YAML exception, rely solely on a successful parse to find secrets, use only a plain-key pattern, or silently change the configuration schema. None preserves both diagnostics and the 003 input contract.

## HTML verification and publication

**Decision**: Preserve the existing templates and unredacted row identities internally. Redact each dynamic value before context escaping, preserve link validation, and verify both completed HTML source and decoded rendered values (text and attributes) before opening a destination or temporary file. Use a standard-library HTML parse with entity handling for rendered-value checks; keep source checking separate. Check notice text and placement against the existing fixed template contract in tests. On collision, return a safe report failure with no artifact changes; on success retain same-directory staging and atomic replacement.

**Rationale**: The current renderer already checks literal HTML source but does not independently verify decoded values. A replacement can be recreated across substitution, encoding, or rendering boundaries. Mutating fixed markup or the notice, or deduplicating by redacted display values, would violate 002. Safe template-read and write errors still need the same CLI boundary; local exception chaining must not expose unfiltered context.

**Alternatives considered**: Check only fields, globally replace in the final HTML, or write then scan/delete. These can miss a newly assembled token, corrupt the document or notice, or briefly publish unsafe content. A full browser is unnecessary at runtime; offline rendered-content checks remain required.

## Branch inventory and evidence

**Decision**: Measure pre-change branch arcs for the scoped methods and output paths with the declared coverage tooling once it is available offline. Use the existing offline suite for baseline, including child CLI processes when measuring subprocess-only branches. Save raw coverage and test scratch output outside the checkout. Supplement arcs with focused unit and subprocess assertions; map each initial gap to passing tests or a documented removal and verified replacement. Check final in-scope safety arcs, not just package-wide percentages.

**Rationale**: An aggregate coverage floor does not prove boundary safety or show that subprocess-only code executed. Coverage tooling and subprocess capture must be demonstrated before calling the inventory complete. Record each missing arc or path, baseline location, scenario, test, and final disposition.

**Alternatives considered**: Treat green tests or stale coverage as complete, measure only line coverage, or bypass coverage because the package is not cached here. None meets FR-011.
