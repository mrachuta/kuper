# Verification: Local YAML Configuration

Observed evidence for `specs/003-local-yaml-config/tasks.md`. Commands are run from `/workspace/python/kuper` unless stated otherwise. Only dummy tokens and simulated GitLab fixtures are used.

## T001 — Offline baseline (pre-change)

Command:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
```

Observed: `170 passed in 3.63s`, exit code 0. Matches the planning baseline (170 passed). No failures to compare; existing worktree changes were left untouched.

## T002 — Reusable fixtures

- `tests/e2e/test_trustworthy_reporting_offline.py`: `run_cli(monkeypatch, tmp_path, *extra)` changes into a temporary working directory and drives `kuper_cli.main()` with fixed dates; `install_stub(monkeypatch, result)` stubs `KuperService` methods. `html_reports(tmp_path)` lists generated report files without touching the checkout.
- `tests/unit/support.py`: `FakeClock` (fixed monotonic clock, recorded sleeps), `FakeGitLab` (routable simulated GitLab read API that records every request in `.calls`, exposes `.paths()`, and rejects non-GET attributes), `FakeResponse`, `make_commit`, `make_push_event`, and `run_collect` for fixed-period collection.
- The real CLI and loader are reachable: `kuper_cli.main()` builds the real `KuperService`, and the new offline CLI tests leave `KuperService.get_config` unstubbed while replacing only `create_transport` with `GitLabTransport(..., http_client=FakeGitLab(...))` so the real loader in `src/kuper/cli.py` produces the config and dummy values are used. No live service or credential is required.

## T003 — CLI config contract regressions

Added `test_invalid_config_exits_safely_without_network_or_report` (13 parametrized cases) in `tests/e2e/test_trustworthy_reporting_offline.py`, using the real CLI loader with only `create_transport` replaced by a fake GitLab transport.

Run against the old loader:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k invalid_config
```

Observed: **3 failed, 10 passed**. Failures against the old loader:

- `undecodable`: uncaught `UnicodeDecodeError` from `config_file.read()` (not a safe `SystemExit`).
- `malformed_quoted`: PyYAML error text echoed `token: "dummy-config-credential-3501-NO ...`; the guessed-token regex only replaced the full token, so a truncated credential fragment leaked.
- `malformed_multiline`: PyYAML error text echoed `NONCREDENTIAL-SOURCE-SENTINEL-4721: [unclosed`, a non-credential source line.

The other 10 compatibility cases (missing, unreadable, empty, non-mapping, missing/blank/non-text token, invalid excludes) already exited nonzero with the expected safe category and no network access.

## T004 — Safe config diagnostics

`src/kuper/gitlab_activity.py` (`KuperService.get_config`):

- `UnicodeDecodeError` → `Error: Could not decode config file at '<path>' as UTF-8`.
- `OSError` → `Error: Could not read config file at '<path>' (access error)` (no raw exception text).
- `yaml.YAMLError` → `Error: invalid YAML in config file (line L, column C)` from `problem_mark` only (or without position when no mark); removed parser exception text and the guessed-token regex redaction.
- Membership checks, token/excludes/author_emails validation, and `safe_load` unchanged.

Legacy test rewrite: `tests/unit/test_kuper_unit.py::test_get_config_invalid_yaml_redacts_embedded_token` → `test_get_config_invalid_yaml_does_not_echo_source`, asserting the safe category, absence of the credential, absence of `token: ` / `: :` source fragments, and absence of the old `***` marker. Equivalent coverage (credential never echoed) now lives in that unit test and in the `malformed_quoted` / `malformed_multiline` CLI cases.

Focused rerun after the fix:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit/test_kuper_unit.py tests/e2e/test_trustworthy_reporting_offline.py -k "get_config or invalid_config"
```

Observed: **24 passed** (`get_config` unit tests and all 13 invalid-config CLI cases).

## T005 — S1.1-S1.4 / SC-001 passing-path CLI coverage

Added to `tests/e2e/test_trustworthy_reporting_offline.py`, all using the real loader and simulated GitLab request recording:

- `test_default_config_controls_authentication_and_alias_scope`: default `config.yaml` token appears as `PRIVATE-TOKEN` on every recorded request, exclusions and alias attribution appear in terminal and HTML scope, no `input()` prompt (patched to fail if called).
- `test_explicit_config_controls_authentication_and_exclusions_without_fallback`: default and override files with distinct dummy tokens and exclusions; only the override token is sent, only the override exclusions apply, and the excluded project gets no repository/merge-request/diff calls.
- `test_missing_override_does_not_fall_back_to_valid_default`: valid default present, missing `--config` path exits 1 with `Config file not found at '<path>'`, zero transport creation, zero recorded calls, no report.
- `test_omitted_and_empty_excludes_preserve_scope_with_alias` (2 cases): omitted and `excludes: []` both keep scope free of excludes and preserve alias attribution.

Run:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "default_config or explicit_config or missing_override or omitted_and_empty"
```

Observed: **5 passed**.

## T006 — Exclusion matcher regressions

