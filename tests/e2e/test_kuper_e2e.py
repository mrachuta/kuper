"""Offline loopback subprocess coverage and opt-in live KUPer E2E checks."""

from __future__ import annotations

import dataclasses
import datetime
import html
import re
import subprocess
import sys
from pathlib import Path

import kuper_live_harness as h
import pytest

PRIMARY_ALIAS = "kuper-e2e-primary"
SETUP_ALIAS = "kuper-e2e-setup"
SCRIPT = h.REPO_ROOT / "kuper-cli.py"
FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
PLACEHOLDER_RE = re.compile(r"\{\{\s*[A-Za-z_][A-Za-z0-9_]*\s*\}\}")
EMPTY_RESULT_TEXT = "No qualifying commits found within the verified scope."


@pytest.fixture(autouse=True)
def _live_opt_in_gate(request):
    markers = {marker.name for marker in request.node.iter_markers()}
    readonly = "live_e2e_readonly" in markers
    sandbox = "live_e2e" in markers
    if readonly and sandbox:
        raise AssertionError("a live case must carry at most one live marker")
    mode = "live_e2e_readonly" if readonly else "live_e2e" if sandbox else None
    if mode is not None:
        try:
            h.authorize_opt_in(mode)
        except h.LiveSkip as exc:
            pytest.skip(str(exc))


@pytest.fixture
def readonly_token():
    h.authorize_opt_in("live_e2e_readonly")
    try:
        return h.require_read_only_token()
    except h.LiveSkip as exc:
        pytest.skip(str(exc))


@dataclasses.dataclass
class _SandboxRun:
    auth: h.SandboxAuthorization
    primary_api: h.GitLabRest
    setup_api: h.GitLabRest
    backend: "_LiveBackend"
    run_id: str
    started_at: datetime.datetime

    def __repr__(self) -> str:
        return f"_SandboxRun(run_id={self.run_id}, " f"project={self.auth.project_id})"


class _LiveBackend:
    """GitLab REST/SSH backend used for reconciliation and cleanup."""

    def __init__(
        self,
        run_id: str,
        auth: h.SandboxAuthorization,
        primary_api: h.GitLabRest,
        setup_api: h.GitLabRest,
        working_dir: Path,
    ) -> None:
        self.run_id = run_id
        self.auth = auth
        self.primary_api = primary_api
        self.setup_api = setup_api
        self.project_id = auth.project_id
        self.working_dir = working_dir
        self._teardown_repo: Path | None = None

    def _repo(self) -> Path:
        if self._teardown_repo is None:
            repo = self.working_dir / "teardown-repo"
            repo.mkdir(parents=True, exist_ok=True)
            if not (repo / ".git").exists():
                h.run_git_ssh(repo, self.run_id, SETUP_ALIAS, ["init"])
                h.configure_sandbox_remote(repo, SETUP_ALIAS)
            self._teardown_repo = repo
        return self._teardown_repo

    def reconcile_intent(self, intent: h.SandboxIntent):
        pid = self.project_id
        if intent.operation in {"create_ref", "update_ref"} and intent.ref:
            branch = intent.ref.removeprefix("refs/heads/")
            data = self.setup_api.get_branch(pid, branch)
            if data is None:
                outcome = "absent" if intent.operation == "create_ref" else "unknown"
                return h.ReconcileResult(outcome=outcome)
            head = _branch_head(data)
            if data.get("protected") is True:
                return h.ReconcileResult(outcome="unknown")
            if head == intent.expected_result:
                return h.ReconcileResult(outcome="confirmed", head=head)
            if intent.operation == "update_ref" and head == intent.expected_prior:
                return h.ReconcileResult(outcome="absent")
            return h.ReconcileResult(outcome="unknown")
        if intent.operation == "delete_ref" and intent.ref:
            branch = intent.ref.removeprefix("refs/heads/")
            data = self.setup_api.get_branch(pid, branch)
            if data is None:
                return h.ReconcileResult(outcome="confirmed")
            if intent.expected_prior and _branch_head(data) == intent.expected_prior:
                return h.ReconcileResult(outcome="absent")
            return h.ReconcileResult(outcome="unknown")
        if (
            intent.operation == "create_mr"
            and intent.source_branch
            and intent.target_branch
            and intent.marker
        ):
            try:
                mr = _find_owned_mr(
                    self.setup_api,
                    pid,
                    source_branch=intent.source_branch,
                    target_branch=intent.target_branch,
                    marker=intent.marker,
                )
            except Exception:
                return h.ReconcileResult(outcome="unknown")
            if mr is None:
                return h.ReconcileResult(outcome="absent")
            return h.ReconcileResult(outcome="confirmed", mr=mr)
        if intent.operation in {"merge_mr", "close_mr"} and intent.mr_iid:
            mr = self.setup_api.get_merge_request(pid, intent.mr_iid)
            if not isinstance(mr, dict):
                return h.ReconcileResult(outcome="unknown")
            state = str(mr.get("state") or "").strip().lower()
            if intent.operation == "merge_mr":
                if state == "merged":
                    return h.ReconcileResult(outcome="confirmed", mr=mr)
                if state in {"opened", "open"}:
                    return h.ReconcileResult(outcome="absent")
                return h.ReconcileResult(outcome="unknown")
            if state in {"closed", "merged"}:
                return h.ReconcileResult(outcome="confirmed", mr=mr)
            if state in {"opened", "open"}:
                return h.ReconcileResult(outcome="absent")
            return h.ReconcileResult(outcome="unknown")
        return h.ReconcileResult(outcome="unknown")

    def get_merge_request(self, iid: int):
        return self.setup_api.get_merge_request(self.project_id, iid)

    def close_merge_request(self, iid: int) -> None:
        self.setup_api.close_merge_request(self.project_id, iid)

    def ref_exists(self, ref: str) -> bool:
        if not ref.startswith("refs/heads/"):
            raise h.AuthorizationError("only run-owned branch refs are tracked")
        branch = ref.removeprefix("refs/heads/")
        return self.setup_api.get_branch(self.project_id, branch) is not None

    def delete_ref(self, ref: str) -> None:
        repo = self._repo()
        h.configure_sandbox_remote(repo, SETUP_ALIAS)
        h.run_git_ssh(
            repo,
            self.run_id,
            SETUP_ALIAS,
            ["push", "origin", f":{ref}"],
            timeout=90,
        )


@pytest.fixture
def sandbox_run(tmp_path):
    h.authorize_opt_in("live_e2e")
    try:
        credentials = h.load_live_credentials(h.TOKEN_KEYS)
    except h.LiveSkip as exc:
        pytest.skip(str(exc))
    missing = [key for key in h.TOKEN_KEYS if key not in credentials]
    if missing:
        pytest.skip("missing required sandbox credentials: " + ", ".join(missing))
    primary_api = h.GitLabRest(credentials["API_TEST_TOKEN"])
    setup_api = h.GitLabRest(credentials["API_E2E_TEST_SA_TOKEN"])
    try:
        auth = h.authorize_sandbox(
            primary_api=primary_api,
            setup_api=setup_api,
        )
    except h.LiveSkip as exc:
        pytest.skip(str(exc))
    except (h.AuthorizationError, h.GitLabRequestError, h.LiveCheckError) as exc:
        pytest.fail(f"sandbox preflight failed: {exc}", pytrace=False)
    run_id = h.make_run_id("e2e")
    started_at = datetime.datetime.now(datetime.timezone.utc)
    backend = _LiveBackend(run_id, auth, primary_api, setup_api, tmp_path)
    return _SandboxRun(
        auth=auth,
        primary_api=primary_api,
        setup_api=setup_api,
        backend=backend,
        run_id=run_id,
        started_at=started_at,
    )


def _configured_tokens(required: h.Secret) -> list[h.Secret]:
    tokens: dict[str, h.Secret] = {required.reveal(): required}
    try:
        loaded = h.load_live_credentials(h.TOKEN_KEYS)
    except h.LiveSkip:
        loaded = {}
    for secret in loaded.values():
        tokens.setdefault(secret.reveal(), secret)
    return list(tokens.values())


def _branch_head(data) -> str | None:
    if not isinstance(data, dict):
        return None
    commit = data.get("commit")
    if not isinstance(commit, dict):
        return None
    head = commit.get("id")
    if not isinstance(head, str) or not FULL_SHA_RE.match(head):
        return None
    return head


def _rows_for_sha(rows, sha: str):
    return [row for row in rows if row.short_sha and sha.startswith(row.short_sha)]


def _event_branch(event) -> str:
    push = event.get("push_data") if isinstance(event, dict) else None
    ref = None
    if isinstance(push, dict):
        ref = push.get("ref")
    if not isinstance(ref, str) or not ref:
        ref = event.get("target_title") if isinstance(event, dict) else None
    if not isinstance(ref, str):
        return ""
    if ref.startswith("refs/heads/"):
        return ref.removeprefix("refs/heads/")
    return ref


def _is_deletion_marker(push, event) -> bool:
    action_name = str(event.get("action_name") or "").strip().lower()
    push_action = (
        str(push.get("action") or "").strip().lower() if isinstance(push, dict) else ""
    )
    return action_name in {"deleted", "removed"} or push_action in {
        "deleted",
        "removed",
    }


def _events_window(run: _SandboxRun) -> tuple[str, str]:
    day = run.started_at.date()
    return (
        (day - datetime.timedelta(days=2)).isoformat(),
        (day + datetime.timedelta(days=3)).isoformat(),
    )


def _fetch_events(run: _SandboxRun) -> list[dict]:
    after, before = _events_window(run)
    return run.primary_api.list_events(after=after, before=before)


def _match_push_event(
    event: dict,
    project_id: int,
    branch: str,
    *,
    commit_from: str,
    commit_to: str,
) -> bool:
    if event.get("project_id") != project_id:
        return False
    push = event.get("push_data")
    if not isinstance(push, dict):
        return False
    if _event_branch(event) != branch:
        return False
    if _is_deletion_marker(push, event):
        return False
    return push.get("commit_from") == commit_from and push.get("commit_to") == commit_to


def _wait_for_branch_push(
    run: _SandboxRun,
    branch: str,
    *,
    prior_tip: str,
    new_tip: str,
    timeout_s: float = 90.0,
) -> list[dict]:
    matches = h.poll_bounded(
        lambda: [
            event
            for event in _fetch_events(run)
            if _match_push_event(
                event,
                run.auth.project_id,
                branch,
                commit_from=prior_tip,
                commit_to=new_tip,
            )
        ],
        bool,
        timeout_s=timeout_s,
        poll_interval_s=2.0,
        message="expected push event did not appear in Activity",
    )
    matches.sort(key=h.event_utc_timestamp)
    return matches


