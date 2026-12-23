# Phase 0 Research: Local YAML Configuration

## Keep the existing file interface (FR-001, FR-002, FR-005)

- **Decision**: Keep `KuperService.get_config`, PyYAML `safe_load`, the current-directory default, the authoritative `--config` override and existing optional fields. Report read and decode errors as local config failures before transport setup.
- **Rationale**: The CLI already loads config before creating the transport. `safe_load` limits construction to standard YAML tags.[1] Existing value validation should be preserved; tests should exercise default and explicit selection through the CLI, not just parsing in isolation.
- **Alternatives considered**: New dependencies, environment-variable fallback, or a new config format; all expand scope and fallback can silently select a different token or scope.

## Keep config diagnostics independent of file contents (FR-005, FR-006)

- **Decision**: Use controlled error messages for missing, unreadable, undecodable, invalid YAML and invalid known fields. Do not serialize parser exceptions, file contents, or raw exception tracebacks; if helpful, use only numeric YAML line/column information. Keep existing post-validation redaction.
- **Rationale**: `src/kuper/gitlab_activity.py` currently builds a message from parser exception text and attempts to redact a guessed token with a regular expression. A local PyYAML probe confirmed parser error text can contain dummy source text. A rejected file has no reliably identified credential, so source snippets cannot be safely printed. Cover malformed quoted or multiline input where the token cannot be inferred. Adjust the existing assertion requiring `***` to instead assert the error category and absence of source text.
- **Alternatives considered**: Expand token-guessing regular expressions, or let PyYAML's raw exception surface. Neither guarantees source-free diagnostics for malformed documents.

## Preserve exclusion boundaries (FR-002 through FR-004)

- **Decision**: Reuse the existing normalized path matcher and collection guards; change only verified gaps. Compare exact paths or slash-delimited descendants. Cover padded, repeated, blank and slash-only entries and ensure rendered scope uses the effective list. Keep the existing GitLab transport, request bounds and report outcomes.
- **Rationale**: `normalize_excludes` checks emptiness before stripping outer slashes, so a slash-only value can become an empty prefix. Treat only nonempty normalized entries as effective exclusions. Simulated push and merge-request evidence can verify repository scope and absence of disallowed reads without altering collection architecture.
- **Alternatives considered**: Substring or glob exclusions and filtering only after collection; these respectively risk excluding similar siblings and fetching evidence for already excluded projects.

## Exclude the default secret from source control (FR-007, FR-008)

- **Decision**: Retain the existing `.gitignore` rule for `config.yaml`, not `config.example.yaml`. Keep the committed sample placeholder-only and document the custom-path limitation.
- **Rationale**: `git check-ignore -v --no-index -- config.yaml` matched the project `.gitignore`; `git check-ignore -q --no-index -- config.example.yaml` exited 1 (not ignored); `git ls-files -- config.yaml config.example.yaml` listed only the example. Container distribution is out of scope for this solution, so no additional build-context ignore file is part of the repository.
- **Alternatives considered**: Broad YAML patterns (risk excluding the example and unrelated files) or adding a container distribution workflow (out of scope).

## Observed Planning Baseline

From the KUPer checkout on `develop`, HEAD `f985080`, with pre-existing working-tree changes:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
```

**Observed**: 170 passed, 0 failed. Offline HTML tests write to temporary test directories. Planning did not run linters, browser-based application tests, or credentialed GitLab tests, and made no live GitLab capability checks. See the [validation gates](quickstart.md#release-gates).

## Sources

[1] https://pyyaml.org/wiki/PyYAMLDocumentation — PyYAML Documentation
