# Phase 0 Research: Automated Live E2E Verification

## Selection and baseline

- **Decision**: Compose explicit selection with a fixture gate. Test collection must not read `.env`, initialize clients, or spawn subprocesses.
- **Rationale**: `pyproject.toml` excludes only `live_e2e` today. The existing module gates only that marker, puts credentials in Git remote URLs, merges into `main`, and does not reliably clean up. Keep the existing offline subprocess coverage. Add focused offline tests for the harness boundary, not another product edge-case matrix.
- **Alternatives considered**: A marker alone can be overridden; an environment switch alone makes everyday pytest accidentally live.

At `791bf14` on `develop`, this no-network-provisioning baseline ran:

```bash
env -u KUPER_RUN_LIVE_E2E -u API_TEST_TOKEN -u API_E2E_TEST_SA_TOKEN -u KUPER_E2E_SANDBOX_PROJECT -u PYTEST_ADDOPTS uv run --offline --no-project --with 'pytest>=8' --with requests --with PyYAML python -m pytest -q -p no:cacheprovider --basetemp "$(mktemp -d)"
```

**621 passed, 6 deselected, 0 failed** (47.89 s). An initial resolution with `lxml>=6` did not run tests because that package was not cached; the successful baseline did not require it. Collect-only: default 621/627, read-only 0/7 (exit 5, marker not implemented), sandbox 6/7; an explicit offline module selection with dummy opt-in/environment collected only its offline case. Scoped Black, isort, pylint (9.09/10, configured threshold 8), and mypy each exited 0 on the existing E2E module. Repository-wide lint, browser-based product tests, live capability checks, and live execution were not run. Browsing vendor documentation was not product verification.

## Real evidence, not inference

- **Decision**: Use genuine SSH Git pushes for dated local commits and repeated sightings, and GitLab REST for sandbox branch/MR lifecycle. Compare actual collector requests against independent GitLab Activity, repository objects and MR evidence. Use fixed pre-existing tips, create temporary refs using a different GitLab actor from the account whose Activity is measured, and use distinct temporary refs to repeat a qualifying push. For the merge cases, produce real GitLab MR results; if merged-result Activity is not a suitable distinct-tip push, make a normal fast-forward push of the exact result to a prepared carrier ref starting at its first parent. For squash, use the MR author's collection account so the exact one-parent result is otherwise eligible.
- **Rationale**: GitLab documents event timestamps and push tips, but bulk updates may omit individual push details [1]. Commit lists accept revision ranges; commit records expose parent IDs and there is a commit-scoped MR endpoint [2]. MR responses expose generated merge and squash SHAs, and project metadata exposes merge and squash policy [3][5]. GitLab documents the squash author as the account that created the MR [7]. Actual push events and commit association for the chosen refs and identities still need verification on the authorized instance. The [historical 001 sample](../001-trustworthy-commit-reporting/verification.md) verified a normal distinct-tip push and observed incomplete coverage from a same-account branch-creation event. It does not certify this design. In current source, date rows use the earliest qualifying push in UTC to minute precision; authored dates, branch existence, and absence of an output row are not proxies for classification.
- **Alternatives considered**: Do not assume a REST commit, MR acceptance, or branch creation emits qualifying distinct-tip Activity; do not infer squash exclusion from a missing row or replace range evidence with branch ancestry. Do not ignore a genuine coverage gap to obtain a green smoke or exclusion case.

## Read boundary and mutation ownership

- **Decision**: Run the installed CLI in a separate Python process, with a test bootstrap that installs its outbound Requests guard before invoking the installed entry point. Keep live requests real and unchanged for permitted reads. Use an isolated, authenticated SSH path for Git writes and the dedicated project's approved identity for REST writes. Keep a per-case intent/ownership ledger and reconcile writes with unknown outcomes before cleanup.
- **Rationale**: The existing collector uses Requests with redirects disabled. The test guard can enforce method and origin without a TLS proxy, production change or mock response. GitLab documents SSH authentication and branch protection [4][6]. Confirm remote state with exact project, branch and MR reads [3][4][5]. Remote acceptance cannot be inferred from local process exit or request IDs alone.
- **Alternatives considered**: A read-only token alone cannot prove GET-only behavior. Do not use a credential-bearing URL, an auto-loaded `sitecustomize` that can fail open, automatic retries of ambiguous writes, or default-branch merges. No live permissions, project ID, branch policies or cleanup outcome were verified during planning.

## Sources

[1] https://docs.gitlab.com/api/events — GitLab events API
[2] https://docs.gitlab.com/api/commits — GitLab commits API
[3] https://docs.gitlab.com/api/merge_requests — GitLab merge_requests API
[4] https://docs.gitlab.com/api/branches — GitLab branches API
[5] https://docs.gitlab.com/api/projects — GitLab projects API
[6] https://docs.gitlab.com/user/ssh — GitLab SSH authentication
[7] https://docs.gitlab.com/user/project/merge_requests/squash_and_merge — GitLab squash and merge