def _match_deletion_event(
    event: dict,
    project_id: int,
    branch: str,
    prior_tip: str,
) -> bool:
    if event.get("project_id") != project_id:
        return False
    if _event_branch(event) != branch:
        return False
    push = event.get("push_data")
    if not _is_deletion_marker(push, event):
        return False
    if isinstance(push, dict):
        commit_from = push.get("commit_from", push.get("before"))
        if isinstance(commit_from, str) and commit_from and commit_from != prior_tip:
            return False
    return True


def _wait_for_deletion_event(
    run: _SandboxRun,
    branch: str,
    prior_tip: str,
    *,
    timeout_s: float = 90.0,
) -> dict:
    matches = h.poll_bounded(
        lambda: [
            event
            for event in _fetch_events(run)
            if _match_deletion_event(event, run.auth.project_id, branch, prior_tip)
        ],
        bool,
        timeout_s=timeout_s,
        poll_interval_s=2.0,
        message="expected deletion event did not appear in Activity",
    )
    matches.sort(key=h.event_utc_timestamp)
    return matches[0]


def _is_zero_sha(value) -> bool:
    return isinstance(value, str) and bool(value) and set(value) == {"0"}


def _deletion_evidence_problem(event: dict) -> str | None:
    push = event.get("push_data")
    if not isinstance(push, dict):
        return "insufficient: missing push_data metadata"
    action = str(push.get("action") or "").strip().lower()
    action_name = str(event.get("action_name") or "").strip().lower()
    before = push.get("commit_from", push.get("before"))
    after = push.get("commit_to", push.get("after"))
    commit_count = push.get("commit_count")
    contradictory = False
    insufficient = False
    if action not in {"removed", "deleted"} or action_name not in {
        "deleted",
        "removed",
    }:
        contradictory = True
    if after not in (None, "") and not _is_zero_sha(after):
        contradictory = True
    if isinstance(commit_count, int) and not isinstance(commit_count, bool):
        if commit_count != 0:
            contradictory = True
    else:
        insufficient = True
    if _is_zero_sha(before) or not (
        isinstance(before, str) and FULL_SHA_RE.match(before)
    ):
        insufficient = True
    if contradictory:
        return "contradictory: deletion metadata conflicts with a no-op deletion"
    if insufficient:
        return "insufficient: deletion metadata cannot verify a prior tip/no-op"
    return None


def _invoke_kuper(
    *,
    token: h.Secret,
    window: h.ReportingWindow,
    run_dir: Path,
    excludes=(),
    aliases=(),
    report: bool,
    timeout_s: float = 180.0,
) -> h.GuardedRun:
    run_dir.mkdir(parents=True, exist_ok=True)
    config_dir = run_dir / "private-config"
    with h.private_config_file(
        config_dir, token, excludes=excludes, aliases=aliases
    ) as config_path:
        args = [
            "--instance",
            h.GITLAB_ORIGIN,
            "--start-date",
            window.start_label,
            "--end-date",
            window.end_label,
            "--config",
            str(config_path),
        ]
        if report:
            args.append("--report")
        return h.run_guarded_kuper(
            args,
            allowed_origin=h.GITLAB_ORIGIN,
            run_dir=run_dir,
            timeout_s=timeout_s,
        )


def _checked_summary(
    guarded: h.GuardedRun, tokens: list[h.Secret]
) -> h.TerminalSummary:
    h.assert_no_token_leaks(guarded.text_channels(), tokens)
    h.assert_guard_clean(guarded)
    return h.parse_terminal_summary(guarded.stdout)


def _check_report_artifact(
    guarded: h.GuardedRun,
    summary: h.TerminalSummary,
    run_dir: Path,
    window: h.ReportingWindow,
    tokens: list[h.Secret],
) -> str:
    h.assert_no_token_leaks(guarded.text_channels(), tokens)
    h.assert_guard_clean(guarded)
    if summary.coverage_status not in {"complete", "incomplete"}:
        raise h.LiveCheckError("terminal coverage status is missing")
    if not summary.report_path:
        raise h.LiveCheckError("the announced report path is missing")
    report_file = Path(summary.report_path).resolve()
    expected_dir = run_dir.resolve()
    if report_file.parent != expected_dir:
        raise h.LiveCheckError("announced report path is outside the run directory")
    reports = list(run_dir.glob("commit_report_*.html"))
    if len(reports) != 1 or reports[0].resolve() != report_file:
        raise h.LiveCheckError(
            "expected exactly one fresh report matching the announced path"
        )
    report_private = h.PrivateText(report_file.read_text(encoding="utf-8"))
    h.assert_no_token_leaks({**guarded.text_channels(), "html": report_private}, tokens)
    report_html = report_private.reveal()
    if not report_html.lstrip().lower().startswith("<!doctype html>"):
        raise h.LiveCheckError("report is not a valid local HTML document")
    if "</html>" not in report_html or "<h1>" not in report_html:
        raise h.LiveCheckError("report document structure is incomplete")
    if PLACEHOLDER_RE.search(report_html):
        raise h.LiveCheckError("report contains unresolved template placeholders")
    if h.report_notice(report_html) != h.spec_notice():
        raise h.LiveCheckError(
            "rendered notice does not match the feature spec character-for-character"
        )
    if f"Coverage status:</strong> {summary.coverage_status}" not in report_html:
        raise h.LiveCheckError(
            "report coverage status does not agree with the terminal"
        )
    expected_terminal_period = f"{window.start_label} to {window.end_label} (UTC)"
    if summary.period != expected_terminal_period:
        raise h.LiveCheckError(
            "terminal report period does not agree with the selected UTC window"
        )
    expected_header_period = (
        f"<strong>Period:</strong> {window.start_label} – {window.end_label}"
    )
    if expected_header_period not in report_html:
        raise h.LiveCheckError(
            "report header period does not agree with the selected UTC window"
        )
    end_boundary = (window.end_date + datetime.timedelta(days=1)).isoformat()
    expected_footer_period = (
        f"<strong>Period (UTC):</strong> "
        f"{window.start_label} 00:00:00 – {end_boundary} 00:00:00 UTC"
    )
    if expected_footer_period not in report_html:
        raise h.LiveCheckError(
            "report technical footer period does not agree with the selected UTC window"
        )
    if '<div class="commit">' in report_html:
        raise h.LiveCheckError("report contains superseded commit markup")
    effective_rows = h.reconcile_report_rows(summary, report_html)
    summary.rows = effective_rows
    if report_html.count('<article class="commit">') != len(effective_rows):
        raise h.LiveCheckError(
            "report commit markup does not agree with the resolved rows"
        )
    for row in summary.rows:
        if not row.short_sha or row.short_sha not in report_html:
            raise h.LiveCheckError("a terminal commit row is missing from the report")
        escaped_url = html.escape(row.url, quote=True)
        if escaped_url not in report_html:
            raise h.LiveCheckError("a terminal commit source link is missing")
    if summary.coverage_status == "complete":
        if summary.rows:
            if summary.verified_zero:
                raise h.LiveCheckError("verified zero contradicts commit rows")
            if EMPTY_RESULT_TEXT in report_html:
                raise h.LiveCheckError(
                    "report claims verified zero while commit rows exist"
                )
        else:
            if not summary.verified_zero:
                raise h.LiveCheckError(
                    "verified zero terminal message is missing for an empty report"
                )
            if EMPTY_RESULT_TEXT not in report_html:
                raise h.LiveCheckError("report lacks the verified-zero message")
            if 'id="expand-all"' in report_html:
                raise h.LiveCheckError(
                    "empty report should not expose commit detail controls"
                )
    else:
        if summary.verified_zero:
            raise h.LiveCheckError("incomplete result must not claim verified zero")
        if EMPTY_RESULT_TEXT in report_html:
            raise h.LiveCheckError(
                "incomplete report must not contain the verified-zero message"
            )
        if not summary.gaps:
            raise h.LiveCheckError("incomplete result has no known gaps")
        if "Coverage gaps:" not in report_html:
            raise h.LiveCheckError("incomplete report lacks coverage gaps")
        for gap_line in summary.gaps:
            if html.escape(gap_line, quote=True) not in report_html:
                raise h.LiveCheckError(
                    "a terminal coverage gap is missing from the report"
                )
    return report_html


def _git_actor_name(email: str) -> str:
    return email.split("@", 1)[0] or "kuper-e2e"


def _init_repo(run: _SandboxRun, repo: Path, alias: str, email: str) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    h.run_git_ssh(repo, run.run_id, alias, ["init"])
    h.configure_sandbox_remote(repo, alias)
    h.run_git_ssh(
        repo,
        run.run_id,
        alias,
        ["config", "user.name", _git_actor_name(email)],
    )
    h.run_git_ssh(repo, run.run_id, alias, ["config", "user.email", email])


def _head_sha(repo: Path, run: _SandboxRun, alias: str) -> str:
    sha = h.run_git_ssh(repo, run.run_id, alias, ["rev-parse", "HEAD"])
    if not FULL_SHA_RE.match(sha):
        raise h.LiveCheckError("local HEAD is not a full commit SHA")
    return sha


def _commit_files(
    repo: Path,
    run: _SandboxRun,
    alias: str,
    *,
    files: dict[str, str],
    message: str,
    author_email: str,
    author_date: str | None = None,
    committer_email: str | None = None,
    committer_date: str | None = None,
) -> str:
    for relative, content in files.items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    h.run_git_ssh(repo, run.run_id, alias, ["add", "-A"])
    extra = {
        "GIT_AUTHOR_NAME": _git_actor_name(author_email),
        "GIT_AUTHOR_EMAIL": author_email,
        "GIT_COMMITTER_NAME": _git_actor_name(committer_email or author_email),
        "GIT_COMMITTER_EMAIL": committer_email or author_email,
    }
    if author_date:
        extra["GIT_AUTHOR_DATE"] = author_date
    if committer_date:
        extra["GIT_COMMITTER_DATE"] = committer_date
    h.run_git_ssh(
        repo,
        run.run_id,
        alias,
        ["commit", "-m", message],
        extra_env=extra,
    )
    return _head_sha(repo, run, alias)


def _assert_branch_absent(run: _SandboxRun, branch: str) -> None:
    project = run.primary_api.get_project_by_id(run.auth.project_id)
    default_branch = (
        project.get("default_branch") if isinstance(project, dict) else None
    )
    h.validate_new_branch_target(
        branch,
        run_id=run.run_id,
        default_branch=default_branch,
        get_branch=lambda name: run.primary_api.get_branch(run.auth.project_id, name),
        protected_refs=("refs/heads/main", "refs/heads/master"),
    )