Added to `tests/unit/test_kuper_unit.py`:

- `test_normalize_excludes_trims_dedupes_and_discards_empty_entries`
- `test_exclusion_paths_match_exact_and_descendant_cases_only` (exact, descendant, case-sensitive, sibling `team/repo-tools` / `team/repository` / `archive/old2/child`, parent namespace)
- `test_slash_only_and_blank_excludes_absent_from_effective_scope` (direct normalization and `run_collect` effective scope)

Run against the old implementation:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit/test_kuper_unit.py -k "normalize_excludes or exclusion_paths or slash_only"
```

Observed: **2 failed, 1 passed**. `normalize_excludes` kept duplicates and turned `/`, `//` and ` / ` into empty-string entries (`['', '', '']`), leaking empties into the effective scope list. The matcher test passed before and after (no artificial failure).

## T007 — Exclusion normalization fix

`src/kuper/gitlab_activity.py`: `normalize_excludes` strips whitespace and outer slashes (also after slash stripping), discards empty results, deduplicates keeping first-seen order; `is_excluded_path` guards against empty prefixes. Matching rule (equal path or `prefix/` descendant) and collection guards unchanged.

Rerun:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit/test_kuper_unit.py tests/unit/test_push_discovery.py tests/unit/test_commit_attribution.py
```

Observed: **67 passed**.

## T008 — S2.1-S2.3 / SC-002 end-to-end exclusions

Added `test_exclusions_hide_paths_and_descendants_in_both_outputs_without_gaps` (2 cases: plain `team/repo`, `archive/old`; padded/repeated/empty/slash-only/blank entries) to `tests/e2e/test_trustworthy_reporting_offline.py`. Simulated push events and merge-request evidence exist for `team/repo`, `archive/old`, `archive/old/child`, and `team/repo-tools`; the config is loaded through the real loader.

Checks: terminal and HTML agree on `Report scope`/`Scope` with effective `excludes team/repo, archive/old` and only `team/repo-tools`; excluded commit messages absent from both outputs; `Coverage status: complete` with no `GAP [` lines (intentional exclusions are not gaps); request trace has only `/api/v4/projects/{1,2,3}` metadata for excluded projects (no repository/merge-request/diff calls) and includes `/api/v4/projects/4/repository/commits`; no compare reads. No further wiring gap was found beyond T007; no production change was needed for this task.

Run:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k exclusions_hide_paths
```

Observed: **2 passed**.

## T009 — Distribution contract baseline (Git + Docker builder)

Git checks (before any edit):

```sh
git check-ignore -v --no-index -- config.yaml        # .gitignore:2:config.yaml	config.yaml (exit 0)
git check-ignore -q --no-index -- config.example.yaml # exit 1 (not ignored)
git ls-files -- config.yaml config.example.yaml       # config.example.yaml only
```

Docker: no root `.dockerignore` exists. A fresh scratch context at `/opt/data/cache/scratch/kuper-docker-context-red/context` with the placeholder `config.example.yaml`, a dummy `config.yaml` and a `FROM scratch` / `COPY . /out` Dockerfile contained `./config.yaml` because no ignore rule exists — this is a static context listing, not a native build result.

**Blocker**: Docker CLI 26.1.5 is present, but no local builder is available: `docker version` reports `Cannot connect to the Docker daemon at unix:///var/run/docker.sock`, the socket does not exist, no other local socket/context is configured, and `docker buildx` (plus podman/buildah/nerdctl) is unavailable. The native RED build-context check could not run and is not claimed.

## T010 — Docker ignore rule

Added root `.dockerignore` with a comment and the single rule `config.yaml` (does not exclude `config.example.yaml`). Existing `.gitignore` rule `config.yaml` (line 2) retained unchanged. No Dockerfile or broad YAML pattern added.

## T011 — README setup and exclusions

Updated `README.md` Setup section with "Local configuration and privacy": default vs `--config` selection without fallback, placeholder-only sample, default `config.yaml` protected by `.gitignore` and `.dockerignore`, custom-path and renamed-file precautions, exact/descendant case-sensitive exclusion rules with padding/duplicates/blank entries, and safe diagnostics that never echo file contents. `config.example.yaml` inspected: contains only placeholder token `somegitlabtoken123` and example paths; left unchanged and shareable.

## T012 — S3.2-S3.3 / SC-003 credential non-disclosure

Added to `tests/e2e/test_trustworthy_reporting_offline.py` (real loader):

- `test_valid_token_is_sent_only_in_auth_header_and_never_disclosed`: success run with `--report` where the dummy token is replayed in commit message, URL and diff. Asserts every recorded request carries the token only in `{"PRIVATE-TOKEN": token}`, not in URL/params, targets `https://gitlab.example/`, has a timeout and `allow_redirects=False`; token absent from stdout, stderr and generated HTML; tokenized content appears redacted (`Ship *** change`, `+secret *** value`).
- `test_token_not_disclosed_on_simulated_service_error`: 401 service error echoing the token in its body; exit status 1, auth-header-only checks, token absent from terminal output, no report artifact.
- `test_token_not_disclosed_on_unexpected_service_exception`: unexpected exception message containing the token; exit 1, token absent, stderr shows `***`, no report artifact.

Malformed-YAML non-disclosure remains covered by the T003 `malformed_quoted` and `malformed_multiline` cases (no source snippets, no artifact with `--report`).

Run:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "token_is_sent_only or token_not_disclosed"
```

Observed: **3 passed**.

## T013 — S3.1 / SC-003 distribution verification

Git checks rerun after the edits:

```sh
git check-ignore -v --no-index -- config.yaml        # .gitignore:2:config.yaml	config.yaml (exit 0)
git check-ignore -q --no-index -- config.example.yaml # exit 1 (not ignored)
git ls-files -- config.yaml config.example.yaml       # config.example.yaml only
git status --porcelain -- config.yaml config.example.yaml .dockerignore  # only ?? .dockerignore
```

Static pattern check of `.dockerignore` (`config.yaml` rule matches `config.yaml`, does not match `config.example.yaml`): passed. The tracked `config.example.yaml` remains eligible for both source control and build contexts.

**Native Docker gate OPEN / unverified**: the `FROM scratch` copy/export check in `quickstart.md` was not performed because no local Docker builder is reachable (`docker version`: `Cannot connect to the Docker daemon at unix:///var/run/docker.sock`; no socket under `/var/run`, `/run`, or `/root/.docker/run`; no alternate context; `docker buildx` unavailable; podman/buildah/nerdctl not installed). Static rule presence is not native build evidence; S3.1 build-context behavior remains to be confirmed where a builder is available.

## T014 — S3.4 / SC-004 setup walkthrough

Disposable copy at `/opt/data/cache/scratch/kuper-walkthrough` (working tree copy with `.git`; no existing private config was present or overwritten). Followed `README.md` Setup with the placeholder `config.example.yaml`: copied it to `config.yaml`, replaced the placeholder token with a dummy and set one exclusion (`example-group/example-project-to-exclude`), then confirmed `git check-ignore -v --no-index -- config.yaml` matches `.gitignore:2`, `config.example.yaml` is not ignored, and `git status --porcelain -- config.yaml` is empty. Elapsed operator time: under 5 seconds (well within the five-minute target). Protected path identified: repository-root `config.yaml` (ignored by Git, excluded from checkout-root Docker contexts); custom `--config` paths or renamed files are not covered automatically, so they must live outside the repository and build contexts or have a local ignore rule. No live token used.

## T015 — Full offline suite and configured linters

Suite (quickstart command):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
```

Observed after all changes: **196 passed, 0 failed** (170 baseline + 26 new cases), exit 0. No credentialed GitLab tests were run.

Linters (offline cache lacked isort/pylint/mypy wheels; downloaded from the package index via existing network access; exact commands and results):

- `uv run --no-project --with black --with requests --with pyyaml black --check src tests` → first run failed on 2 files; `black --diff` showed only newly added/changed hunks (our new `get_config` diagnostic lines and new offline CLI tests). Ran `black` on `src/kuper/gitlab_activity.py` and `tests/e2e/test_trustworthy_reporting_offline.py` (only those hunks changed); rerun: `15 files would be left unchanged`, exit 0. No untouched pre-existing hunks were reformatted.
- `uv run --no-project --with isort isort --check-only src tests` → exit 0 (no output).
- `uv run --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests` → exit 0, rated **9.42/10** (above configured `fail-under = 8`).
- `uv run --no-project --with mypy --with requests --with pyyaml mypy src` → exit 0, `Success: no issues found in 4 source files`.

## T016 — Final diff review

- `git diff --check` → exit 0 (no whitespace errors).
- Feature-related changes in the worktree: `.dockerignore` (new), `README.md` (Setup/privacy section), `src/kuper/gitlab_activity.py` (`get_config` diagnostics, `normalize_excludes`, `is_excluded_path`), `tests/unit/test_kuper_unit.py` (rewritten malformed-YAML test, new matcher/exclusion tests), `tests/e2e/test_trustworthy_reporting_offline.py` (new offline CLI config/exclusion/redaction tests), plus these `specs/003-local-yaml-config` documents. Other worktree modifications (`kuper-cli.py`, `pyproject.toml`, `requirements.txt`, `src/kuper/__init__.py`, `tests/e2e/test_kuper_e2e.py`, other new source/test files, `.specify/`, `.agents/`, `.codex/`) pre-dated this feature and were left untouched.
- No credentials, local `config.yaml` files, generated `commit_report_*.html`, or report artifacts were added to the diff (`config.yaml` remains ignored/untracked; mypy's Cobertura output stays under ignored `reports/`).
- Final gate status: offline suite, black, isort, pylint, mypy, Git checks and walkthrough pass. **Unresolved gate: native Docker build-context export check (no local builder; see T009/T013) — S3.1/SC-003 Docker portion remains open.** No live GitLab validation performed or claimed.

## T017 — Convergence: credential collisions in startup output and config diagnostics

Problem addressed (CRITICAL, contradicts): the startup banner was printed before config loading and outside any redaction boundary, and config-validation diagnostics exited/printed before the credential was known or before the redacted stream existed. A dummy token equal to banner or diagnostic wording (for example `KUPer`, `YAML`, `Error`, `mapping`) could therefore appear in terminal output.

Changes:

- `src/kuper/cli.py`: the startup banner is now printed only after configuration loads successfully, inside `_redacted_streams(token)`; failed config runs print no banner.
- `src/kuper/gitlab_activity.py`: added `_config_secret_candidates` (extracts possible token values from raw YAML: unquoted, quoted, list-item and block-scalar forms) and `_redact_config_text`. Every config-validation diagnostic (`invalid YAML`, non-mapping, missing/blank/non-text token, invalid `excludes`/`author_emails`) is passed through redaction with the parsed token and extracted candidates before `sys.exit`/`print`; missing-token keeps its `print` + exit `1` behavior with sanitized text. No parser exception text is echoed. Parsed config values and collection/report payloads are not mutated.

New real subprocess regressions in `tests/e2e/test_trustworthy_reporting_offline.py` (child `python -c`, `cwd` temporary directory, no network):

- `test_startup_banner_redacts_colliding_credential_in_subprocess`: token `KUPer` collides with the banner; stubbed transport/profile/collection avoids requests; exit 0, token absent from stdout+stderr, banner shown as `*** :: run for your commmits :: (c) 2026`, no HTML artifact.
- `test_config_diagnostic_redacts_colliding_token_in_subprocess` (3 cases): malformed quoted YAML with token `YAML`; invalid `excludes` with token `Error`; non-mapping list document with token `mapping`. Each runs the real CLI with a forbidden `create_transport`, exits 1, keeps actionable fragments (`invalid`/`config file`, `excludes`/`list of strings`, `config file`/`YAML`), contains no token, no traceback, no banner, no `Fetching commits`, and writes no report.

Commands and observed results:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k colliding
# 4 passed

uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
# 200 passed, exit 0

uv run --no-project --with black --with requests --with pyyaml black --check src tests   # exit 0, 15 files unchanged after formatting only the new helper hunk
uv run --no-project --with isort isort --check-only src tests                           # exit 0
uv run --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests  # exit 0, 9.42/10
uv run --no-project --with mypy --with requests --with pyyaml mypy src                  # exit 0, no issues
git diff --check                                                                        # exit 0
```

No legacy assertion encoded the removed pre-config banner behavior, so no existing test needed rewriting; all prior 196 cases still pass. The native Docker build-context gate from T009/T013 remains open (no local builder); this convergence task did not change it.

## T018 / T019 — Convergence: malformed representations and actionable collision diagnostics

Changes:

- `src/kuper/gitlab_activity.py`:
  - `_config_secret_candidates` now uses YAML token scanning (`yaml.scan`, stopping safely at scanner errors) to extract the value following a `token` key across block mappings, flow mappings (`{token: ...}`), quoted keys (`"token": ...`), explicit keys (`? token`), anchors, and block scalars; it keeps a broadened pattern fallback only for unterminated quoted scalars where tokenization stops before yielding the value, plus block-scalar line extraction. Candidate values are still collected from raw text and never trusted as complete on their own.
  - `_safe_config_message` selects an actionable diagnostic from per-category wording variants (prefix, field name and value-type synonyms) that contains none of the candidate secrets, falling back to redaction only when no variant avoids a candidate. This replaces destructive in-place redaction that previously removed the `Error` prefix or the required field/type wording when a credential collided with fixed text.
  - All config-validation diagnostics (invalid YAML, non-mapping, missing/invalid token, invalid `excludes`/`author_emails`) use these variants with the raw candidates and, once parsed, the token value. Parsed settings and report payloads remain unmodified.
- `tests/e2e/test_trustworthy_reporting_offline.py`:
  - T018: `test_malformed_config_representations_redact_colliding_token_in_subprocess` — 4 real subprocess cases: malformed flow mapping with token `YAML`; quoted key with token `invalid`; flow mapping with an unterminated quoted value and token `config`; explicit-key document with token `YAML`. Each asserts exit 1, token absent from stdout+stderr, actionable fragments present (`invalid`/`config file`/`parsed`/`document` as applicable), no traceback, no `AssertionError` from the forbidden transport, no banner, no `Fetching commits`, and no HTML report.
  - T019: `test_invalid_excludes_colliding_token_keeps_actionable_diagnostic` — 4 real subprocess cases with tokens `list`, `strings`, `excludes`, `Error` and `excludes: repo-a`. Each asserts exit 1, token absent, an actionable field/type diagnostic retained (`excludes`/`exclusions`, `must be`, a list/sequence term and a strings/text/paths term), no traceback, no transport call, no report.

Commands and observed results (after formatting only the new hunks):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "representations_redact or colliding_token_keeps_actionable"
# 8 passed

uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
# 208 passed, exit 0 (all prior 200 cases unchanged and passing)

uv run --no-project --with black --with requests --with pyyaml black --check src tests
# first run failed only on the two newly edited hunks; formatted those files, rerun exit 0 (15 files unchanged)
uv run --no-project --with isort isort --check-only src tests        # exit 0
uv run --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests  # exit 0, 9.43/10
uv run --no-project --with mypy --with requests --with pyyaml mypy src                  # exit 0, no issues
git diff --check                                                    # exit 0
```

No legacy assertions encoded the removed wording/behavior, so no existing tests were rewritten. The native Docker build-context gate from T009/T013 remains open (no local builder).

## T020 / T021 — Convergence Phase 9: escaped/unextractable credentials and short collisions

Added to `tests/e2e/test_trustworthy_reporting_offline.py`:

- T020: `test_malformed_config_unextractable_escaped_credential_redacts_token` — 4 real subprocess cases: malformed `@bad` document followed by an escaped quoted token key (`"tok\u0065n"`) with token `config`; the same with token `YAML`; a folded/escaped token key (`"tok\` + newline + `en"`) whose key cannot be recognized; and a compatibility case with an escaped quoted value after the scan stops. Each asserts exit 1, token absent from stdout+stderr, an actionable fragment (`invalid`, `document` or `config file`), no traceback, no `AssertionError` from the forbidden transport, no banner, no `Fetching commits`, and no HTML report.
- T021: `test_short_colliding_token_keeps_actionable_excludes_diagnostic` — real subprocess cases with tokens `e` and `be` and invalid `excludes: repo-a`. Asserts exit 1, actionability retained (`excludes`/`exclusions`, `must be`, a list/sequence term and a strings/text/paths term), no `***` wording damage, no `repo-a` source excerpt, no traceback, no transport call, no banner, no `Fetching commits`, and no HTML report. The credential is one or two characters and inevitably occurs inside ordinary diagnostic words, so literal substring absence is not a meaningful assertion; the regression instead requires that destructive substitution did not erase the actionable field/type guidance and that no source content is echoed.

Why the old implementation failed:

- `_config_secret_candidates` relied on `yaml.scan` plus literal-`token` patterns. When scanning failed before an escaped quoted key, candidates were empty, so `_safe_config_message` picked wording containing the unrecognised credential (for example `invalid YAML in config file` for token `config` or `YAML`).
- `_redact_config_text`/`redact_secret_text`/the stream wrapper substituted any nonblank credential. For token `e` (or `be`), every diagnostic word was starred, producing `Error: '***xclud***s' must *** a list of strings` and failing FR-005 actionability.

Changes:

- `src/kuper/gitlab_activity.py`:
  - `_decode_quoted_scalar`, `_raw_scalar_values`, `_raw_token_key_candidates` decode YAML escapes in quoted keys/values from raw text so token values are found even when tokenization stops early; the resolved candidates join the existing scanner and pattern results.
  - `_raw_document_candidates` harvests decoded quoted and unquoted scalars from a malformed file; the invalid-YAML branch passes them as conservative secret candidates so credentials behind unextractable representations are never echoed in diagnostic wording.
  - `MIN_REDACTION_LENGTH = 3` and `is_redactable_secret` gate substitution; `redact_secret_text`, `redact_secret_data`, `_redact_config_text`, and the report conflict check use it. Credentials shorter than three characters are not substituted because doing so destroys actionable wording without providing meaningful redaction.
- `src/kuper/cli.py`: `is_redactable_secret` gates `_display_status`, `_incomplete_footer`, `_RedactingTextStream.write`, and `_redacted_streams` consistently.

RED evidence (temporarily reverted the candidate-extraction additions and restored the unthresholded substitution, then restored the fix):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "unextractable_escaped or short_colliding"
# 5 failed, 1 passed (the escaped-value compatibility case passed before and after)
# e.g. token 'e' produced: Error: 'excludes' must *** a list of strings
```

GREEN evidence after the fix:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "unextractable_escaped or short_colliding"
# 6 passed

uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
# 214 passed, exit 0 (previous 208 unchanged)

uv run --no-project --with black --with requests --with pyyaml black --check src tests   # exit 0, 15 files unchanged after formatting only the new hunks
uv run --no-project --with isort isort --check-only src tests                           # exit 0
uv run --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests  # exit 0, 9.44/10
uv run --no-project --with mypy --with requests --with pyyaml mypy src                  # exit 0, no issues
git diff --check                                                                        # exit 0
```

No legacy assertion encoded the replaced behavior: the T019 colliding-token cases use credentials of length four or more and keep their `token not in combined` assertion unchanged; the new short-token regression covers values below the redaction threshold. The native Docker build-context gate from T009/T013 remains open (no local builder); this phase did not change it.

## T022 — Convergence Phase 10: protect every accepted nonblank credential

Contract change (contradicts): the T021 threshold that skipped substitution for credentials shorter than three characters allowed a one- or two-character credential to appear in startup, config, error outputs and reports. T022 requires every accepted nonblank credential, including one- and two-character values, to stay out of every output. Accepted credentials are not rejected; they are redacted consistently and diagnostics select non-colliding wording. This remains consistent with the data model's nonblank-string rule.

Changes:

- `src/kuper/gitlab_activity.py`:
  - `is_redactable_secret` now returns true for every nonblank string (threshold removed); all redaction paths (`redact_secret_text`, `redact_secret_data`, `_redact_config_text`, report field redaction, report conflict check and the CLI stream wrapper) protect one- and two-character credentials again.
  - `_safe_config_message` pre-filters prefixes/bodies that contain any active credential and adds large wording-variant pools for every config diagnostic (`_excludes_bodies`, `_author_email_bodies`, `_invalid_yaml_bodies`, `_non_mapping_bodies`, `_missing_token_bodies`, `_invalid_token_bodies`, `_with_position`), so actionable field/type guidance survives short colliding tokens without starring the message. Position-bearing and position-free variants let a diagnostic omit `(line L, column C)` when that suffix would collide.
  - Report conflict failures use `_report_conflict_bodies` / `_REPORT_ERROR_PREFIXES` through `_safe_config_message`, so a short credential that conflicts with mandatory static HTML fails safely with token-free wording and writes no artifact; non-conflicting content is still redacted field-by-field and the report is written without the credential.
- `tests/e2e/test_trustworthy_reporting_offline.py`:
  - Rewrote the T021 short-token test: tokens `e` and `be` with invalid `excludes` now assert `token not in combined`, non-starred wording, actionable field/type terms, no source excerpt, no network and no report. The previous `"***" not in combined` plus literal `excludes` assertion for token `e` encoded the removed exemption and was replaced by these assertions; coverage for `excludes`/`exclusions` literal wording remains in the T019 cases (tokens `list`, `strings`, `excludes`, `Error`).
  - Added real subprocess regressions with short dummy credentials replayed in rows, URLs, diffs, scopes and errors: `test_short_credential_redacted_from_startup_and_terminal_output` (`ab`, `e`), `test_short_credential_redacted_from_service_error_output` (`ab`, `e`), `test_short_credential_report_conflict_fails_safely` (`e` conflicts with static markup/notice text; `di` conflicts with `details` markup), and `test_short_token_report_written_safely_in_subprocess` (`ab` report written with token-free HTML).
  - Added direct report-writer regression `test_report_writer_protects_short_credentials_and_fails_on_conflict`: `secret="ab"` produces written HTML without the token, and `secret="di"` raises `KuperReportError` with token-free message and no artifact/temp file.

RED evidence (snapshotted edited files to scratch, temporarily restored the three-character threshold that exempted short credentials, then restored the fix):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "short_credential or short_colliding or short_token or report_writer_protects"
# observed summary: 10 failed, 78 deselected
# (short tokens appeared in diagnostics/errors/terminal/HTML; report conflicts wrote artifacts)
```

GREEN evidence after the fix:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "short_credential or short_colliding or short_token or report_writer_protects"
# 10 passed, exit 0

uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
# 222 passed, exit 0 (previous 214 unchanged; 8 new cases)

uv run --no-project --with black --with requests --with pyyaml black --check src tests   # exit 0, 15 files unchanged after formatting only new hunks
uv run --no-project --with isort isort --check-only src tests                           # exit 0
uv run --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests  # exit 0, 9.46/10
uv run --no-project --with mypy --with requests --with pyyaml mypy src                  # exit 0, no issues
git diff --check                                                                        # exit 0
```

The native Docker build-context gate from T009/T013 remains open (no local builder); this phase did not change it. No live GitLab validation was performed or claimed.

## T023 — Convergence Phase 11: credentials overlapping the redaction marker

Contract change (contradicts): replacing credentials with the fixed `***` marker could reintroduce the credential when it equaled or overlapped the marker (`*`, `**`, `***`, `****`, `*a*`), and overlapping matches could leave marker fragments that reconstruct a credential. Every accepted nonblank credential now gets a marker verified not to overlap or recreate it.

Changes:

- `src/kuper/gitlab_transport.py`:
  - Added `redact_secret_value(text, secret)` with a marker candidate list (`***`, `[REDACTED]`, `REDACTED`, `###`, ...), skipping `***` whenever the credential contains `*` and verifying `secret not in replaced` after substitution; falls back to private-use symbols absent from the credential.
  - `GitLabTransport._sanitize` uses `redact_secret_value`, so transport error diagnostics cannot disclose marker-overlapping credentials.
- `src/kuper/gitlab_activity.py`, `src/kuper/cli.py`: all redaction boundaries route through `redact_secret_value` (text/data fields, `_redact_config_text` fallback, HTML field redaction, CLI stream wrapper); config diagnostics continue to pick non-colliding wording first (no asterisks in fixed wording), and report conflict failures use token-free conflict bodies so unsafe reports are not written.
- Tests:
  - `tests/e2e/test_trustworthy_reporting_offline.py`: real subprocess regressions `test_marker_overlapping_token_config_diagnostic_avoids_token` (`*`, `**`, `***`, `*a*`), `test_marker_overlapping_token_redacted_from_terminal_output` (`*`, `**`, `***`, `****`), `test_marker_overlapping_token_redacted_from_service_error` (`*`, `***`, `*a*`), and `test_marker_overlapping_token_report_written_safely_in_subprocess` (`secret="***"`, report written with `[REDACTED]` and no `*`). Direct report-writer regressions: `test_report_writer_protects_marker_overlapping_credentials` (`*`, `**`, `***`, `*a*`), and `test_report_writer_marker_overlap_conflict_fails_safely` (custom template containing the credential raises `KuperReportError`, message and artifact star-free/absent).
  - `tests/unit/test_gitlab_transport.py`: `test_genuine_marker_overlap_sanitizer_keeps_token_absent` exercises the public transport error path for `*`, `**`, `***`, `*a*`.

RED evidence (snapshotted edited files to scratch, temporarily reverted `redact_secret_value` to the fixed `***` substitution, then restored the fix):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py tests/unit/test_gitlab_transport.py -k "marker_overlap or marker_overlap_conflict" > /opt/data/cache/scratch/pytest-t023-red.log 2>&1
# exit 1; summary: 16 failed, 7 passed, 104 deselected
# failures: terminal/service/report subprocess marker-overlap cases and transport sanitizer
```

GREEN evidence after the fix:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py tests/unit/test_gitlab_transport.py -k "marker_overlap or marker_overlap_conflict"
# 23 passed, exit 0

uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
# 245 passed, exit 0 (previous 222 unchanged; 23 new cases)

uv run --no-project --with black --with requests --with pyyaml black --check src tests   # exit 0, 15 files unchanged after formatting only new hunks
uv run --no-project --with isort isort --check-only src tests                           # exit 0
uv run --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests  # exit 0, 9.47/10
uv run --no-project --with mypy --with requests --with pyyaml mypy src                  # exit 0, no issues
git diff --check                                                                        # exit 0
```

No legacy assertion encoded the removed marker behavior; all prior tests (including the `***` banner expectation for ordinary credentials) remain unchanged and passing. The 7 pre-change passes were the config-diagnostic cases (fixed wording already avoided asterisks) and the direct report-conflict cases; their coverage is retained alongside the new failing-then-green cases. The native Docker build-context gate from T009/T013 remains open (no local builder); no live GitLab validation was performed or claimed.

## T024 — Convergence Phase 12: split credentials across adjacent stream writes

Contract change (contradicts): `_RedactingTextStream.write` redacted each write independently, so a credential split across two writes (same stream, across stdout/stderr, across `flush`, during exception output, or at stream shutdown) was emitted unreplaced. The stream wrapper now holds any trailing proper prefix of the credential across writes and coordinates a single pending buffer for stdout and stderr.

Changes:

- `src/kuper/gitlab_transport.py`:
  - Added `redaction_marker(secret)` selecting a safe marker that neither contains nor overlaps the credential (used when discarding a held pending prefix at stream finalization).
- `src/kuper/cli.py`:
  - Added `_trailing_secret_prefix` and `_StreamRedactionState`: each write combines any pending suffix with new text, redacts complete occurrences, and holds the longest trailing proper prefix of the credential; stdout and stderr wrappers share one state so a token split across streams is caught. `flush()` leaves the pending prefix held (so `write -> flush -> write` cannot leak) and flushes the underlying stream.
  - `_RedactingTextStream` now supports `writelines`, finalizes pending output in `close`, and `_redacted_streams` calls `state.finalize()` in `finally` before restoring the originals and best-effort flushing them; `finalize` writes a safe marker instead of a held partial credential so later shutdown writes cannot complete it.
- `tests/e2e/test_trustworthy_reporting_offline.py`: seven real CLI subprocess regressions replaying split dummy credentials:
  - same-stream stdout and stderr splits with `flush` between halves (`test_split_credential_redacted_across_same_stream_writes`, two cases),
  - stdout-then-stderr and stderr-then-stdout splits (`..._across_stdout_then_stderr_writes`, `..._across_stderr_then_stdout_writes`),
  - split credential across a `KuperAPIError` exception path (`..._across_service_error_exception`),
  - split credential across an unexpected exception traceback (`..._across_unexpected_exception_traceback`),
  - split credential where the second half is written by `atexit` after CLI shutdown (`..._across_stream_shutdown`).
  - Each asserts exit status, token absent from stdout/stderr and combined output, preserved safe text (`safe-before`/`safe-after`, `before-exc`, traceback/`boom`, `after-shutdown`), marker presence where applicable, no traceback where unexpected, and no HTML report.

RED evidence (snapshotted `cli.py` to scratch, temporarily restored per-write redaction without pending state, then restored the fix):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "split_credential" > /opt/data/cache/scratch/pytest-t024-red.log 2>&1
# exit 1; summary: 6 failed, 1 passed, 107 deselected
# (unexpected-traceback case passed because Python's traceback prefix separated the replay halves; kept as a compatibility regression)
```

GREEN evidence after the fix:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "split_credential"
# 7 passed, exit 0

uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
# 252 passed, exit 0 (previous 245 unchanged; 7 new cases)

uv run --no-project --with black --with requests --with pyyaml black --check src tests   # exit 0, 15 files unchanged after formatting only new hunks
uv run --no-project --with isort isort --check-only src tests                           # exit 0
uv run --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests  # exit 0, 9.49/10
uv run --no-project --with mypy --with requests --with pyyaml mypy src                  # exit 0, no issues
git diff --check                                                                        # exit 0
```

No legacy assertions encoded per-write-only redaction and none were rewritten; all 245 prior tests remain green. The native Docker build-context gate from T009/T013 remains open (no local builder); no live GitLab validation was performed or claimed.

## T025 — Convergence Phase 13: stream routing and unmatched suffix finalization

Contract change (contradicts): the T024 pending-buffer state moved unmatched credential-prefix text to whichever stream wrote next and replaced it with a marker at finalization, losing safe text and changing CLI stream routing. The redactor now tracks each stream's trailing emitted credential prefix separately, emits safe text immediately on its original stream, and only intervenes when a future write actually completes the credential.

Changes:

- `src/kuper/cli.py`:
  - Replaced the global pending buffer with per-stream `_tails` in `_StreamRedactionState`. `_record` writes text immediately to its own stream and records the trailing proper prefix of the credential for that stream; `_crossing_consume` checks every stream's tail against incoming text to find a completion crossing the write boundary.
  - On a completion, the consumed portion is replaced by the safe marker on the writing stream and the remainder is processed normally; nonmatching prefix text stays untouched on stdout/stderr, including across other-stream writes and `flush`. `finalize` now clears the tail map without emitting markers, so unmatched suffixes already written on their original stream are preserved at shutdown.
- Tests (`tests/e2e/test_trustworthy_reporting_offline.py`):
  - Rewrote `test_split_credential_redacted_across_service_error_exception` for the new contract: stdout keeps `before-exc ` plus the nonmatching credential prefix, stderr holds the service failure remainder, no marker is injected because the halves never form a contiguous credential, and the token is absent from both streams and combined output.
  - Rewrote `test_split_credential_redacted_across_stream_shutdown` as unmatched suffix finalization: a flush then `SystemExit(0)` preserves `before-shutdown ` plus the credential prefix on stdout with no marker and no token.
  - Added `test_unmatched_prefix_stays_on_stdout_when_stderr_writes` and `test_unmatched_prefix_stays_on_stderr_when_stdout_writes` verifying nonmatching prefix text stays on its original stream and the other stream's safe text stays on its own stream with no marker.
  - Added `test_unmatched_credential_suffix_finalizes_on_original_stream` (stdout, stderr) verifying unmatched suffix finalization on the original stream with no marker.
  - Added `test_unmatched_stdout_prefix_survives_stderr_write_and_redacts_later_completion`: stdout prefix survives an intervening stderr write, then a later stdout completion is redacted with a marker on stdout, keeping the token absent from both streams and combined output.

RED evidence (snapshotted `cli.py` to scratch, temporarily restored the T024 pending/marker-finalize state, then restored the fix):

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "unmatched_prefix or unmatched_credential or unmatched_stdout" > /opt/data/cache/scratch/pytest-t025-red.log 2>&1
# exit 1; summary: 5 failed, 114 deselected
# (routing moved prefixes to the other stream or replaced them with a marker at shutdown)
```

GREEN evidence after the fix:

```sh
uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/e2e/test_trustworthy_reporting_offline.py -k "split_credential or unmatched_prefix or unmatched_credential or unmatched_stdout"
# 12 passed, exit 0

uv run --offline --no-project --with 'pytest>=8' --with requests --with pyyaml env PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/unit tests/e2e/test_trustworthy_reporting_offline.py
# 257 passed, exit 0 (previous 252 unchanged after the two rewritten T024 assertions; 5 new cases)

uv run --no-project --with black --with requests --with pyyaml black --check src tests   # exit 0, 15 files unchanged after formatting only the new cli hunk
uv run --no-project --with isort isort --check-only src tests                           # exit 0
uv run --no-project --with pylint --with requests --with pyyaml pylint src/kuper tests  # exit 0, 9.50/10
uv run --no-project --with mypy --with requests --with pyyaml mypy src                  # exit 0, no issues
git diff --check                                                                        # exit 0
```

Legacy coverage mapping: the two T024 assertions that encoded marker finalization (service-error marker expectation and atexit marker shutdown) were replaced by the preserved-prefix/unmatched-finalization cases above; the five T024 split-disclosure cases still pass unchanged. The native Docker build-context gate from T009/T013 remains open (no local builder); no live GitLab validation was performed or claimed.

## Closing freeze note (2026-12-23)

Feature 003 is implemented and frozen on branch `develop`. Final offline baseline: plain `python -m pytest -q` passes 259 offline tests (6 live E2E tests deselected); Black, isort, pylint and mypy pass. Post-freeze scope change (2026-12-23): Docker/container distribution was withdrawn from this solution; `.dockerignore` was removed and the earlier Docker build-context gate is retired/not applicable. No native Docker build verification is claimed. Historical convergence logs above are unchanged.