def _create_owned_branch(
    run: _SandboxRun,
    case: h.SandboxCase,
    repo: Path,
    alias: str,
    branch: str,
    *,
    marker: str,
    timeout_s: float = 120.0,
) -> str:
    pid = run.auth.project_id
    _assert_branch_absent(run, branch)
    ref = f"refs/heads/{branch}"
    tip = _head_sha(repo, run, alias)
    intent = case.ledger.record_intent(
        "create_ref", ref=ref, expected_result=tip, marker=marker
    )

    def submit() -> None:
        h.configure_sandbox_remote(repo, alias)
        h.run_git_ssh(
            repo,
            run.run_id,
            alias,
            ["push", "origin", f"refs/heads/{branch}:{ref}"],
            timeout=90,
        )

    def confirm() -> str:
        data = run.primary_api.get_branch(pid, branch)
        if data is None:
            return "absent"
        if data.get("protected") is True:
            raise h.LiveCheckError("sandbox branch unexpectedly became protected")
        return "confirmed" if _branch_head(data) == tip else "unknown"

    h.submit_once(
        case.ledger,
        intent,
        submit,
        confirm,
        expected="confirmed",
        timeout_s=timeout_s,
        poll_interval_s=2.0,
    )
    case.ledger.claim_branch(
        ref,
        intent_id=intent.intent_id,
        ownership_evidence="push created the new ref at the expected tip",
        head=tip,
        marker=marker,
    )
    return tip


def _advance_owned_branch(
    run: _SandboxRun,
    case: h.SandboxCase,
    repo: Path,
    alias: str,
    branch: str,
    *,
    prior_tip: str,
    marker: str,
    timeout_s: float = 120.0,
) -> str:
    pid = run.auth.project_id
    ref = f"refs/heads/{branch}"
    h.validate_owned_branch_write(
        ref,
        run_id=run.run_id,
        expected_tip=prior_tip,
        get_branch=lambda name: run.primary_api.get_branch(pid, name),
        protected_refs=("refs/heads/main", "refs/heads/master"),
    )
    new_tip = _head_sha(repo, run, alias)
    if new_tip == prior_tip or not FULL_SHA_RE.match(new_tip):
        raise h.LiveCheckError("advancing push requires a distinct nonzero tip")
    intent = case.ledger.record_intent(
        "update_ref",
        ref=ref,
        expected_prior=prior_tip,
        expected_result=new_tip,
        marker=marker,
    )

    def submit() -> None:
        h.configure_sandbox_remote(repo, alias)
        h.run_git_ssh(
            repo,
            run.run_id,
            alias,
            ["push", "origin", f"refs/heads/{branch}:{ref}"],
            timeout=90,
        )

    def confirm() -> str:
        data = run.primary_api.get_branch(pid, branch)
        if data is None:
            return "unknown"
        if data.get("protected") is True:
            raise h.LiveCheckError("sandbox branch unexpectedly became protected")
        return "confirmed" if _branch_head(data) == new_tip else "unknown"

    h.submit_once(
        case.ledger,
        intent,
        submit,
        confirm,
        expected="confirmed",
        timeout_s=timeout_s,
        poll_interval_s=2.0,
    )
    case.ledger.claim_branch(
        ref,
        intent_id=intent.intent_id,
        ownership_evidence=(f"fast-forward push confirmed {prior_tip} to {new_tip}"),
        head=new_tip,
        marker=marker,
    )
    return new_tip


def _delete_owned_branch(
    run: _SandboxRun,
    case: h.SandboxCase,
    repo: Path,
    alias: str,
    branch: str,
    *,
    prior_tip: str,
    timeout_s: float = 120.0,
) -> None:
    pid = run.auth.project_id
    ref = f"refs/heads/{branch}"
    h.validate_owned_branch_write(
        ref,
        run_id=run.run_id,
        expected_tip=prior_tip,
        get_branch=lambda name: run.primary_api.get_branch(pid, name),
        protected_refs=("refs/heads/main", "refs/heads/master"),
    )
    intent = case.ledger.record_intent(
        "delete_ref",
        ref=ref,
        expected_prior=prior_tip,
        marker=case.marker("delete"),
    )

    def submit() -> None:
        h.configure_sandbox_remote(repo, alias)
        h.run_git_ssh(
            repo,
            run.run_id,
            alias,
            ["push", "origin", f":{ref}"],
            timeout=90,
        )

    def confirm() -> str:
        data = run.primary_api.get_branch(pid, branch)
        return "confirmed" if data is None else "unknown"

    h.submit_once(
        case.ledger,
        intent,
        submit,
        confirm,
        expected="confirmed",
        timeout_s=timeout_s,
        poll_interval_s=2.0,
    )


def _mr_text(mr: dict) -> str:
    return f"{mr.get('title') or ''}\n{mr.get('description') or ''}"


def _mr_matches(
    mr: dict,
    *,
    source_branch: str,
    target_branch: str,
    marker: str,
) -> bool:
    if mr.get("source_branch") != source_branch:
        return False
    if mr.get("target_branch") != target_branch:
        return False
    return marker in _mr_text(mr)


def _find_owned_mr(
    api: h.GitLabRest,
    project_id: int,
    *,
    source_branch: str,
    target_branch: str,
    marker: str,
) -> dict | None:
    merge_requests = api.list_merge_requests(
        project_id,
        source_branch=source_branch,
        target_branch=target_branch,
    )
    matches = [
        mr
        for mr in merge_requests
        if _mr_matches(
            mr,
            source_branch=source_branch,
            target_branch=target_branch,
            marker=marker,
        )
    ]
    if len(matches) > 1:
        raise h.LiveCheckError(
            "more than one merge request matched the unique run marker"
        )
    return matches[0] if matches else None


def _create_owned_mr(
    run: _SandboxRun,
    case: h.SandboxCase,
    *,
    source_branch: str,
    target_branch: str,
    marker: str,
    title_suffix: str,
    squash: bool = False,
    timeout_s: float = 120.0,
) -> dict:
    pid = run.auth.project_id
    intent = case.ledger.record_intent(
        "create_mr",
        source_branch=source_branch,
        target_branch=target_branch,
        marker=marker,
    )
    title = f"[{marker}] {title_suffix}"
    description = f"Automated KUPer live E2E run marker: {marker}"
    ack: dict[str, object] = {}
    found: dict[str, dict] = {}

    def submit() -> None:
        ack["response"] = run.primary_api.create_merge_request(
            pid,
            source_branch,
            target_branch,
            title,
            description,
            squash=squash,
        )

    def confirm() -> str:
        mr = None
        response = ack.get("response")
        iid = response.get("iid") if isinstance(response, dict) else None
        if isinstance(iid, int) and not isinstance(iid, bool) and iid > 0:
            candidate = run.primary_api.get_merge_request(pid, iid)
            if isinstance(candidate, dict) and _mr_matches(
                candidate,
                source_branch=source_branch,
                target_branch=target_branch,
                marker=marker,
            ):
                mr = candidate
        if mr is None:
            mr = _find_owned_mr(
                run.primary_api,
                pid,
                source_branch=source_branch,
                target_branch=target_branch,
                marker=marker,
            )
        if mr is None:
            return "absent"
        if _mr_matches(
            mr,
            source_branch=source_branch,
            target_branch=target_branch,
            marker=marker,
        ):
            found["mr"] = mr
            return "confirmed"
        return "unknown"

    h.submit_once(
        case.ledger,
        intent,
        submit,
        confirm,
        expected="confirmed",
        timeout_s=timeout_s,
        poll_interval_s=2.0,
    )
    mr = found.get("mr")
    if not isinstance(mr, dict):
        raise h.LiveCheckError("confirmed merge request details were unavailable")
    iid = mr.get("iid")
    if not isinstance(iid, int) or isinstance(iid, bool) or iid <= 0:
        raise h.LiveCheckError("merge request IID is missing after creation")
    case.ledger.claim_mr(
        iid,
        intent_id=intent.intent_id,
        ownership_evidence="fresh read matched exact marker and branches",
        marker=marker,
        source_branch=source_branch,
        target_branch=target_branch,
        state=str(mr.get("state") or "opened"),
    )
    return mr


def _mergeable(mr: dict) -> bool:
    detailed = mr.get("detailed_merge_status")
    if isinstance(detailed, str) and detailed:
        return detailed.lower() == "mergeable"
    merge_status = mr.get("merge_status")
    if isinstance(merge_status, str) and merge_status:
        return merge_status.lower() == "can_be_merged"
    return False


def _merge_request_head(mr: dict) -> str | None:
    diff_refs = mr.get("diff_refs")
    if isinstance(diff_refs, dict):
        head_sha = diff_refs.get("head_sha")
        if isinstance(head_sha, str) and FULL_SHA_RE.match(head_sha):
            return head_sha
    sha = mr.get("sha")
    if isinstance(sha, str) and FULL_SHA_RE.match(sha):
        return sha
    return None


def _ready_mr(run: _SandboxRun, pid: int, iid: int, source_head: str) -> dict | None:
    mr = run.primary_api.get_merge_request(pid, iid)
    if not isinstance(mr, dict):
        return None
    state = str(mr.get("state") or "").strip().lower()
    if state not in {"opened", "open"}:
        raise h.LiveCheckError(
            "merge request changed state before the merge could be submitted"
        )
    if _merge_request_head(mr) != source_head:
        raise h.LiveCheckError(
            "merge request source head changed while waiting for mergeability"
        )
    return mr if _mergeable(mr) else None


def _merge_owned_mr(
    run: _SandboxRun,
    case: h.SandboxCase,
    iid: int,
    *,
    source_branch: str,
    target_branch: str,
    marker: str,
    squash: bool,
    timeout_s: float = 150.0,
) -> tuple[str, list[str], dict]:
    pid = run.auth.project_id
    source_data = run.primary_api.get_branch(pid, source_branch)
    target_data = run.primary_api.get_branch(pid, target_branch)
    if source_data is None or target_data is None:
        raise h.LiveCheckError("merge branches are missing before merge")
    if source_data.get("protected") is True or target_data.get("protected") is True:
        raise h.LiveCheckError("merge target or source is unexpectedly protected")
    source_head = _branch_head(source_data)
    target_head = _branch_head(target_data)
    if source_head is None or target_head is None:
        raise h.LiveCheckError("merge branch heads are unavailable")

    mr_ready = h.poll_bounded(
        lambda: _ready_mr(run, pid, iid, source_head),
        bool,
        timeout_s=timeout_s,
        poll_interval_s=2.0,
        message="merge request did not become mergeable within the deadline",
    )
    if not isinstance(mr_ready, dict) or not _mr_matches(
        mr_ready,
        source_branch=source_branch,
        target_branch=target_branch,
        marker=marker,
    ):
        raise h.LiveCheckError("merge request identity changed before merge")
    source_sha = _merge_request_head(mr_ready)
    if source_sha != source_head:
        raise h.LiveCheckError(
            "merge source SHA does not match the verified source branch tip"
        )
    intent = case.ledger.record_intent(
        "merge_mr",
        source_branch=source_branch,
        target_branch=target_branch,
        expected_prior="opened",
        expected_result=marker,
        marker=marker,
        mr_iid=iid,
    )
    found: dict[str, dict] = {}

    def submit() -> None:
        run.primary_api.merge_merge_request(pid, iid, source_sha, squash=squash)

    def confirm() -> str:
        fresh = run.primary_api.get_merge_request(pid, iid)
        if not isinstance(fresh, dict):
            return "unknown"
        if not _mr_matches(
            fresh,
            source_branch=source_branch,
            target_branch=target_branch,
            marker=marker,
        ):
            return "unknown"
        state = str(fresh.get("state") or "").strip().lower()
        if state == "merged":
            sha = (
                fresh.get("squash_commit_sha")
                if squash
                else fresh.get("merge_commit_sha")
            )
            if isinstance(sha, str) and FULL_SHA_RE.match(sha):
                found["mr"] = fresh
                return "confirmed"
            return "unknown"
        if state in {"opened", "open"}:
            return "absent"
        return "unknown"

    h.submit_once(
        case.ledger,
        intent,
        submit,
        confirm,
        expected="confirmed",
        timeout_s=timeout_s,
        poll_interval_s=2.0,
    )
    merged = found.get("mr")
    if not isinstance(merged, dict):
        raise h.LiveCheckError("confirmed merge request details were unavailable")
    result_sha = (
        merged.get("squash_commit_sha") if squash else merged.get("merge_commit_sha")
    )
    if not isinstance(result_sha, str) or not FULL_SHA_RE.match(result_sha):
        raise h.LiveCheckError(
            "merged merge request lacks the expected result commit identifier"
        )
    merged_by = merged.get("merged_by")
    if isinstance(merged_by, dict) and merged_by.get("id") != run.auth.primary_user_id:
        raise h.LiveCheckError("merge was not recorded for the expected primary actor")
    commit = run.primary_api.get_commit(pid, result_sha)
    parent_ids = commit.get("parent_ids")
    if not isinstance(parent_ids, list) or not all(
        isinstance(item, str) and FULL_SHA_RE.match(item) for item in parent_ids
    ):
        raise h.LiveCheckError("merged result commit parents are unavailable")
    if squash and parent_ids != [target_head]:
        raise h.LiveCheckError(
            "squash result must be a single-parent commit on the target tip"
        )
    if not squash and (
        len(parent_ids) < 2 or set(parent_ids) != {target_head, source_head}
    ):
        raise h.LiveCheckError(
            "regular merge result is not the confirmed multi-parent merge"
        )
    resource = case.ledger.resources.get(("mr", f"!{iid}"))
    if resource is not None:
        resource.state = "merged"
    return result_sha, parent_ids, merged


def _all_commits_in_range(
    run: _SandboxRun, base_tip: str, source_tip: str
) -> list[str]:
    """Walk verified parents from the source tip back to the base tip."""
    commits: list[str] = []
    current = source_tip
    seen: set[str] = set()
    while current and current != base_tip:
        if current in seen or not FULL_SHA_RE.match(current):
            raise h.LiveCheckError(
                "independent commit walk could not verify the source range"
            )
        seen.add(current)
        evidence = run.primary_api.get_commit(run.auth.project_id, current)
        commits.append(current)
        author_email = str(evidence.get("author_email") or "").lower()
        if author_email != run.auth.primary_email.lower():
            raise h.LiveCheckError(
                "independent evidence does not confirm an eligible original author"
            )
        parents = evidence.get("parent_ids")
        if not isinstance(parents, list) or len(parents) != 1:
            raise h.LiveCheckError(
                "independent commit walk is not a linear source branch"
            )
        current = parents[0]
    if current != base_tip:
        raise h.LiveCheckError("independent commit walk did not reach the base tip")
    return list(reversed(commits))


# --- Offline loopback subprocess case --------------------------------------


@pytest.mark.e2e
def test_cli_accepts_end_date_in_real_subprocess(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text('token: "dummy-token"\nexcludes: []\n', encoding="utf-8")

    def responder(method, path, headers, body):
        return 503, {"Content-Type": "application/json"}, b"{}"

    date_arg = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    with h.LoopbackServer(responder) as server:
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--instance",
                server.url,
                "--start-date",
                date_arg,
                "--end-date",
                date_arg,
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    assert result.returncode != 0
    assert "Error: date must be YYYY-MM-DD" not in result.stderr
    assert "Error: end-date must be on or after start-date" not in result.stderr
    assert "Error: Could not fetch user profile" in result.stderr


@pytest.mark.e2e
def test_report_artifact_check_accepts_redesigned_layout_period_and_footer(tmp_path):
    from kuper.gitlab_activity import KuperOutput

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    sha = "a" * 40
    url = f"https://gitlab.example/team/repo/-/commit/{sha}"
    report_file = run_dir / "commit_report_dev_1.html"
    rows = [
        {
            "sha": sha,
            "short_sha": sha[:8],
            "repo_name": "team/repo",
            "branch": "main",
            "date": "2026-12-23 10:00",
            "message": "Qualifying commit",
            "url": url,
            "diff": "",
            "detail": "not_requested",
        }
    ]
    report_meta = {
        "report_status": "complete",
        "report_status_class": "ok",
        "report_period": "2026-12-23 – 2026-12-23",
        "report_period_exact": "2026-12-23 00:00:00 – 2026-12-24 00:00:00 UTC",
        "report_generated": "2026-12-24 12:00 UTC",
        "report_account": "dev@example.com",
        "report_instance": "https://gitlab.example",
        "report_detail": "optional diffs not requested",
        "report_zero": "",
        "report_gaps": "",
    }
    KuperOutput().generate_report(
        rows,
        "Commit Report for dev@example.com - Period: 2026-12-23 to 2026-12-23",
        str(report_file),
        report_meta=report_meta,
        secret="artifact-token-0001",
    )
    summary = h.TerminalSummary(
        period="2026-12-23 to 2026-12-23 (UTC)",
        coverage_status="complete",
        report_path=str(report_file),
        rows=(),
        gaps=(),
        verified_zero=False,
        report_urls=(url,),
    )
    guarded = h.GuardedRun(returncode=0, installed=True, violation=False)
    window = h.ReportingWindow(datetime.date(2026, 12, 23), datetime.date(2026, 12, 23))
    tokens = [h.Secret("artifact-token-0001")]

    report_html = _check_report_artifact(guarded, summary, run_dir, window, tokens)

    assert '<article class="commit">' in report_html
    assert "<strong>Period:</strong> 2026-12-23 – 2026-12-23" in report_html
    assert (
        "<strong>Period (UTC):</strong> "
        "2026-12-23 00:00:00 – 2026-12-24 00:00:00 UTC" in report_html
    )

    legacy_markup = report_html.replace(
        '<article class="commit">', '<div class="commit">'
    ).replace("</article>", "</div>")
    report_file.write_text(legacy_markup, encoding="utf-8")
    with pytest.raises(h.LiveCheckError):
        _check_report_artifact(guarded, summary, run_dir, window, tokens)


# --- Read-only live smoke (operator-owned; run only with approval) ---------


@pytest.mark.live_e2e_readonly
def test_live_readonly_report_smoke(readonly_token, tmp_path):
    tokens = _configured_tokens(readonly_token)
    try:
        window = h.resolve_read_only_window()
    except h.WindowError as exc:
        pytest.fail(f"read-only window rejected before network activity: {exc}")
    run_dir = tmp_path / "readonly-run"
    guarded = _invoke_kuper(
        token=readonly_token,
        window=window,
        run_dir=run_dir,
        report=True,
    )
    summary = _checked_summary(guarded, tokens)
    assert guarded.returncode == 0, "read-only smoke must exit 0"
    h.assert_verified_complete(summary)
    if summary.period != (f"{window.start_label} to {window.end_label} (UTC)"):
        raise h.LiveCheckError(
            "read-only terminal period does not match the selected UTC window"
        )
    if not guarded.requests:
        raise h.LiveCheckError("read-only smoke produced no GET request trace")
    _check_report_artifact(guarded, summary, run_dir, window, tokens)


# --- Sandbox live cases (operator-owned; run only with approval) -----------


@pytest.mark.live_e2e
def test_live_e2e_ordinary_push_uses_activity_range(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "ordinary-push"
    repo = tmp_path / "repo-ordinary-push"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    primary_author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    control_author_date = (
        run.started_at.date() - datetime.timedelta(days=15)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        branch_one = case.branch_name("carrier-one")
        branch_two = case.branch_name("carrier-two")
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", branch_one])
        control_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"artifacts/control.txt": "control\n"},
            message=f"[{run.run_id}] pre-existing control commit",
            author_email=run.auth.primary_email,
            author_date=control_author_date,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            branch_one,
            marker=case.marker("branch-one"),
        )
        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["checkout", "-b", branch_two, control_tip],
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            branch_two,
            marker=case.marker("branch-two"),
        )
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", branch_one])
        run_tip_one = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"artifacts/run.txt": "qualifying commit\n"},
            message=f"[{run.run_id}] qualifying push commit",
            author_email=run.auth.primary_email,
            author_date=primary_author_date,
            committer_date=committer_date,
        )
        run_tip = _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            branch_one,
            prior_tip=control_tip,
            marker=case.marker("push-one"),
        )
        if run_tip != run_tip_one:
            raise h.LiveCheckError("local push tip did not match HEAD")
        events_one = _wait_for_branch_push(
            run,
            branch_one,
            prior_tip=control_tip,
            new_tip=run_tip,
        )
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", branch_two])
        run_tip_two = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"artifacts/run.txt": "qualifying commit\n"},
            message=f"[{run.run_id}] qualifying push commit",
            author_email=run.auth.primary_email,
            author_date=primary_author_date,
            committer_date=committer_date,
        )
        if run_tip_two != run_tip:
            raise h.LiveCheckError(
                "repeated qualifying sighting did not produce the same commit"
            )
        _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            branch_two,
            prior_tip=control_tip,
            marker=case.marker("push-two"),
        )
        events_two = _wait_for_branch_push(
            run,
            branch_two,
            prior_tip=control_tip,
            new_tip=run_tip,
        )

        observed = events_one + events_two
        earliest = min(h.event_utc_timestamp(event) for event in observed)
        window = h.window_from_observed_timestamps(
            [event["created_at"] for event in observed],
            now=run.started_at,
        ).validate(now=run.started_at)
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=tmp_path / "ordinary-push-run",
            aliases=(),
            report=False,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("verified complete push report must exit 0")
        if not any(record.endpoint_kind == "events" for record in guarded.requests):
            raise h.LiveCheckError("Activity was never requested by the collector")
        expected_range = f"{control_tip}..{run_tip}"
        if not any(
            record.endpoint_kind == "commits"
            and record.project_id == pid
            and record.commit_range == expected_range
            for record in guarded.requests
        ):
            raise h.LiveCheckError(
                "collector did not use the exact observed before..after range"
            )
        rows = _rows_for_sha(summary.rows, run_tip)
        if len(rows) != 1:
            raise h.LiveCheckError(
                "qualifying run commit must appear exactly once on repeated evidence"
            )
        if _rows_for_sha(summary.rows, control_tip):
            raise h.LiveCheckError(
                "pre-existing control commit must not be counted from branch history"
            )
        expected_minute = earliest.strftime("%Y-%m-%d %H:%M")
        if rows[0].date != expected_minute:
            raise h.LiveCheckError(
                "reported date must match the earliest observed push UTC minute"
            )
        commit = run.primary_api.get_commit(pid, run_tip)
        if commit.get("parent_ids") != [control_tip]:
            raise h.LiveCheckError(
                "independent commit evidence does not match the observed range"
            )
        author_email = str(commit.get("author_email") or "").lower()
        if author_email != run.auth.primary_email.lower():
            raise h.LiveCheckError(
                "independent commit author evidence does not match the primary actor"
            )


@pytest.mark.live_e2e
def test_live_e2e_regular_merge_excludes_generated_commit(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "regular-merge"
    repo = tmp_path / "repo-regular-merge"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        target_branch = case.branch_name("target")
        source_branch = case.branch_name("source")
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", target_branch])
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"merge/base.txt": "base\n"},
            message=f"[{run.run_id}] merge base",
            author_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            target_branch,
            marker=case.marker("target"),
        )
        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["checkout", "-b", source_branch, base_tip],
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            source_branch,
            marker=case.marker("source-base"),
        )
        original_one = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"merge/original-one.txt": "one\n"},
            message=f"[{run.run_id}] original one",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_date=committer_date,
        )
        original_two = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"merge/original-two.txt": "two\n"},
            message=f"[{run.run_id}] original two",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_date=committer_date,
        )
        source_tip = _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            source_branch,
            prior_tip=base_tip,
            marker=case.marker("originals-push"),
        )
        if source_tip != original_two:
            raise h.LiveCheckError("source push tip did not match HEAD")
        events = _wait_for_branch_push(
            run,
            source_branch,
            prior_tip=base_tip,
            new_tip=source_tip,
        )
        marker = case.marker("merge")
        mr = _create_owned_mr(
            run,
            case,
            source_branch=source_branch,
            target_branch=target_branch,
            marker=marker,
            title_suffix="regular merge evidence",
        )
        iid = mr["iid"]
        merge_sha, parents, merged = _merge_owned_mr(
            run,
            case,
            iid,
            source_branch=source_branch,
            target_branch=target_branch,
            marker=marker,
            squash=False,
        )
        if len(parents) != 2 or set(parents) != {base_tip, source_tip}:
            raise h.LiveCheckError(
                "regular merge result is not the confirmed multi-parent merge"
            )
        window = h.window_from_observed_timestamps(
            [event["created_at"] for event in events],
            now=run.started_at,
        )
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=tmp_path / "regular-merge-run",
            report=False,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("verified complete merge report must exit 0")
        for original in (original_one, original_two):
            if len(_rows_for_sha(summary.rows, original)) != 1:
                raise h.LiveCheckError(
                    "eligible original contribution must appear exactly once"
                )
            evidence = run.primary_api.get_commit(pid, original)
            evidence_author = str(evidence.get("author_email") or "").lower()
            if evidence_author != run.auth.primary_email.lower():
                raise h.LiveCheckError(
                    "independent evidence does not confirm original authorship"
                )
        if _rows_for_sha(summary.rows, merge_sha):
            raise h.LiveCheckError(
                "generated multi-parent merge commit must receive no credit"
            )
        if any(merge_sha in row.url for row in summary.rows):
            raise h.LiveCheckError("merge commit leaked into a credited row")
        if not isinstance(merged, dict):
            raise h.LiveCheckError("merged merge request metadata unavailable")
        merge_author = str(
            run.primary_api.get_commit(pid, merge_sha).get("author_email") or ""
        ).lower()
        if merge_author != run.auth.primary_email.lower():
            raise h.LiveCheckError(
                "independent evidence does not confirm the merger authored the "
                "generated merge commit"
            )


@pytest.mark.live_e2e
def test_live_e2e_squash_merge_uses_commit_scoped_lookup(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "squash-merge"
    repo = tmp_path / "repo-squash-merge"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        target_branch = case.branch_name("target")
        source_branch = case.branch_name("source")
        carrier_branch = case.branch_name("carrier")
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", target_branch])
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"squash/base.txt": "base\n"},
            message=f"[{run.run_id}] squash base",
            author_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            target_branch,
            marker=case.marker("target"),
        )
        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["checkout", "-b", source_branch, base_tip],
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            source_branch,
            marker=case.marker("source-base"),
        )
        first_original = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"squash/original.txt": "original one\n"},
            message=f"[{run.run_id}] squash original one",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_date=committer_date,
        )
        original_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"squash/original-two.txt": "original two\n"},
            message=f"[{run.run_id}] squash original two",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_date=committer_date,
        )
        source_tip = _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            source_branch,
            prior_tip=base_tip,
            marker=case.marker("originals-push"),
        )
        if source_tip != original_tip:
            raise h.LiveCheckError("squash source push tip did not match HEAD")
        source_events = _wait_for_branch_push(
            run,
            source_branch,
            prior_tip=base_tip,
            new_tip=source_tip,
        )
        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["checkout", "-b", carrier_branch, base_tip],
        )
        carrier_prior = _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            carrier_branch,
            marker=case.marker("carrier"),
        )
        if carrier_prior != base_tip:
            raise h.LiveCheckError("carrier branch did not start at the first parent")
        marker = case.marker("squash")
        mr = _create_owned_mr(
            run,
            case,
            source_branch=source_branch,
            target_branch=target_branch,
            marker=marker,
            title_suffix="squash merge evidence",
            squash=True,
        )
        iid = mr["iid"]
        squash_sha, parents, merged = _merge_owned_mr(
            run,
            case,
            iid,
            source_branch=source_branch,
            target_branch=target_branch,
            marker=marker,
            squash=True,
        )
        if len(parents) != 1 or parents[0] != base_tip:
            raise h.LiveCheckError(
                "squash result is not the confirmed single-parent generated commit"
            )
        squash_commit = run.primary_api.get_commit(pid, squash_sha)
        squash_author = str(squash_commit.get("author_email") or "").lower()
        if squash_author != run.auth.primary_email.lower():
            raise h.LiveCheckError(
                "squash result author is not the MR-author collection account"
            )
        h.configure_sandbox_remote(repo, SETUP_ALIAS)
        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            [
                "fetch",
                "origin",
                f"refs/heads/{target_branch}:"
                f"refs/{h.BRANCH_PREFIX}/{run.run_id}/squash-result",
            ],
            timeout=90,
        )
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", carrier_branch])
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["reset", "--hard", squash_sha])
        carrier_tip = _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            carrier_branch,
            prior_tip=carrier_prior,
            marker=case.marker("carrier-push"),
        )
        if carrier_tip != squash_sha:
            raise h.LiveCheckError(
                "carrier push did not publish the exact squash result"
            )
        carrier_events = _wait_for_branch_push(
            run,
            carrier_branch,
            prior_tip=carrier_prior,
            new_tip=carrier_tip,
        )
        commit_mrs = run.primary_api.get_commit_merge_requests(pid, squash_sha)
        matching = [
            item
            for item in commit_mrs
            if item.get("squash_commit_sha") == squash_sha and item.get("iid") == iid
        ]
        if not matching:
            raise h.LiveCheckError(
                "commit-scoped MR lookup did not identify the generated squash commit"
            )
        observed = source_events + carrier_events
        window = h.window_from_observed_timestamps(
            [event["created_at"] for event in observed],
            now=run.started_at,
        )
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=tmp_path / "squash-merge-run",
            report=False,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("verified complete squash report must exit 0")
        if not any(
            record.endpoint_kind == "commit_merge_requests"
            and record.project_id == pid
            and record.commit == squash_sha
            for record in guarded.requests
        ):
            raise h.LiveCheckError(
                "collector did not request commit-scoped MR classification for "
                "the generated squash SHA"
            )
        if any(
            record.endpoint_kind == "merge_request_by_path"
            for record in guarded.requests
        ):
            raise h.LiveCheckError(
                "fallback detail lookup must not run when the commit-scoped "
                "merge-request list is non-empty"
            )
        original_commits = _all_commits_in_range(run, base_tip, source_tip)
        if first_original not in original_commits or not original_commits:
            raise h.LiveCheckError(
                "independent evidence found no eligible squash originals"
            )
        for original in original_commits:
            if len(_rows_for_sha(summary.rows, original)) != 1:
                raise h.LiveCheckError(
                    "eligible squash original must appear exactly once"
                )
        if _rows_for_sha(summary.rows, squash_sha):
            raise h.LiveCheckError(
                "generated squash result must receive no contribution credit"
            )
        if any(squash_sha in row.url for row in summary.rows):
            raise h.LiveCheckError("squash result leaked into a credited row")
        if not isinstance(merged, dict):
            raise h.LiveCheckError("merged squash merge request metadata unavailable")


@pytest.mark.live_e2e
def test_live_e2e_branch_deletion_uses_recorded_outcome(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "branch-deletion"
    repo = tmp_path / "repo-branch-deletion"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        branch = case.branch_name("deleted")
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", branch])
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"deletion/base.txt": "base\n"},
            message=f"[{run.run_id}] deletion base",
            author_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            branch,
            marker=case.marker("branch"),
        )
        run_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"deletion/run.txt": "run commit\n"},
            message=f"[{run.run_id}] deletion-case push",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_date=committer_date,
        )
        pushed_tip = _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            branch,
            prior_tip=base_tip,
            marker=case.marker("push"),
        )
        if pushed_tip != run_tip:
            raise h.LiveCheckError("deletion case push tip did not match HEAD")
        push_events = _wait_for_branch_push(
            run,
            branch,
            prior_tip=base_tip,
            new_tip=pushed_tip,
        )
        _delete_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            branch,
            prior_tip=pushed_tip,
        )
        deletion_event = _wait_for_deletion_event(run, branch, pushed_tip)
        problem = _deletion_evidence_problem(deletion_event)
        observed_times = [event["created_at"] for event in push_events]
        observed_times.append(deletion_event["created_at"])
        window = h.window_from_observed_timestamps(observed_times, now=run.started_at)
        run_dir = tmp_path / "branch-deletion-run"
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=run_dir,
            report=True,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        _check_report_artifact(guarded, summary, run_dir, window, tokens)
        trace_projects = {
            record.project_id
            for record in guarded.requests
            if record.project_id is not None
        }
        if trace_projects - {pid}:
            raise h.LiveCheckError(
                "collector broadened its scan beyond the recorded project"
            )
        rows = _rows_for_sha(summary.rows, pushed_tip)
        if rows:
            earliest = min(
                h.event_utc_timestamp(event) for event in push_events
            ).strftime("%Y-%m-%d %H:%M")
            if rows[0].date != earliest:
                raise h.LiveCheckError(
                    "branch deletion case date does not match the observed push"
                )
        if problem is None:
            h.assert_verified_complete(summary)
            if guarded.returncode != 0:
                raise h.LiveCheckError(
                    "confirmed deletion with eligible push must exit 0"
                )
            if summary.gaps:
                raise h.LiveCheckError("confirmed deletion must not add coverage gaps")
            if len(rows) != 1:
                raise h.LiveCheckError(
                    "confirmed deletion must preserve eligible earlier push evidence"
                )
            if any(row.short_sha == "00000000" for row in summary.rows):
                raise h.LiveCheckError("deletion must not be credited as a push row")
        else:
            if summary.coverage_status != "incomplete":
                raise h.LiveCheckError(
                    "deletion metadata problem requires incomplete coverage: "
                    f"{problem}"
                )
            if guarded.returncode == 0:
                raise h.LiveCheckError("incomplete deletion outcome must not exit 0")
            if summary.verified_zero:
                raise h.LiveCheckError(
                    "incomplete deletion outcome must not claim verified zero"
                )
            if not summary.gaps:
                raise h.LiveCheckError(
                    "incomplete deletion outcome must record the scoped gap"
                )
            if not any("deletion" in gap.lower() for gap in summary.gaps):
                raise h.LiveCheckError(
                    "recorded gap does not match the deletion metadata problem"
                )


@pytest.mark.live_e2e
def test_live_e2e_explicit_alias_configuration(sandbox_run, tmp_path):
    run = sandbox_run
    if run.auth.alias_email is None:
        pytest.skip(
            "KUPER_E2E_AUTHOR_EMAIL is required for the alias configuration case"
        )
    alias = run.auth.alias_email
    pid = run.auth.project_id
    case_name = "explicit-config"
    repo = tmp_path / "repo-explicit-config"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    committer_date = run.started_at.replace(microsecond=0).isoformat()
    alias_author_date = (
        run.started_at.date() - datetime.timedelta(days=7)
    ).isoformat() + "T09:00:00+00:00"

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        branch = case.branch_name("alias")
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", branch])
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"alias/base.txt": "base\n"},
            message=f"[{run.run_id}] alias base",
            author_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            branch,
            marker=case.marker("branch"),
        )
        alias_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"alias/commit.txt": "alias authored\n"},
            message=f"[{run.run_id}] alias-authored commit",
            author_email=alias,
            author_date=alias_author_date,
            committer_date=committer_date,
        )
        pushed_tip = _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            branch,
            prior_tip=base_tip,
            marker=case.marker("push"),
        )
        if pushed_tip != alias_tip:
            raise h.LiveCheckError("alias push tip did not match HEAD")
        events = _wait_for_branch_push(
            run,
            branch,
            prior_tip=base_tip,
            new_tip=alias_tip,
        )
        evidence = run.primary_api.get_commit(pid, alias_tip)
        evidence_author = str(evidence.get("author_email") or "").lower()
        if evidence_author != alias.lower():
            raise h.LiveCheckError(
                "independent evidence does not confirm the alias-authored commit"
            )
        window = h.window_from_observed_timestamps(
            [event["created_at"] for event in events],
            now=run.started_at,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]

        with_alias = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=tmp_path / "alias-with",
            aliases=(alias,),
            report=False,
        )
        with_alias_summary = _checked_summary(with_alias, tokens)
        h.assert_verified_complete(with_alias_summary)
        if with_alias.returncode != 0:
            raise h.LiveCheckError("alias-enabled collection must exit 0")
        if len(_rows_for_sha(with_alias_summary.rows, alias_tip)) != 1:
            raise h.LiveCheckError(
                "alias-authored commit must be found with author_emails"
            )

        without_alias = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=tmp_path / "alias-without",
            aliases=(),
            report=False,
        )
        without_alias_summary = _checked_summary(without_alias, tokens)
        h.assert_verified_complete(without_alias_summary)
        if without_alias.returncode != 0:
            raise h.LiveCheckError("alias-disabled collection must exit 0")
        if _rows_for_sha(without_alias_summary.rows, alias_tip):
            raise h.LiveCheckError(
                "alias-authored commit must not be credited without the alias"
            )

        zero_dir = tmp_path / "alias-excluded"
        zero_run = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=zero_dir,
            excludes=(h.SANDBOX_PATH,),
            aliases=(alias,),
            report=True,
        )
        zero_summary = _checked_summary(zero_run, tokens)
        h.assert_verified_complete(zero_summary)
        if zero_run.returncode != 0:
            raise h.LiveCheckError("verified-zero exclusion run must exit 0")
        if not zero_summary.verified_zero or zero_summary.rows:
            raise h.LiveCheckError(
                "excluded sandbox must produce a verified zero result"
            )
        if zero_summary.gaps:
            raise h.LiveCheckError(
                "verified-zero exclusion result must not record unrelated gaps"
            )
        zero_html = _check_report_artifact(
            zero_run, zero_summary, zero_dir, window, tokens
        )
        if EMPTY_RESULT_TEXT not in zero_html:
            raise h.LiveCheckError(
                "verified-zero report lacks the exact empty-result message"
            )
        if '<article class="commit">' in zero_html:
            raise h.LiveCheckError("verified-zero report contains commit rows")


@pytest.mark.live_e2e
def test_live_e2e_sandbox_subprocess_output_hygiene(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "subprocess-output"
    repo = tmp_path / "repo-subprocess-output"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        branch = case.branch_name("report")
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", branch])
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"output/base.txt": "base\n"},
            message=f"[{run.run_id}] output base",
            author_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            branch,
            marker=case.marker("branch"),
        )
        known_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"output/known.txt": "known commit\n"},
            message=f"[{run.run_id}] known qualifying commit",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_date=committer_date,
        )
        pushed_tip = _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            branch,
            prior_tip=base_tip,
            marker=case.marker("push"),
        )
        if pushed_tip != known_tip:
            raise h.LiveCheckError("sandbox output push tip did not match HEAD")
        events = _wait_for_branch_push(
            run,
            branch,
            prior_tip=base_tip,
            new_tip=known_tip,
        )
        window = h.window_from_observed_timestamps(
            [event["created_at"] for event in events],
            now=run.started_at,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        run_dir = tmp_path / "subprocess-output-run"
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=run_dir,
            aliases=(),
            report=True,
        )
        h.assert_no_token_leaks(guarded.text_channels(), tokens)
        h.assert_guard_clean(guarded)
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("sandbox report run must exit 0")
        if summary.period != (f"{window.start_label} to {window.end_label} (UTC)"):
            raise h.LiveCheckError("sandbox terminal summary period mismatch")
        report_html = _check_report_artifact(guarded, summary, run_dir, window, tokens)
        h.assert_no_token_leaks(
            {**guarded.text_channels(), "html": h.PrivateText(report_html)}, tokens
        )
        known_rows = _rows_for_sha(summary.rows, known_tip)
        if len(known_rows) != 1:
            raise h.LiveCheckError(
                "known qualifying commit must appear in the sandbox report"
            )
        if known_tip[:8] not in report_html or known_tip not in report_html:
            raise h.LiveCheckError(
                "report does not contain the known qualifying commit"
            )


@pytest.mark.live_e2e
def test_live_e2e_branch_creation_span_and_reference_fallback(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "branch-creation-span"
    repo = tmp_path / "repo-branch-creation-span"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()
    span_length = 25

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        target_branch = case.branch_name("target")
        source_branch = case.branch_name("source")
        span_branch = case.branch_name("span")
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"span/base.txt": "base\n"},
            message=f"[{run.run_id}] branch span base",
            author_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", target_branch])
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            target_branch,
            marker=case.marker("target"),
        )
        h.run_git_ssh(
            repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", source_branch, base_tip]
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            source_branch,
            marker=case.marker("source"),
        )
        mr = _create_owned_mr(
            run,
            case,
            source_branch=source_branch,
            target_branch=target_branch,
            marker=case.marker("reference-mr"),
            title_suffix="branch creation reference MR",
        )
        mr_iid = mr.get("iid")
        if not isinstance(mr_iid, int) or isinstance(mr_iid, bool) or mr_iid <= 0:
            raise h.LiveCheckError("run-owned merge request iid is unavailable")
        project = run.primary_api.get_project_by_id(pid)
        project_path = (
            project.get("path_with_namespace") if isinstance(project, dict) else None
        )
        if not isinstance(project_path, str) or not project_path:
            raise h.LiveCheckError("sandbox project path is unavailable")
        if project_path != run.auth.sandbox_path:
            raise h.LiveCheckError("sandbox project path does not match authorization")

        h.run_git_ssh(
            repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", span_branch, base_tip]
        )
        commit_ids: list[str] = []
        for index in range(span_length):
            message = f"[{run.run_id}] span commit {index}"
            if index == 0:
                message += f"\n\nSee merge request {project_path}!{mr_iid}"
            commit_ids.append(
                _commit_files(
                    repo,
                    run,
                    SETUP_ALIAS,
                    files={f"span/commit-{index}.txt": f"{index}\n"},
                    message=message,
                    author_email=run.auth.primary_email,
                    author_date=author_date,
                    committer_date=committer_date,
                )
            )
        span_tip = commit_ids[-1]
        created_tip = _create_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            span_branch,
            marker=case.marker("span"),
        )
        if created_tip != span_tip:
            raise h.LiveCheckError("span push tip did not match HEAD")

        def _matches_span_event(event: dict) -> bool:
            if event.get("project_id") != pid:
                return False
            if _event_branch(event) != span_branch:
                return False
            push = event.get("push_data")
            if not isinstance(push, dict):
                return False
            if _is_deletion_marker(push, event):
                return False
            return push.get("commit_to") == span_tip

        matches = h.poll_bounded(
            lambda: [
                event for event in _fetch_events(run) if _matches_span_event(event)
            ],
            bool,
            timeout_s=90.0,
            poll_interval_s=2.0,
            message="expected branch-creation push event did not appear in Activity",
        )
        matches.sort(key=h.event_utc_timestamp)
        creation_event = matches[0]
        push = creation_event["push_data"]
        action = str(push.get("action") or "").strip().lower()
        if action != "created":
            raise h.LiveCheckError(
                "branch-creation push event was not reported as created"
            )
        commit_from = push.get("commit_from")
        if commit_from not in (None, "") and not _is_zero_sha(commit_from):
            raise h.LiveCheckError(
                "branch-creation push event carried an unexpected previous commit"
            )
        declared_count = push.get("commit_count")
        if (
            isinstance(declared_count, bool)
            or not isinstance(declared_count, int)
            or declared_count != span_length
        ):
            raise h.LiveCheckError(
                "branch-creation push event did not declare the pushed span count"
            )

        window = h.window_from_observed_timestamps(
            [creation_event["created_at"]], now=run.started_at
        ).validate(now=run.started_at)
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=tmp_path / "branch-creation-span-run",
            report=False,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("verified branch-creation span report must exit 0")
        if not any(record.endpoint_kind == "events" for record in guarded.requests):
            raise h.LiveCheckError("Activity was never requested by the collector")
        independent = _all_commits_in_range(run, base_tip, span_tip)
        if len(independent) != span_length or set(independent) != set(commit_ids):
            raise h.LiveCheckError(
                "independent evidence does not match the created span commits"
            )
        expected_minute = h.event_utc_timestamp(creation_event).strftime(
            "%Y-%m-%d %H:%M"
        )
        for commit_id in commit_ids:
            rows = _rows_for_sha(summary.rows, commit_id)
            if len(rows) != 1:
                raise h.LiveCheckError(
                    "each created span commit must appear exactly once"
                )
            if rows[0].date != expected_minute:
                raise h.LiveCheckError(
                    "span commit date must match the observed creation push minute"
                )
        detail_reads = [
            record
            for record in guarded.requests
            if record.endpoint_kind == "merge_request_by_path"
        ]
        if len(detail_reads) != 1:
            raise h.LiveCheckError(
                "expected exactly one cached detail read for the single referenced "
                "merge request and none for non-referenced commits"
            )


@pytest.mark.live_e2e
def test_live_e2e_force_push_history_rewrite(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "force-push-rewrite"
    repo = tmp_path / "repo-force-push-rewrite"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        branch = case.branch_name("history")
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"history/base.txt": "base\n"},
            message=f"[{run.run_id}] history base",
            author_email=run.auth.setup_email,
            committer_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            branch,
            marker=case.marker("history-base"),
        )
        project = run.primary_api.get_project_by_id(pid)
        project_path = (
            project.get("path_with_namespace") if isinstance(project, dict) else None
        )
        if not isinstance(project_path, str) or not project_path:
            raise h.LiveCheckError("sandbox project path is unavailable")
        if project_path != run.auth.sandbox_path:
            raise h.LiveCheckError("sandbox project path does not match authorization")

        first_tip = _commit_files(
            repo,
            run,
            PRIMARY_ALIAS,
            files={"history/first.txt": "first\n"},
            message=f"[{run.run_id}] first authored tip",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_email=run.auth.primary_email,
            committer_date=committer_date,
        )
        _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            branch,
            prior_tip=base_tip,
            marker=case.marker("history-first"),
        )
        first_events = _wait_for_branch_push(
            run, branch, prior_tip=base_tip, new_tip=first_tip
        )
        first_event = first_events[0]

        h.run_git_ssh(
            repo,
            run.run_id,
            PRIMARY_ALIAS,
            ["checkout", "-b", "rewritten-line", base_tip],
        )
        rewritten_tip = _commit_files(
            repo,
            run,
            PRIMARY_ALIAS,
            files={"history/rewritten.txt": "rewritten\n"},
            message=f"[{run.run_id}] divergent rewritten tip",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_email=run.auth.primary_email,
            committer_date=committer_date,
        )
        ref = f"refs/heads/{branch}"
        h.validate_owned_branch_write(
            ref,
            run_id=run.run_id,
            expected_tip=first_tip,
            get_branch=lambda name: run.primary_api.get_branch(pid, name),
            protected_refs=("refs/heads/main", "refs/heads/master"),
        )
        intent = case.ledger.record_intent(
            "update_ref",
            ref=ref,
            expected_prior=first_tip,
            expected_result=rewritten_tip,
            marker=case.marker("history-rewrite"),
        )

        def submit_force() -> None:
            h.configure_sandbox_remote(repo, PRIMARY_ALIAS)
            h.force_push_owned_branch(
                repo,
                run.run_id,
                PRIMARY_ALIAS,
                branch,
                expected_tip=first_tip,
                timeout=90,
            )

        def confirm_force() -> str:
            data = run.primary_api.get_branch(pid, branch)
            return "confirmed" if _branch_head(data) == rewritten_tip else "unknown"

        h.submit_once(
            case.ledger,
            intent,
            submit_force,
            confirm_force,
            expected="confirmed",
            timeout_s=120.0,
            poll_interval_s=2.0,
        )
        case.ledger.claim_branch(
            ref,
            intent_id=intent.intent_id,
            ownership_evidence=(f"force push confirmed {first_tip} to {rewritten_tip}"),
            head=rewritten_tip,
            marker=case.marker("history-rewrite"),
        )
        second_events = _wait_for_branch_push(
            run, branch, prior_tip=first_tip, new_tip=rewritten_tip
        )
        rewrite_event = second_events[0]
        if not FULL_SHA_RE.match(
            run.primary_api.get_commit(pid, first_tip).get("id", "")
        ):
            raise h.LiveCheckError("previous tip evidence is unavailable after rewrite")

        window = h.window_from_observed_timestamps(
            [first_event["created_at"], rewrite_event["created_at"]],
            now=run.started_at,
        ).validate(now=run.started_at)
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=tmp_path / "force-push-rewrite-run",
            report=True,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("history-rewrite report must exit 0")
        if not any(record.endpoint_kind == "events" for record in guarded.requests):
            raise h.LiveCheckError("Activity was never requested by the collector")
        if not any(
            record.endpoint_kind == "commits"
            and record.commit_range == f"{rewritten_tip}..{first_tip}"
            for record in guarded.requests
        ):
            raise h.LiveCheckError(
                "reverse-range rewrite evidence was not requested by the collector"
            )
        report_html = _check_report_artifact(
            guarded, summary, tmp_path / "force-push-rewrite-run", window, tokens
        )
        first_rows = _rows_for_sha(summary.rows, first_tip)
        if len(first_rows) != 1:
            raise h.LiveCheckError(
                "previously pushed commit must remain exactly once after rewrite"
            )
        expected_first_minute = h.event_utc_timestamp(first_event).strftime(
            "%Y-%m-%d %H:%M"
        )
        if first_rows[0].date != expected_first_minute:
            raise h.LiveCheckError(
                "retained commit date must match the earliest qualifying push minute"
            )
        if len(_rows_for_sha(summary.rows, rewritten_tip)) != 1:
            raise h.LiveCheckError(
                "rewritten tip commit must appear exactly once in the report"
            )
        advisory_line = f"ADVISORY [history_rewrite] {project_path} @ {branch}: 1"
        if advisory_line not in guarded.stdout:
            raise h.LiveCheckError(
                "terminal output is missing the expected history_rewrite advisory"
            )
        if (
            advisory_line not in report_html
            or 'class="advisory-section"' not in report_html
        ):
            raise h.LiveCheckError(
                "HTML report is missing the expected history_rewrite advisory section"
            )
        if 'class="coverage-alert"' in report_html:
            raise h.LiveCheckError(
                "complete advisory report unexpectedly contains a coverage-gap alert"
            )


@pytest.mark.live_e2e
def test_live_e2e_rewritten_third_party_commit(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "rewritten-third-party"
    repo = tmp_path / "repo-rewritten-third-party"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        branch = case.branch_name("third-party")
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"third-party/base.txt": "base\n"},
            message=f"[{run.run_id}] third-party base",
            author_email=run.auth.setup_email,
            committer_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            branch,
            marker=case.marker("third-party-base"),
        )
        project = run.primary_api.get_project_by_id(pid)
        project_path = (
            project.get("path_with_namespace") if isinstance(project, dict) else None
        )
        if not isinstance(project_path, str) or not project_path:
            raise h.LiveCheckError("sandbox project path is unavailable")
        if project_path != run.auth.sandbox_path:
            raise h.LiveCheckError("sandbox project path does not match authorization")

        rewritten_tip = _commit_files(
            repo,
            run,
            PRIMARY_ALIAS,
            files={"third-party/rewritten.txt": "rewritten\n"},
            message=f"[{run.run_id}] third-party authored rewrite",
            author_email=run.auth.setup_email,
            author_date=author_date,
            committer_email=run.auth.primary_email,
            committer_date=committer_date,
        )
        _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            branch,
            prior_tip=base_tip,
            marker=case.marker("third-party-rewrite"),
        )
        events = _wait_for_branch_push(
            run, branch, prior_tip=base_tip, new_tip=rewritten_tip
        )
        push_event = events[0]
        evidence = run.primary_api.get_commit(pid, rewritten_tip)
        author_email = str(evidence.get("author_email") or "")
        committer_email = str(evidence.get("committer_email") or "")
        if (
            author_email.lower() == run.auth.primary_email.lower()
            or committer_email.lower() != run.auth.primary_email.lower()
        ):
            raise h.LiveCheckError(
                "independent commit evidence does not show a rewritten third-party commit"
            )

        window = h.window_from_observed_timestamps(
            [push_event["created_at"]], now=run.started_at
        ).validate(now=run.started_at)
        run_dir = tmp_path / "rewritten-third-party-run"
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=run_dir,
            aliases=(),
            report=True,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("rewritten third-party report must exit 0")
        if not any(record.endpoint_kind == "events" for record in guarded.requests):
            raise h.LiveCheckError("Activity was never requested by the collector")
        report_html = _check_report_artifact(guarded, summary, run_dir, window, tokens)
        if _rows_for_sha(summary.rows, rewritten_tip):
            raise h.LiveCheckError(
                "rewritten third-party commit must never appear as a credited row"
            )
        advisory_line = (
            "ADVISORY [rewritten_third_party_commits] " f"{project_path} @ {branch}: 1"
        )
        if advisory_line not in guarded.stdout:
            raise h.LiveCheckError(
                "terminal output is missing the rewritten_third_party_commits advisory"
            )
        if (
            advisory_line not in report_html
            or 'class="advisory-section"' not in report_html
        ):
            raise h.LiveCheckError(
                "HTML report is missing the rewritten_third_party_commits advisory section"
            )
        if not summary.rows:
            if not summary.verified_zero or EMPTY_RESULT_TEXT not in report_html:
                raise h.LiveCheckError(
                    "verified-zero rewritten third-party report lacks the zero-match message"
                )
        if (
            'class="coverage-alert"' in report_html
            and summary.coverage_status == "complete"
        ):
            raise h.LiveCheckError(
                "complete rewritten third-party report contains a coverage-gap alert"
            )


@pytest.mark.live_e2e
def test_live_e2e_cherry_pick_content_deduplication(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "cherry-pick-dedup"
    repo = tmp_path / "repo-cherry-pick-dedup"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        origin_branch = case.branch_name("cherry-origin")
        target_branch = case.branch_name("cherry-target")
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"cherry/base.txt": "base\n"},
            message=f"[{run.run_id}] cherry base",
            author_email=run.auth.setup_email,
            committer_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", origin_branch])
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            origin_branch,
            marker=case.marker("cherry-origin"),
        )
        original_tip = _commit_files(
            repo,
            run,
            PRIMARY_ALIAS,
            files={"cherry/change.txt": "same content\n"},
            message=f"[{run.run_id}] original cherry source",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_email=run.auth.primary_email,
            committer_date=committer_date,
        )
        _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            origin_branch,
            prior_tip=base_tip,
            marker=case.marker("cherry-original"),
        )
        origin_events = _wait_for_branch_push(
            run, origin_branch, prior_tip=base_tip, new_tip=original_tip
        )
        origin_event = origin_events[0]

        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["checkout", "-b", target_branch, base_tip],
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            target_branch,
            marker=case.marker("cherry-target"),
        )
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["cherry-pick", original_tip])
        cherry_tip = _head_sha(repo, run, SETUP_ALIAS)
        if cherry_tip == original_tip or not FULL_SHA_RE.match(cherry_tip):
            raise h.LiveCheckError("cherry-pick did not create a distinct full SHA")
        _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            target_branch,
            prior_tip=base_tip,
            marker=case.marker("cherry-target-advance"),
        )
        target_events = _wait_for_branch_push(
            run, target_branch, prior_tip=base_tip, new_tip=cherry_tip
        )
        target_event = target_events[0]

        project = run.primary_api.get_project_by_id(pid)
        project_path = (
            project.get("path_with_namespace") if isinstance(project, dict) else None
        )
        if not isinstance(project_path, str) or not project_path:
            raise h.LiveCheckError("sandbox project path is unavailable")
        if project_path != run.auth.sandbox_path:
            raise h.LiveCheckError("sandbox project path does not match authorization")
        window = h.window_from_observed_timestamps(
            [origin_event["created_at"], target_event["created_at"]],
            now=run.started_at,
        ).validate(now=run.started_at)
        run_dir = tmp_path / "cherry-pick-dedup-run"
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=run_dir,
            aliases=(),
            report=True,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("cherry-pick dedup report must exit 0")
        if not any(record.endpoint_kind == "events" for record in guarded.requests):
            raise h.LiveCheckError("Activity was never requested by the collector")
        expected_branch = min(origin_branch, target_branch)
        expected_sha = original_tip if expected_branch == origin_branch else cherry_tip
        if (
            len(summary.rows) != 1
            or len(_rows_for_sha(summary.rows, expected_sha)) != 1
        ):
            raise h.LiveCheckError(
                "cherry-pick duplicate content must collapse to one representative row"
            )
        expected_minute = h.event_utc_timestamp(origin_event).strftime("%Y-%m-%d %H:%M")
        row = summary.rows[0]
        if row.date != expected_minute:
            raise h.LiveCheckError(
                "merged cherry-pick row must use the earliest qualifying push minute"
            )
        advisory_line = (
            f"ADVISORY [duplicate_content_merged] {project_path} @ "
            f"{expected_branch}: 1"
        )
        report_html = _check_report_artifact(guarded, summary, run_dir, window, tokens)
        if advisory_line not in guarded.stdout or advisory_line not in report_html:
            raise h.LiveCheckError(
                "terminal and HTML reports must show the cherry-pick duplicate advisory"
            )
        diff_reads = [
            record.commit
            for record in guarded.requests
            if record.endpoint_kind == "commit_diff"
        ]
        if sorted(diff_reads) != sorted([original_tip, cherry_tip]):
            raise h.LiveCheckError(
                "each unique cherry-pick commit must have exactly one diff read"
            )


@pytest.mark.live_e2e
def test_live_e2e_rebase_content_deduplication_shifted_hunks(sandbox_run, tmp_path):
    run = sandbox_run
    pid = run.auth.project_id
    case_name = "rebase-dedup"
    repo = tmp_path / "repo-rebase-dedup"
    _init_repo(run, repo, SETUP_ALIAS, run.auth.setup_email)
    author_date = (
        run.started_at.date() - datetime.timedelta(days=10)
    ).isoformat() + "T12:00:00+00:00"
    committer_date = run.started_at.replace(microsecond=0).isoformat()
    base_lines = "\n".join(f"line {index}" for index in range(1, 11)) + "\n"
    changed_lines = (
        "\n".join(
            "changed line" if index == 8 else f"line {index}" for index in range(1, 11)
        )
        + "\n"
    )

    with h.SandboxCase(
        case_name,
        run_id=run.run_id,
        project_id=pid,
        backend=run.backend,
        protected_refs=("refs/heads/main", "refs/heads/master"),
    ) as case:
        origin_branch = case.branch_name("rebase-origin")
        target_base_branch = case.branch_name("rebase-base")
        rebased_branch = case.branch_name("rebase-result")
        base_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"rebase/change.txt": base_lines},
            message=f"[{run.run_id}] rebase base",
            author_email=run.auth.setup_email,
            committer_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        h.run_git_ssh(repo, run.run_id, SETUP_ALIAS, ["checkout", "-b", origin_branch])
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            origin_branch,
            marker=case.marker("rebase-origin"),
        )
        original_tip = _commit_files(
            repo,
            run,
            PRIMARY_ALIAS,
            files={"rebase/change.txt": changed_lines},
            message=f"[{run.run_id}] authored rebase source",
            author_email=run.auth.primary_email,
            author_date=author_date,
            committer_email=run.auth.primary_email,
            committer_date=committer_date,
        )
        _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            origin_branch,
            prior_tip=base_tip,
            marker=case.marker("rebase-original"),
        )
        origin_events = _wait_for_branch_push(
            run, origin_branch, prior_tip=base_tip, new_tip=original_tip
        )
        origin_event = origin_events[0]

        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["checkout", "-b", target_base_branch, base_tip],
        )
        shifted_base_lines = "header one\nheader two\n" + base_lines
        base2_tip = _commit_files(
            repo,
            run,
            SETUP_ALIAS,
            files={"rebase/change.txt": shifted_base_lines},
            message=f"[{run.run_id}] shifted rebase base",
            author_email=run.auth.setup_email,
            committer_email=run.auth.setup_email,
            committer_date=committer_date,
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            target_base_branch,
            marker=case.marker("rebase-base"),
        )
        if base2_tip != _branch_head(
            run.primary_api.get_branch(pid, target_base_branch)
        ):
            raise h.LiveCheckError("shifted rebase base branch head is unexpected")

        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["checkout", "-b", rebased_branch, base2_tip],
        )
        _create_owned_branch(
            run,
            case,
            repo,
            SETUP_ALIAS,
            rebased_branch,
            marker=case.marker("rebase-result-base"),
        )
        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["rebase", "--onto", base2_tip, base_tip, original_tip],
        )
        rebased_tip = _head_sha(repo, run, SETUP_ALIAS)
        if rebased_tip == original_tip or not FULL_SHA_RE.match(rebased_tip):
            raise h.LiveCheckError("rebase did not create a distinct full SHA")
        h.run_git_ssh(
            repo,
            run.run_id,
            SETUP_ALIAS,
            ["checkout", "-B", rebased_branch, rebased_tip],
        )
        _advance_owned_branch(
            run,
            case,
            repo,
            PRIMARY_ALIAS,
            rebased_branch,
            prior_tip=base2_tip,
            marker=case.marker("rebase-advance"),
        )
        rebased_events = _wait_for_branch_push(
            run, rebased_branch, prior_tip=base2_tip, new_tip=rebased_tip
        )
        rebased_event = rebased_events[0]

        project = run.primary_api.get_project_by_id(pid)
        project_path = (
            project.get("path_with_namespace") if isinstance(project, dict) else None
        )
        if not isinstance(project_path, str) or not project_path:
            raise h.LiveCheckError("sandbox project path is unavailable")
        if project_path != run.auth.sandbox_path:
            raise h.LiveCheckError("sandbox project path does not match authorization")
        window = h.window_from_observed_timestamps(
            [origin_event["created_at"], rebased_event["created_at"]],
            now=run.started_at,
        ).validate(now=run.started_at)
        run_dir = tmp_path / "rebase-dedup-run"
        guarded = _invoke_kuper(
            token=run.auth.primary_token,
            window=window,
            run_dir=run_dir,
            aliases=(),
            report=True,
        )
        tokens = [run.auth.primary_token, run.auth.setup_token]
        summary = _checked_summary(guarded, tokens)
        h.assert_verified_complete(summary)
        if guarded.returncode != 0:
            raise h.LiveCheckError("rebase dedup report must exit 0")
        if not any(record.endpoint_kind == "events" for record in guarded.requests):
            raise h.LiveCheckError("Activity was never requested by the collector")
        expected_branch = min(origin_branch, rebased_branch)
        expected_sha = original_tip if expected_branch == origin_branch else rebased_tip
        if (
            len(summary.rows) != 1
            or len(_rows_for_sha(summary.rows, expected_sha)) != 1
        ):
            raise h.LiveCheckError(
                "shifted-context rebase content must collapse to one representative row"
            )
        expected_minute = h.event_utc_timestamp(origin_event).strftime("%Y-%m-%d %H:%M")
        if summary.rows[0].date != expected_minute:
            raise h.LiveCheckError(
                "merged rebase row must use the earliest qualifying push minute"
            )
        advisory_line = (
            f"ADVISORY [duplicate_content_merged] {project_path} @ "
            f"{expected_branch}: 1"
        )
        report_html = _check_report_artifact(guarded, summary, run_dir, window, tokens)
        if advisory_line not in guarded.stdout or advisory_line not in report_html:
            raise h.LiveCheckError(
                "terminal and HTML reports must show the rebase duplicate advisory"
            )
        diff_reads = [
            record.commit
            for record in guarded.requests
            if record.endpoint_kind == "commit_diff"
        ]
        if sorted(diff_reads) != sorted([original_tip, rebased_tip]):
            raise h.LiveCheckError(
                "each unique rebase commit must have exactly one diff read"
            )
