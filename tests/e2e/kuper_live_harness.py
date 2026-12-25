"""Safety-critical primitives shared by opt-in live KUPer E2E tests."""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import html
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import deque
from pathlib import Path
from typing import (
    Any,
    Callable,
    Iterable,
    Iterator,
    Literal,
    Mapping,
    MutableMapping,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS_DIR = Path(__file__).resolve().parent
GITLAB_ORIGIN = "https://gitlab.com"
SANDBOX_PATH = "mrachuta-public/kuper-e2e"
OPT_IN_ENV = "KUPER_RUN_LIVE_E2E"
SANDBOX_PROJECT_ENV = "KUPER_E2E_SANDBOX_PROJECT"
SANDBOX_PROJECT_ID_ENV = "KUPER_E2E_SANDBOX_PROJECT_ID"
AUTHOR_EMAIL_ENV = "KUPER_E2E_AUTHOR_EMAIL"
READONLY_DATE_ENV = "KUPER_E2E_READONLY_DATE"
TOKEN_KEYS = ("API_TEST_TOKEN", "API_E2E_TEST_SA_TOKEN")
READONLY_TOKEN_KEY = "API_TEST_TOKEN"
MAX_LOOKBACK_DAYS = 32
MAX_PROJECT_ID_DIGITS = 18
MAX_PAGINATION_PAGE_DIGITS = 6
BRANCH_PREFIX = "kuper-e2e"
SSH_ALIASES = ("kuper-e2e-primary", "kuper-e2e-setup")
GUARD_INSTALL_EXIT = 86
_GITLAB_API_PREFIX = "/api/v4"
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_RANGE_RE = re.compile(r"^[0-9a-fA-F]{7,64}\.\.[0-9a-fA-F]{7,64}$")
_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_POSITIVE_DECIMAL_RE = re.compile(r"^[1-9][0-9]*$")
_PROXY_KEYS = {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}
_SAFE_GIT_EXTRA_ENV = {
    "GIT_AUTHOR_DATE",
    "GIT_COMMITTER_DATE",
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
}


class LiveSkip(Exception):
    """Raised when live prerequisites are absent; the caller skips safely."""


class LiveCheckError(AssertionError):
    """Raised when a live check's safety or verification condition fails."""


class AuthorizationError(ValueError):
    """Raised for an unsafe or unverified live target or identity."""


class WindowError(ValueError):
    """Raised for an invalid read-only reporting window."""


class GuardInstallError(RuntimeError):
    """Raised when the child Requests guard cannot be installed."""


class GuardViolation(RuntimeError):
    """Raised when the guard denies a request before it is sent."""


class GitLabRequestError(RuntimeError):
    """Raised for a safe, sanitized GitLab request failure."""


class GitCommandError(RuntimeError):
    """Raised for a failed constrained Git command."""


class LedgerError(ValueError):
    """Raised for invalid sandbox ledger transitions."""


class UncertainWriteError(RuntimeError):
    """Raised when a single write submission's outcome is not established."""


class WaitTimeout(RuntimeError):
    """Raised when bounded fresh-read polling expires."""


class CleanupFailureError(RuntimeError):
    """Raised when run-owned sandbox resources remain unresolved."""

    def __init__(self, report: "CleanupReport") -> None:
        self.report = report
        identifiers = "; ".join(report.unresolved) or "unresolved sandbox resources"
        super().__init__(f"cleanup unresolved: {identifiers}")


class Secret:
    """Non-printable credential carrier used only inside the harness."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("secret must be a nonblank string")
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Secret(<redacted>)"

    def __str__(self) -> str:
        return "Secret(<redacted>)"


class PrivateText:
    """Non-printable carrier for captured output checked for token leaks."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value if isinstance(value, str) else ""

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "PrivateText(<redacted>)"

    def __str__(self) -> str:
        return "PrivateText(<redacted>)"


def _utc_now(clock: Callable[[], datetime.datetime] | None = None) -> datetime.datetime:
    if clock is not None:
        now = clock()
    else:
        now = datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    return now.astimezone(datetime.timezone.utc)


def parse_dotenv_text(text: str, keys: Iterable[str] | None = None) -> dict[str, str]:
    """Parse dotenv-style text as data, retaining only requested named keys."""
    wanted = None if keys is None else {str(key) for key in keys}
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if wanted is not None and key not in wanted:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


def read_dotenv(path: Path | str, keys: Iterable[str] | None = None) -> dict[str, str]:
    """Read a dotenv file as data without executing it, keeping named keys only."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}
    return parse_dotenv_text(text, keys)


def live_opt_in_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return True only for the exact process-environment opt-in value."""
    active = os.environ if env is None else env
    return active.get(OPT_IN_ENV) == "1"


def authorize_opt_in(mode: str, env: Mapping[str, str] | None = None) -> str:
    """Gate live work on the exact opt-in before any credential or I/O step."""
    if mode not in {"live_e2e_readonly", "live_e2e"}:
        raise LiveCheckError("unsupported live test mode")
    if not live_opt_in_enabled(env):
        raise LiveSkip(f"{mode} requires KUPER_RUN_LIVE_E2E=1 opt-in")
    return "1"


def load_live_credentials(
    keys: Iterable[str] = TOKEN_KEYS,
    *,
    env: Mapping[str, str] | None = None,
    dotenv_path: Path | str | None = None,
    require_opt_in: bool = True,
) -> dict[str, Secret]:
    """Load only named live credentials, process env first, then dotenv data."""
    active = os.environ if env is None else env
    if require_opt_in:
        authorize_opt_in("live_e2e", active)
    wanted = tuple(dict.fromkeys(str(key) for key in keys))
    dotenv_values: dict[str, str] | None = None
    resolved: dict[str, Secret] = {}
    for key in wanted:
        if key in active:
            raw = active.get(key, "")
        else:
            if dotenv_values is None:
                path = REPO_ROOT / ".env" if dotenv_path is None else dotenv_path
                dotenv_values = read_dotenv(path, wanted)
            raw = dotenv_values.get(key, "")
        if isinstance(raw, str) and raw.strip():
            resolved[key] = Secret(raw)
    return resolved


def _secret_raw(secret: Secret | str) -> str:
    return secret.reveal() if isinstance(secret, Secret) else str(secret)


def _text_raw(value: str | PrivateText) -> str:
    return value.reveal() if isinstance(value, PrivateText) else value


def _leaked_channel_names(
    channels: Mapping[str, str | PrivateText],
    secrets: Iterable[Secret | str],
) -> list[str]:
    raw_secrets = [raw for raw in (_secret_raw(s) for s in secrets) if raw]
    leaked: list[str] = []
    for name, value in channels.items():
        text = _text_raw(value)
        if not isinstance(text, str):
            continue
        if any(raw in text for raw in raw_secrets):
            leaked.append(str(name))
    return leaked


def assert_no_token_leaks(
    channels: Mapping[str, str | PrivateText],
    secrets: Iterable[Secret | str],
) -> None:
    """Fail safely when any configured token occurs in text channels."""
    names = _leaked_channel_names(channels, tuple(secrets))
    if names:
        joined = ", ".join(sorted(set(names)))
        raise LiveCheckError(f"configured credential leaked in: {joined}")


SPEC_PATH = REPO_ROOT / "specs" / "006-automated-live-e2e" / "spec.md"


def spec_notice(spec_path: Path | str | None = None) -> str:
    """Return the exact FR-005 notice sourced from the feature spec."""
    path = SPEC_PATH if spec_path is None else Path(spec_path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise LiveCheckError("spec notice source could not be read") from None
    quotes = [
        stripped[1:].strip()
        for line in text.splitlines()
        if (stripped := line.lstrip()).startswith("> Niniejszy")
    ]
    if len(quotes) != 1 or not quotes[0]:
        raise LiveCheckError(
            "expected rendered notice is missing or duplicated in the spec"
        )
    return quotes[0]


def report_notice(html_report: str) -> str:
    """Return the rendered Polish notice located directly below the title."""
    if not isinstance(html_report, str):
        raise LiveCheckError("report content is unusable")
    parts = html_report.split("</h1>", 1)
    if len(parts) != 2:
        raise LiveCheckError("report title is missing")
    after_title = parts[1].lstrip()
    if not after_title.startswith("<p"):
        raise LiveCheckError("notice is not directly below the title")
    match = re.match(r'<p[^>]*\blang="pl"[^>]*>(.*?)</p>', after_title, re.DOTALL)
    if not match:
        raise LiveCheckError("rendered Polish notice is missing")
    return match.group(1).strip()


@dataclasses.dataclass(frozen=True)
class ReportingWindow:
    """Inclusive UTC date window supplied to the CLI."""

    start_date: datetime.date
    end_date: datetime.date

    def validate(self, *, now: datetime.datetime | None = None) -> "ReportingWindow":
        snapshot = _utc_now() if now is None else now.astimezone(datetime.timezone.utc)
        if self.end_date < self.start_date:
            raise WindowError("reporting window end must be on or after start")
        limit = snapshot.date() - datetime.timedelta(days=MAX_LOOKBACK_DAYS)
        if self.start_date < limit:
            raise WindowError(
                f"reporting window must start on or after {limit.isoformat()} "
                "(32 UTC calendar day limit)"
            )
        return self

    @property
    def start_label(self) -> str:
        return self.start_date.isoformat()

    @property
    def end_label(self) -> str:
        return self.end_date.isoformat()


def resolve_read_only_window(
    env: Mapping[str, str] | None = None,
    *,
    clock: Callable[[], datetime.datetime] | None = None,
) -> ReportingWindow:
    """Resolve the environment-only UTC date for the read-only smoke check."""
    active = os.environ if env is None else env
    snapshot = _utc_now(clock)
    today = snapshot.date()
    if READONLY_DATE_ENV in active:
        raw = active.get(READONLY_DATE_ENV, "")
        if not isinstance(raw, str) or not _DATE_RE.match(raw):
            raise WindowError(f"{READONLY_DATE_ENV} must be YYYY-MM-DD")
        try:
            day = datetime.date.fromisoformat(raw)
        except ValueError:
            raise WindowError(f"{READONLY_DATE_ENV} must be YYYY-MM-DD") from None
        if day > today:
            raise WindowError(f"{READONLY_DATE_ENV} must not be in the future")
        limit = today - datetime.timedelta(days=MAX_LOOKBACK_DAYS)
        if day < limit:
            raise WindowError(
                f"{READONLY_DATE_ENV} must be on or after {limit.isoformat()} "
                "(32 UTC calendar day limit)"
            )
        return ReportingWindow(day, day).validate(now=snapshot)
    previous = today - datetime.timedelta(days=1)
    return ReportingWindow(previous, previous).validate(now=snapshot)


def _parse_event_moment(value: Any) -> datetime.datetime:
    if not isinstance(value, str) or not value.strip():
        raise WindowError("observed event timestamp is missing")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        raise WindowError("observed event timestamp is invalid") from None
    if moment.tzinfo is None:
        raise WindowError("observed event timestamp must include a timezone offset")
    return moment.astimezone(datetime.timezone.utc)


def event_utc_timestamp(event: Mapping[str, Any]) -> datetime.datetime:
    """Parse an observed GitLab event timestamp into an aware UTC moment."""
    return _parse_event_moment(event.get("created_at"))


def window_from_observed_timestamps(
    timestamps: Iterable[str],
    *,
    now: datetime.datetime | None = None,
) -> ReportingWindow:
    """Derive a UTC window strictly from observed GitLab event timestamps."""
    moments = [_parse_event_moment(value) for value in timestamps]
    if not moments:
        raise WindowError("no observed event timestamps were available")
    days = sorted(moment.date() for moment in moments)
    return ReportingWindow(days[0], days[-1]).validate(now=now)


@dataclasses.dataclass
class TerminalRow:
    short_sha: str
    branch: str
    url: str
    date: str
    message: str

    def __repr__(self) -> str:
        return f"TerminalRow(sha={self.short_sha}, branch={self.branch})"


@dataclasses.dataclass
class TerminalSummary:
    period: str | None
    coverage_status: str | None
    report_path: str | None
    rows: tuple[TerminalRow, ...] = dataclasses.field(repr=False)
    gaps: tuple[str, ...] = dataclasses.field(repr=False)
    verified_zero: bool = False
    report_urls: tuple[str, ...] = dataclasses.field(default_factory=tuple, repr=False)

    def __repr__(self) -> str:
        return (
            f"TerminalSummary(status={self.coverage_status}, "
            f"rows={len(self.rows)}, urls={len(self.report_urls)}, "
            f"gaps={len(self.gaps)})"
        )


def parse_terminal_summary(stdout: str) -> TerminalSummary:
    """Parse the KUPer terminal summary without retaining raw text in reprs."""
    period = None
    status = None
    report_path = None
    rows: list[TerminalRow] = []
    gaps: list[str] = []
    report_urls: list[str] = []
    verified_zero = False
    for line in stdout.splitlines():
        stripped = line.strip()
        if line.startswith("Report period: "):
            period = line.split("Report period: ", 1)[1]
        elif line.startswith("Coverage status: "):
            status = line.split("Coverage status: ", 1)[1].strip()
        elif line.startswith("Report generated: "):
            report_path = line.split("Report generated: ", 1)[1].strip()
        elif line.startswith("GAP ["):
            gaps.append(line)
        elif line == "No qualifying commits found within the verified scope.":
            verified_zero = True
        elif "  |  " in line:
            parts = line.split("  |  ")
            if len(parts) >= 5:
                rows.append(
                    TerminalRow(
                        date=parts[0].strip(),
                        short_sha=parts[1].strip(),
                        branch=parts[2].strip(),
                        url=parts[3].strip(),
                        message=parts[4].strip(),
                    )
                )
        elif stripped.startswith(("http://", "https://")) and not any(
            char.isspace() for char in stripped
        ):
            report_urls.append(stripped)
    return TerminalSummary(
        period=period,
        coverage_status=status,
        report_path=report_path,
        rows=tuple(rows),
        gaps=tuple(gaps),
        verified_zero=verified_zero,
        report_urls=tuple(report_urls),
    )


_REPORT_COMMIT_RE = re.compile(
    r'<article class="commit">\s*'
    r'<h3 class="commit-subject"><a href="(?P<url>[^"]*)"[^>]*>'
    r"(?P<message>.*?)</a></h3>\s*"
    r'<div class="commit-summary">\s*'
    r'<div class="commit-meta">\s*'
    r"<span><strong>SHA:</strong>\s*(?P<short_sha>[^<]*?)</span>\s*"
    r"<span><strong>Branch:</strong>\s*(?P<branch>.*?)</span>\s*"
    r"<span><strong>Date:</strong>\s*(?P<date>[^<]*?)</span>",
    re.DOTALL,
)


def report_rows(report_html: str) -> tuple[TerminalRow, ...]:
    """Parse rendered HTML commit blocks into terminal-row equivalents."""
    if not isinstance(report_html, str):
        raise LiveCheckError("report content is unusable")
    if '<div class="commit">' in report_html:
        raise LiveCheckError("report contains superseded commit block markup")
    rows = tuple(
        TerminalRow(
            short_sha=html.unescape(match.group("short_sha")).strip(),
            branch=html.unescape(match.group("branch")).strip(),
            url=html.unescape(match.group("url")),
            date=html.unescape(match.group("date")).strip(),
            message=html.unescape(match.group("message")).strip(),
        )
        for match in _REPORT_COMMIT_RE.finditer(report_html)
    )
    if len(rows) != report_html.count('<article class="commit">'):
        raise LiveCheckError("report commit blocks could not be parsed")
    return rows


def reconcile_report_rows(
    summary: TerminalSummary, report_html: str
) -> tuple[TerminalRow, ...]:
    """Reconcile table-mode or report-mode terminal output with report blocks."""
    html_rows = report_rows(report_html)
    if summary.rows and summary.report_urls:
        raise LiveCheckError("terminal output mixed table rows with report-mode URLs")
    if summary.rows:
        if len(html_rows) != len(summary.rows):
            raise LiveCheckError(
                "report commit row count does not match the terminal summary"
            )
        for terminal_row in summary.rows:
            if not any(
                html_row.short_sha == terminal_row.short_sha
                and html_row.url == terminal_row.url
                for html_row in html_rows
            ):
                raise LiveCheckError(
                    "report commit blocks do not match the terminal rows"
                )
        return tuple(summary.rows)
    if summary.report_urls:
        if not html_rows or len(html_rows) != len(summary.report_urls):
            raise LiveCheckError(
                "report commit blocks do not match report-mode terminal output"
            )
        if sorted(summary.report_urls) != sorted(row.url for row in html_rows):
            raise LiveCheckError(
                "report source links do not match report-mode terminal output"
            )
        return html_rows
    if html_rows:
        raise LiveCheckError(
            "report contains commit blocks not announced in terminal output"
        )
    return ()


def assert_verified_complete(summary: TerminalSummary) -> None:
    """Require a complete, verified terminal result; incomplete is never a pass."""
    if summary.coverage_status != "complete":
        raise LiveCheckError(
            "live check requires verified complete coverage, "
            f"observed status: {summary.coverage_status or 'missing'}"
        )


@dataclasses.dataclass(frozen=True)
class RequestRecord:
    method: str
    endpoint_kind: str
    project_id: int | None = None
    commit: str | None = None
    commit_range: str | None = None


@dataclasses.dataclass(frozen=True)
class GuardPolicy:
    allowed_origin: str

    def __post_init__(self) -> None:
        parts = urllib.parse.urlsplit(self.allowed_origin)
        if (
            parts.scheme.lower() not in {"http", "https"}
            or not parts.netloc
            or parts.path not in {"", "/"}
            or parts.query
            or parts.fragment
            or parts.username
            or parts.password
        ):
            raise GuardInstallError("invalid allowed origin")
        normalized = f"{parts.scheme.lower()}://{parts.netloc.lower()}"
        object.__setattr__(self, "allowed_origin", normalized)

    def allows(self, method: str, url: str) -> bool:
        if not isinstance(method, str) or method.upper() != "GET":
            return False
        parts = urllib.parse.urlsplit(str(url))
        if parts.username or parts.password:
            return False
        if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
            return False
        origin = f"{parts.scheme.lower()}://{parts.netloc.lower()}"
        return origin == self.allowed_origin

    def record_for(self, method: str, url: str) -> RequestRecord:
        parts = urllib.parse.urlsplit(url)
        path = parts.path
        kind, project_id, commit, commit_range = _classify_api_path(path)
        if kind == "commits":
            query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
            candidate = (query.get("ref_name") or [""])[0]
            if _RANGE_RE.match(candidate):
                commit_range = candidate
        return RequestRecord(
            method=method.upper(),
            endpoint_kind=kind,
            project_id=project_id,
            commit=commit,
            commit_range=commit_range,
        )


def _classify_api_path(path: str) -> tuple[str, int | None, str | None, str | None]:
    if not path.startswith(_GITLAB_API_PREFIX):
        return "other", None, None, None
    relative = path[len(_GITLAB_API_PREFIX) :]
    if relative == "/user":
        return "user", None, None, None
    if relative == "/events":
        return "events", None, None, None
    match = re.fullmatch(r"/projects/(\d+)/repository/commits", relative)
    if match:
        return "commits", int(match.group(1)), None, None
    match = re.fullmatch(
        r"/projects/(\d+)/repository/commits/([0-9a-f]{40})/merge_requests",
        relative,
    )
    if match:
        return "commit_merge_requests", int(match.group(1)), match.group(2), None
    match = re.fullmatch(
        r"/projects/(\d+)/repository/commits/([0-9a-f]{40})/diff", relative
    )
    if match:
        return "commit_diff", int(match.group(1)), match.group(2), None
    match = re.fullmatch(r"/projects/(\d+)/repository/branches(?:/.*)?", relative)
    if match:
        return "branches", int(match.group(1)), None, None
    match = re.fullmatch(r"/projects/([^/]+)/merge_requests/([0-9]+)", relative)
    if match and not match.group(1).isdigit():
        return "merge_request_by_path", None, None, None
    match = re.fullmatch(r"/projects/(\d+)/merge_requests(?:/.*)?", relative)
    if match:
        return "merge_requests", int(match.group(1)), None, None
    match = re.match(r"/projects/(\d+)(?:/|$)", relative)
    if match:
        return "project", int(match.group(1)), None, None
    return "other", None, None, None


class RequestsGuard:
    """In-child guard that denies non-GET and off-origin requests before send."""

    def __init__(self, policy: GuardPolicy, trace: MutableMapping[str, Any]) -> None:
        self.policy = policy
        self.trace = trace
        self._original_send: Callable[..., Any] | None = None
        self._session_class: type | None = None
        self.installed = False

    def inspect(self, method: str, url: str) -> bool:
        if not self.policy.allows(method, url):
            self.trace["violations"] = int(self.trace.get("violations", 0)) + 1
            return False
        record = self.policy.record_for(method, url)
        entries = self.trace.setdefault("requests", [])
        entries.append(dataclasses.asdict(record))
        return True

    def _send(self, session: Any, request: Any, **kwargs: Any) -> Any:
        if not self.inspect(request.method, request.url):
            raise GuardViolation("requests guard denied a forbidden request")
        if self._original_send is None:
            raise GuardViolation("requests guard is not installed")
        return self._original_send(session, request, **kwargs)

    def restore(self) -> None:
        if self.installed and self._session_class is not None:
            setattr(self._session_class, "send", self._original_send)
            self.installed = False


def install_requests_guard(
    policy: GuardPolicy,
    trace: MutableMapping[str, Any],
    *,
    session_class: Any | None = None,
) -> RequestsGuard:
    """Install and verify the outbound Requests send guard, failing closed."""
    if session_class is None:
        import requests.sessions

        session_class = requests.sessions.Session
    original = getattr(session_class, "send", None)
    if not callable(original):
        raise GuardInstallError("Requests send boundary is unavailable")
    guard = RequestsGuard(policy, trace)
    guard._original_send = original

    def guarded_send(session: Any, request: Any, **kwargs: Any) -> Any:
        return guard._send(session, request, **kwargs)

    try:
        setattr(session_class, "send", guarded_send)
    except Exception:
        raise GuardInstallError("could not install Requests send guard") from None
    if getattr(session_class, "send", None) is not guarded_send:
        with contextlib.suppress(Exception):
            setattr(session_class, "send", original)
        raise GuardInstallError("Requests send guard verification failed")
    guard._session_class = session_class
    guard.installed = True
    trace["installed"] = True
    trace.setdefault("violations", 0)
    trace.setdefault("requests", [])
    return guard


@dataclasses.dataclass
class GuardedRun:
    returncode: int
    installed: bool
    violation: bool
    requests: tuple[RequestRecord, ...] = ()
    stdout: str = dataclasses.field(default="", repr=False)
    stderr: str = dataclasses.field(default="", repr=False)

    def __repr__(self) -> str:
        return (
            f"GuardedRun(returncode={self.returncode}, installed={self.installed}, "
            f"violation={self.violation}, requests={len(self.requests)})"
        )

    def text_channels(self) -> dict[str, PrivateText]:
        return {
            "stdout": PrivateText(self.stdout),
            "stderr": PrivateText(self.stderr),
        }


def assert_guard_clean(run: GuardedRun) -> None:
    """Require a verified child guard and GET-only telemetry."""
    if not run.installed:
        raise LiveCheckError("requests guard was not installed in the child")
    if run.violation:
        raise LiveCheckError("requests guard denied a forbidden request")
    for record in run.requests:
        if record.method != "GET":
            raise LiveCheckError("non-GET request observed in guarded child")


def _write_trace(path: Path | str | None, trace: Mapping[str, Any]) -> None:
    if not path:
        return
    try:
        Path(path).write_text(json.dumps(trace, sort_keys=True), encoding="utf-8")
    except OSError:
        pass


def child_main(
    argv: Iterable[str],
    *,
    trace_path: Path | str | None = None,
    allowed_origin: str | None = None,
    cli_entry: Callable[[], Any] | None = None,
    installer: Callable[..., RequestsGuard] | None = None,
) -> int:
    """Install the guard then invoke the KUPer entry point in the child."""
    trace_file = (
        trace_path
        if trace_path is not None
        else os.environ.get("KUPER_E2E_GUARD_TRACE")
    )
    origin = (
        allowed_origin
        if allowed_origin is not None
        else os.environ.get("KUPER_E2E_GUARD_ORIGIN")
    )
    trace: dict[str, Any] = {
        "installed": False,
        "violations": 0,
        "requests": [],
        "install_failure": False,
    }
    try:
        try:
            policy = GuardPolicy(str(origin))
        except Exception:
            trace["install_failure"] = True
            _write_trace(trace_file, trace)
            return GUARD_INSTALL_EXIT
        install = installer or install_requests_guard
        try:
            guard = install(policy, trace)
        except Exception:
            trace["install_failure"] = True
            _write_trace(trace_file, trace)
            return GUARD_INSTALL_EXIT
        if not getattr(guard, "installed", False):
            trace["install_failure"] = True
            _write_trace(trace_file, trace)
            return GUARD_INSTALL_EXIT
        try:
            if cli_entry is None:
                # pylint: disable-next=import-outside-toplevel
                from kuper.cli import main as entry  # type: ignore[import-not-found]
            else:
                entry = cli_entry
        except Exception:
            _write_trace(trace_file, trace)
            return 1
        sys.argv = ["kuper", *[str(item) for item in argv]]
        try:
            result = entry()
            return 0 if result is None else int(result)
        except SystemExit as error:
            code = error.code
            if code is None:
                return 0
            if isinstance(code, int):
                return code
            text = str(code)
            if text:
                sys.stderr.write(text if text.endswith("\n") else text + "\n")
            return 1
        except Exception:
            return 1
    finally:
        _write_trace(trace_file, trace)


CHILD_BOOTSTRAP = (
    "import os, sys; "
    "sys.path.insert(0, os.environ['KUPER_E2E_HARNESS_DIR']); "
    "import kuper_live_harness as _harness; "
    "raise SystemExit(_harness.child_main(sys.argv[1:]))"
)


def run_guarded_kuper(
    args: Iterable[str],
    *,
    allowed_origin: str,
    run_dir: Path | str,
    timeout_s: float = 120.0,
    extra_env: Mapping[str, str] | None = None,
    harness_dir: Path | str = HARNESS_DIR,
) -> GuardedRun:
    """Run the KUPer entry point under an installed Requests guard."""
    working = Path(run_dir)
    working.mkdir(parents=True, exist_ok=True)
    handle, trace_name = tempfile.mkstemp(
        prefix=".kuper-guard-", suffix=".json", dir=working
    )
    os.close(handle)
    trace_path = Path(trace_name)
    trace_path.unlink(missing_ok=True)
    child_env = {
        key: value
        for key, value in os.environ.items()
        if key not in TOKEN_KEYS
        and key != "PYTEST_ADDOPTS"
        and key.lower() not in _PROXY_KEYS
        and not key.startswith("GIT_CONFIG_COUNT")
        and key not in {"GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"}
    }
    if extra_env:
        child_env.update({str(k): str(v) for k, v in extra_env.items()})
    for key in TOKEN_KEYS:
        child_env.pop(key, None)
    child_env["KUPER_E2E_HARNESS_DIR"] = str(harness_dir)
    child_env["KUPER_E2E_GUARD_TRACE"] = str(trace_path)
    child_env["KUPER_E2E_GUARD_ORIGIN"] = allowed_origin
    command = [
        sys.executable,
        "-c",
        CHILD_BOOTSTRAP,
        *[str(item) for item in args],
    ]
    try:
        try:
            COLLECTOR_GATE.acquire()
            try:
                completed = subprocess.run(
                    command,
                    cwd=str(working),
                    env=child_env,
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                    check=False,
                )
            finally:
                COLLECTOR_GATE.release()
        except subprocess.TimeoutExpired:
            raise LiveCheckError("kuper subprocess exceeded its deadline") from None
        except OSError:
            raise LiveCheckError("could not launch the kuper subprocess") from None
        installed = False
        violation = False
        records: list[RequestRecord] = []
        raw_trace: Any = None
        if trace_path.exists():
            try:
                raw_trace = json.loads(trace_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw_trace = None
        if isinstance(raw_trace, dict):
            installed = raw_trace.get("installed") is True
            try:
                violations = int(raw_trace.get("violations", 0))
            except (TypeError, ValueError):
                violations = 1
            violation = violations > 0
            entries = raw_trace.get("requests")
            if isinstance(entries, list):
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    method = entry.get("method")
                    kind = entry.get("endpoint_kind")
                    if not isinstance(method, str) or not isinstance(kind, str):
                        continue
                    project_id = entry.get("project_id")
                    if not isinstance(project_id, int) or isinstance(project_id, bool):
                        project_id = None
                    commit = entry.get("commit")
                    if not isinstance(commit, str):
                        commit = None
                    commit_range = entry.get("commit_range")
                    if not isinstance(commit_range, str):
                        commit_range = None
                    records.append(
                        RequestRecord(
                            method=method,
                            endpoint_kind=kind,
                            project_id=project_id,
                            commit=commit,
                            commit_range=commit_range,
                        )
                    )
        return GuardedRun(
            returncode=completed.returncode,
            installed=installed,
            violation=violation,
            requests=tuple(records),
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
    finally:
        with contextlib.suppress(OSError):
            trace_path.unlink(missing_ok=True)


@contextlib.contextmanager
def private_config_file(
    directory: Path | str,
    token: Secret,
    *,
    excludes: Iterable[str] = (),
    aliases: Iterable[str] | None = None,
    filename: str = "config.yaml",
) -> Iterator[Path]:
    """Write a 0600 credential config in a private directory, then remove it."""
    if not isinstance(token, Secret):
        raise AuthorizationError("config token must use the private secret wrapper")
    target_dir = Path(directory)
    target_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(target_dir, 0o700)
    path = target_dir / filename
    lines = [f"token: {json.dumps(token.reveal())}"]
    exclude_list = [str(item) for item in excludes]
    if exclude_list:
        lines.append("excludes:")
        lines.extend(f"  - {json.dumps(item)}" for item in exclude_list)
    else:
        lines.append("excludes: []")
    alias_list = [str(item) for item in (aliases or []) if str(item).strip()]
    if alias_list:
        lines.append("author_emails:")
        lines.extend(f"  - {json.dumps(item)}" for item in alias_list)
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)
    try:
        yield path
    finally:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


class LoopbackServer:
    """Controlled loopback HTTP server for offline guard regressions."""

    def __init__(
        self,
        responder: (
            Callable[[str, str, Mapping[str, str], bytes], tuple[int, dict, bytes]]
            | None
        ) = None,
    ) -> None:
        self.responder = responder or (
            lambda method, path, headers, body: (
                200,
                {"Content-Type": "text/plain"},
                b"ok",
            )
        )
        self.requests: list[tuple[str, str]] = []
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self.url = ""

    def __enter__(self) -> "LoopbackServer":
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                body = self.rfile.read(length) if length else b""
                owner.requests.append((self.command, self.path))
                status, headers, payload = owner.responder(
                    self.command, self.path, dict(self.headers.items()), body
                )
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = _handle
            do_POST = _handle
            do_PUT = _handle
            do_DELETE = _handle
            do_PATCH = _handle

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Literal[False]:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        return False


class CollectorGate:
    """Ensure harness API traffic never overlaps an active collector child."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._active = False

    def acquire(self) -> None:
        with self._condition:
            while self._active:
                self._condition.wait()
            self._active = True

    def release(self) -> None:
        with self._condition:
            self._active = False
            self._condition.notify_all()

    def wait_idle(self) -> None:
        with self._condition:
            while self._active:
                self._condition.wait()


class RequestPacer:
    """Rolling-window limiter for separately paced harness requests."""

    def __init__(
        self,
        *,
        max_starts: int = 3,
        window_s: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
        gate: CollectorGate | None = None,
    ) -> None:
        if (
            not isinstance(max_starts, int)
            or isinstance(max_starts, bool)
            or max_starts <= 0
        ):
            raise ValueError("max_starts must be a positive integer")
        if window_s <= 0:
            raise ValueError("window_s must be positive")
        self._max_starts = max_starts
        self._window_s = float(window_s)
        self._clock = clock
        self._sleep = sleeper
        self._gate = gate
        self._starts: deque[float] = deque()

    def wait(self) -> None:
        if self._gate is not None:
            self._gate.wait_idle()
        while True:
            now = self._clock()
            cutoff = now - self._window_s
            while self._starts and self._starts[0] <= cutoff:
                self._starts.popleft()
            if len(self._starts) < self._max_starts:
                self._starts.append(now)
                return
            delay = self._starts[0] + self._window_s - now
            self._sleep(max(delay, 0.0))


COLLECTOR_GATE = CollectorGate()
DEFAULT_HARNESS_PACER = RequestPacer(gate=COLLECTOR_GATE)


def _classify_path_kind(path: str) -> str:
    if not path.startswith(_GITLAB_API_PREFIX):
        return "gitlab api"
    return _classify_api_path(path)[0]


class GitLabRest:
    """Origin-pinned GitLab REST client with sanitized failures."""

    def __init__(
        self,
        token: Secret,
        *,
        origin: str = GITLAB_ORIGIN,
        sender: Callable[..., Any] | None = None,
        timeout: float = 30.0,
        pacer: Any | None = None,
    ) -> None:
        parts = urllib.parse.urlsplit(origin)
        if (
            parts.scheme != "https"
            or not parts.netloc
            or parts.path not in {"", "/"}
            or parts.query
            or parts.fragment
        ):
            raise AuthorizationError("GitLab API requires an approved HTTPS origin")
        self.token = token
        self.origin = f"{parts.scheme}://{parts.netloc}".rstrip("/")
        self.timeout = timeout
        self._sender = sender or self._default_send
        self._pacer = DEFAULT_HARNESS_PACER if pacer is None else pacer

    def _default_send(
        self,
        *,
        method: str,
        url: str,
        headers: Mapping[str, str],
        params: Mapping[str, Any] | None,
        json_data: Mapping[str, Any] | None,
        timeout: float,
    ) -> Any:
        import requests

        return requests.request(
            method,
            url,
            headers=dict(headers),
            params=dict(params) if params else None,
            json=dict(json_data) if json_data is not None else None,
            timeout=timeout,
            allow_redirects=False,
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_data: Mapping[str, Any] | None = None,
        allow_status: tuple[int, ...] = (200,),
    ) -> tuple[Any, Mapping[str, str]]:
        url = f"{self.origin}{_GITLAB_API_PREFIX}{path}"
        headers = {"PRIVATE-TOKEN": self.token.reveal()}
        self._pacer.wait()
        try:
            response = self._sender(
                method=method,
                url=url,
                headers=headers,
                params=params,
                json_data=json_data,
                timeout=self.timeout,
            )
        except Exception:
            raise GitLabRequestError(
                f"{method} {_classify_path_kind(path)} request failed"
            ) from None
        status = getattr(response, "status_code", None)
        response_url = getattr(response, "url", None)
        if not isinstance(status, int) or not isinstance(response_url, str):
            raise GitLabRequestError(
                f"{method} {_classify_path_kind(path)} response was unusable"
            )
        response_parts = urllib.parse.urlsplit(response_url)
        expected_parts = urllib.parse.urlsplit(self.origin)
        if (
            response_parts.scheme != expected_parts.scheme
            or response_parts.netloc != expected_parts.netloc
        ):
            raise AuthorizationError("GitLab response origin could not be verified")
        if 300 <= status < 400:
            raise AuthorizationError("GitLab redirect was rejected")
        if status not in allow_status:
            raise GitLabRequestError(
                f"{method} {_classify_path_kind(path)} failed with status {status}"
            )
        response_headers = getattr(response, "headers", None)
        header_map: dict[str, str] = {}
        if isinstance(response_headers, Mapping):
            header_map = {str(k): str(v) for k, v in response_headers.items()}
        if status == 404 and 404 in allow_status:
            return None, header_map
        try:
            data = response.json()
        except Exception:
            raise GitLabRequestError(
                f"{method} {_classify_path_kind(path)} returned invalid JSON"
            ) from None
        return data, header_map

    @staticmethod
    def _positive_int(value: Any, label: str) -> int:
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise AuthorizationError(f"{label} must be a positive integer")
        return value

    def get_user(self) -> dict[str, Any]:
        data, _ = self._request("GET", "/user")
        if not isinstance(data, dict):
            raise AuthorizationError("GitLab user profile response was invalid")
        return data

    def get_project_by_path(self, path: str) -> dict[str, Any]:
        encoded = urllib.parse.quote(str(path), safe="")
        data, _ = self._request("GET", f"/projects/{encoded}")
        if not isinstance(data, dict):
            raise AuthorizationError("GitLab project response was invalid")
        return data

    def get_project_by_id(self, project_id: int) -> dict[str, Any]:
        pid = self._positive_int(project_id, "project id")
        data, _ = self._request("GET", f"/projects/{pid}")
        if not isinstance(data, dict):
            raise AuthorizationError("GitLab project response was invalid")
        return data

    def get_branch(self, project_id: int, branch: str) -> dict[str, Any] | None:
        pid = self._positive_int(project_id, "project id")
        encoded = urllib.parse.quote(str(branch), safe="")
        data, _ = self._request(
            "GET",
            f"/projects/{pid}/repository/branches/{encoded}",
            allow_status=(200, 404),
        )
        if data is None:
            return None
        if not isinstance(data, dict):
            raise GitLabRequestError("GET branches response was invalid")
        return data

    def get_commit(self, project_id: int, sha: str) -> dict[str, Any]:
        pid = self._positive_int(project_id, "project id")
        if not isinstance(sha, str) or not _HEX40_RE.match(sha):
            raise AuthorizationError("commit identifier must be a full SHA")
        data, _ = self._request("GET", f"/projects/{pid}/repository/commits/{sha}")
        if not isinstance(data, dict):
            raise GitLabRequestError("GET commit response was invalid")
        return data

    def get_commit_merge_requests(
        self, project_id: int, sha: str
    ) -> list[dict[str, Any]]:
        pid = self._positive_int(project_id, "project id")
        if not isinstance(sha, str) or not _HEX40_RE.match(sha):
            raise AuthorizationError("commit identifier must be a full SHA")
        data, _ = self._request(
            "GET",
            f"/projects/{pid}/repository/commits/{sha}/merge_requests",
        )
        if not isinstance(data, list):
            raise GitLabRequestError("commit merge-request response was invalid")
        return [item for item in data if isinstance(item, dict)]

    def get_merge_request(self, project_id: int, iid: int) -> dict[str, Any] | None:
        pid = self._positive_int(project_id, "project id")
        mr_iid = self._positive_int(iid, "merge request iid")
        data, _ = self._request(
            "GET",
            f"/projects/{pid}/merge_requests/{mr_iid}",
            allow_status=(200, 404),
        )
        if data is None:
            return None
        if not isinstance(data, dict):
            raise GitLabRequestError("GET merge request response was invalid")
        return data

    def create_merge_request(
        self,
        project_id: int,
        source_branch: str,
        target_branch: str,
        title: str,
        description: str,
        *,
        squash: bool = False,
    ) -> dict[str, Any]:
        pid = self._positive_int(project_id, "project id")
        data, _ = self._request(
            "POST",
            f"/projects/{pid}/merge_requests",
            json_data={
                "source_branch": source_branch,
                "target_branch": target_branch,
                "title": title,
                "description": description,
                "remove_source_branch": False,
                "squash": bool(squash),
            },
            allow_status=(201,),
        )
        if not isinstance(data, dict):
            raise GitLabRequestError("POST merge request response was invalid")
        return data

    def merge_merge_request(
        self,
        project_id: int,
        iid: int,
        source_sha: str,
        *,
        squash: bool = False,
    ) -> dict[str, Any]:
        pid = self._positive_int(project_id, "project id")
        mr_iid = self._positive_int(iid, "merge request iid")
        if not isinstance(source_sha, str) or not _HEX40_RE.match(source_sha):
            raise AuthorizationError("merge source SHA must be a full commit SHA")
        data, _ = self._request(
            "PUT",
            f"/projects/{pid}/merge_requests/{mr_iid}/merge",
            json_data={
                "sha": source_sha,
                "squash": bool(squash),
                "should_remove_source_branch": False,
            },
            allow_status=(200,),
        )
        if not isinstance(data, dict):
            raise GitLabRequestError("PUT merge request response was invalid")
        return data

    def close_merge_request(self, project_id: int, iid: int) -> dict[str, Any]:
        pid = self._positive_int(project_id, "project id")
        mr_iid = self._positive_int(iid, "merge request iid")
        data, _ = self._request(
            "PUT",
            f"/projects/{pid}/merge_requests/{mr_iid}",
            json_data={"state_event": "close"},
            allow_status=(200,),
        )
        if not isinstance(data, dict):
            raise GitLabRequestError("PUT close merge request response was invalid")
        return data

    def list_events(
        self,
        *,
        after: str | None = None,
        before: str | None = None,
        max_pages: int = 5,
    ) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        page = 1
        while page <= max_pages:
            params: dict[str, Any] = {"per_page": 100, "page": page}
            if after is not None:
                params["after"] = after
            if before is not None:
                params["before"] = before
            data, headers = self._request("GET", "/events", params=params)
            if not isinstance(data, list):
                raise GitLabRequestError("GET events response was invalid")
            events.extend(item for item in data if isinstance(item, dict))
            next_page = None
            for key, value in headers.items():
                if key.lower() == "x-next-page":
                    next_page = value
                    break
            next_number = _next_page_number(
                next_page, current_page=page, max_pages=max_pages
            )
            if next_number is None:
                break
            page = next_number
        return events

    def list_merge_requests(
        self,
        project_id: int,
        *,
        source_branch: str | None = None,
        target_branch: str | None = None,
        state: str | None = None,
        max_pages: int = 5,
    ) -> list[dict[str, Any]]:
        pid = self._positive_int(project_id, "project id")
        results: list[dict[str, Any]] = []
        page = 1
        while page <= max_pages:
            params: dict[str, Any] = {"per_page": 100, "page": page}
            if source_branch is not None:
                params["source_branch"] = source_branch
            if target_branch is not None:
                params["target_branch"] = target_branch
            if state is not None:
                params["state"] = state
            data, headers = self._request(
                "GET", f"/projects/{pid}/merge_requests", params=params
            )
            if not isinstance(data, list):
                raise GitLabRequestError("GET merge requests response was invalid")
            results.extend(item for item in data if isinstance(item, dict))
            next_page = None
            for key, value in headers.items():
                if key.lower() == "x-next-page":
                    next_page = value
                    break
            next_number = _next_page_number(
                next_page, current_page=page, max_pages=max_pages
            )
            if next_number is None:
                break
            page = next_number
        return results


def _next_page_number(value: Any, *, current_page: int, max_pages: int) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if len(text) > MAX_PAGINATION_PAGE_DIGITS:
        return None
    if not re.fullmatch(r"[1-9][0-9]*", text):
        return None
    try:
        number = int(text)
    except ValueError:
        return None
    if number <= current_page or number > max_pages:
        return None
    return number


def _positive_decimal_project_id(raw: Any) -> int:
    if (
        not isinstance(raw, str)
        or len(raw) > MAX_PROJECT_ID_DIGITS
        or not _POSITIVE_DECIMAL_RE.match(raw)
    ):
        raise AuthorizationError(
            "unsafe sandbox target: KUPER_E2E_SANDBOX_PROJECT_ID must be a "
            "positive decimal project ID"
        )
    try:
        value = int(raw)
    except ValueError:
        raise AuthorizationError(
            "unsafe sandbox target: KUPER_E2E_SANDBOX_PROJECT_ID must be a "
            "positive decimal project ID"
        ) from None
    if value <= 0:
        raise AuthorizationError(
            "unsafe sandbox target: KUPER_E2E_SANDBOX_PROJECT_ID must be a "
            "positive decimal project ID"
        )
    return value


def require_read_only_token(
    *,
    env: Mapping[str, str] | None = None,
    dotenv_path: Path | str | None = None,
) -> Secret:
    """Return the read-only credential or raise LiveSkip before network use."""
    authorize_opt_in("live_e2e_readonly", env)
    credentials = load_live_credentials(
        (READONLY_TOKEN_KEY,), env=env, dotenv_path=dotenv_path
    )
    token = credentials.get(READONLY_TOKEN_KEY)
    if token is None:
        raise LiveSkip(f"{READONLY_TOKEN_KEY} is missing for the read-only check")
    return token


@dataclasses.dataclass(frozen=True)
class SandboxAuthorization:
    mode: str
    opt_in: str
    origin: str
    sandbox_path: str
    project_id: int
    window: ReportingWindow | None
    primary_token: Secret = dataclasses.field(repr=False)
    setup_token: Secret = dataclasses.field(repr=False)
    primary_email: str
    setup_email: str
    primary_user_id: int
    setup_user_id: int
    alias_email: str | None

    def with_window(self, window: ReportingWindow) -> "SandboxAuthorization":
        return dataclasses.replace(self, window=window)


def _verify_project_identity(api: Any, path: str, project_id: int) -> None:
    try:
        by_path = api.get_project_by_path(path)
        by_id = api.get_project_by_id(project_id)
    except Exception:
        raise AuthorizationError(
            "sandbox project identity could not be verified"
        ) from None
    for lookup in (by_path, by_id):
        if not isinstance(lookup, Mapping):
            raise AuthorizationError("sandbox project identity could not be verified")
        lookup_id = lookup.get("id")
        lookup_path = lookup.get("path_with_namespace")
        if (
            not isinstance(lookup_id, int)
            or isinstance(lookup_id, bool)
            or lookup_id != project_id
            or lookup_path != path
        ):
            raise AuthorizationError("sandbox project identity could not be verified")


def _verify_actor(api: Any, role: str) -> tuple[int, str]:
    try:
        profile = api.get_user()
    except Exception:
        raise AuthorizationError(f"{role} identity could not be verified") from None
    if not isinstance(profile, Mapping):
        raise AuthorizationError(f"{role} identity could not be verified")
    user_id = profile.get("id")
    email = profile.get("email")
    username = profile.get("username")
    if (
        not isinstance(user_id, int)
        or isinstance(user_id, bool)
        or user_id <= 0
        or not isinstance(email, str)
        or not email.strip()
        or not isinstance(username, str)
        or not username.strip()
    ):
        raise AuthorizationError(f"{role} identity could not be verified")
    return user_id, email.strip()


def authorize_sandbox(
    *,
    env: Mapping[str, str] | None = None,
    primary_api: Any,
    setup_api: Any,
    window: ReportingWindow | None = None,
    require_alias: bool = False,
    dotenv_path: Path | str | None = None,
) -> SandboxAuthorization:
    """Preflight credentials, target identity and actors before any write."""
    active = os.environ if env is None else env
    opt_in = authorize_opt_in("live_e2e", active)
    try:
        credentials = load_live_credentials(
            TOKEN_KEYS, env=active, dotenv_path=dotenv_path
        )
    except LiveSkip:
        raise
    missing = [key for key in TOKEN_KEYS if key not in credentials]
    if missing:
        raise LiveSkip("missing required sandbox credentials: " + ", ".join(missing))
    target_path = active.get(SANDBOX_PROJECT_ENV)
    if not isinstance(target_path, str) or target_path != SANDBOX_PATH:
        raise AuthorizationError(
            "unsafe sandbox target: KUPER_E2E_SANDBOX_PROJECT must exactly "
            "equal the approved sandbox path"
        )
    raw_id = active.get(SANDBOX_PROJECT_ID_ENV)
    project_id = _positive_decimal_project_id(raw_id)
    for api in (primary_api, setup_api):
        if getattr(api, "origin", None) != GITLAB_ORIGIN:
            raise AuthorizationError("unapproved GitLab origin for sandbox operations")
    _verify_project_identity(primary_api, SANDBOX_PATH, project_id)
    _verify_project_identity(setup_api, SANDBOX_PATH, project_id)
    primary_id, primary_email = _verify_actor(primary_api, "primary sandbox")
    setup_id, setup_email = _verify_actor(setup_api, "setup sandbox")
    if primary_id == setup_id:
        raise AuthorizationError("sandbox actors must be distinct accounts")
    alias_email: str | None = None
    raw_alias = active.get(AUTHOR_EMAIL_ENV)
    if raw_alias is not None and isinstance(raw_alias, str) and raw_alias.strip():
        if raw_alias != raw_alias.strip() or "@" not in raw_alias:
            raise AuthorizationError(
                "KUPER_E2E_AUTHOR_EMAIL must be a single confirmed email alias"
            )
        if raw_alias.lower() == primary_email.lower():
            raise AuthorizationError(
                "KUPER_E2E_AUTHOR_EMAIL must be distinct from the primary email"
            )
        alias_email = raw_alias
    if require_alias and alias_email is None:
        raise LiveSkip(
            "KUPER_E2E_AUTHOR_EMAIL is required for the alias configuration case"
        )
    return SandboxAuthorization(
        mode="live_e2e",
        opt_in=opt_in,
        origin=GITLAB_ORIGIN,
        sandbox_path=SANDBOX_PATH,
        project_id=project_id,
        window=window,
        primary_token=credentials["API_TEST_TOKEN"],
        setup_token=credentials["API_E2E_TEST_SA_TOKEN"],
        primary_email=primary_email,
        setup_email=setup_email,
        primary_user_id=primary_id,
        setup_user_id=setup_id,
        alias_email=alias_email,
    )


def validate_ssh_alias(alias: str) -> str:
    if alias not in SSH_ALIASES:
        raise AuthorizationError("unsupported sandbox SSH host alias")
    return alias


def sandbox_remote_url(alias: str) -> str:
    validated = validate_ssh_alias(alias)
    return f"git@{validated}:{SANDBOX_PATH}.git"


def pinned_ssh_command(alias: str) -> str:
    validate_ssh_alias(alias)
    return (
        "ssh -o HostName=gitlab.com -o HostKeyAlias=gitlab.com "
        "-o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o BatchMode=yes"
    )


def validate_remote_url(alias: str, url: str) -> str:
    expected = sandbox_remote_url(alias)
    if not isinstance(url, str) or url != expected:
        raise AuthorizationError("sandbox remote URL does not match the approved alias")
    return url


def _validate_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not _SAFE_RUN_ID_RE.match(run_id):
        raise AuthorizationError("run identifier contains unsupported characters")
    return run_id


def owned_branch_ref(run_id: str, suffix: str) -> str:
    validated = _validate_run_id(run_id)
    if not isinstance(suffix, str) or not suffix.strip():
        raise AuthorizationError("run-owned branch suffix must be nonblank")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", suffix):
        raise AuthorizationError("run-owned branch suffix is invalid")
    return f"refs/heads/{BRANCH_PREFIX}/{validated}/{suffix}"


def owned_branch(run_id: str, suffix: str) -> str:
    return owned_branch_ref(run_id, suffix).removeprefix("refs/heads/")


def validate_owned_ref(
    ref: str,
    run_id: str,
    *,
    protected_refs: Iterable[str] = (),
    preexisting_refs: Iterable[str] = (),
) -> str:
    _validate_run_id(run_id)
    if not isinstance(ref, str):
        raise AuthorizationError("run-owned ref must be a string")
    prefix = f"refs/heads/{BRANCH_PREFIX}/{run_id}/"
    if not ref.startswith(prefix) or ".." in ref or ref.endswith("/"):
        raise AuthorizationError("ref is not inside this run's temporary namespace")
    if ref in set(str(item) for item in protected_refs):
        raise AuthorizationError("write to a protected ref was rejected")
    if ref in set(str(item) for item in preexisting_refs):
        raise AuthorizationError("write to a pre-existing ref was rejected")
    return ref


def validate_new_branch_target(
    branch: str,
    *,
    run_id: str,
    default_branch: Any,
    get_branch: Callable[[str], Any],
    protected_refs: Iterable[str] = (),
) -> str:
    """Reject default, protected or pre-existing new-branch targets pre-write."""
    validate_owned_branch_name(branch, run_id)
    protected = {str(item) for item in protected_refs}
    if branch in {"main", "master"} or (
        isinstance(default_branch, str) and branch == default_branch
    ):
        raise AuthorizationError("write aimed at the default branch was rejected")
    if branch in protected or f"refs/heads/{branch}" in protected:
        raise AuthorizationError("write aimed at a protected branch was rejected")
    try:
        existing = get_branch(branch)
    except Exception:
        raise AuthorizationError("sandbox branch state could not be verified") from None
    if existing is not None:
        raise AuthorizationError("write aimed at a pre-existing branch was rejected")
    return branch


def validate_owned_branch_write(
    ref: str,
    *,
    run_id: str,
    expected_tip: str,
    get_branch: Callable[[str], Any],
    protected_refs: Iterable[str] = (),
) -> str:
    """Reject protected, moved or missing owned refs before any mutation."""
    protected = {str(item) for item in protected_refs}
    full_protected = set(protected)
    for item in protected:
        if not item.startswith("refs/"):
            full_protected.add(f"refs/heads/{item}")
    validate_owned_ref(ref, run_id, protected_refs=full_protected)
    branch = ref.removeprefix("refs/heads/")
    if branch in protected or branch in {"main", "master"}:
        raise AuthorizationError("write aimed at a protected branch was rejected")
    try:
        data = get_branch(branch)
    except Exception:
        raise AuthorizationError("sandbox branch state could not be verified") from None
    if data is None:
        raise AuthorizationError("sandbox branch is missing before write")
    if not isinstance(data, Mapping):
        raise AuthorizationError("sandbox branch state could not be verified")
    if data.get("protected") is True:
        raise AuthorizationError("write aimed at a protected branch was rejected")
    commit = data.get("commit")
    head = commit.get("id") if isinstance(commit, Mapping) else None
    if not isinstance(head, str) or head != expected_tip:
        raise AuthorizationError("sandbox branch moved before write")
    return ref


def validate_owned_branch_name(branch: str, run_id: str) -> str:
    ref = validate_owned_ref(f"refs/heads/{branch}", run_id)
    return ref.removeprefix("refs/heads/")


def build_git_env(
    alias: str, *, base_env: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Build an isolated Git environment with pinned SSH host verification."""
    validated = validate_ssh_alias(alias)
    source = os.environ if base_env is None else base_env
    env: dict[str, str] = {}
    for key, value in source.items():
        lowered = key.lower()
        if key in TOKEN_KEYS or lowered.endswith("_token"):
            continue
        if lowered in _PROXY_KEYS:
            continue
        if key in {
            "GIT_ASKPASS",
            "SSH_ASKPASS",
            "GIT_SSH",
            "GIT_SSH_COMMAND",
            "GIT_CONFIG_PARAMETERS",
            "GIT_CONFIG_GLOBAL",
            "GIT_DIR",
            "GIT_WORK_TREE",
        }:
            continue
        if key.startswith("GIT_CONFIG_COUNT") or key.startswith("GIT_CONFIG_KEY_"):
            continue
        if key.startswith("GIT_CONFIG_VALUE_"):
            continue
        env[key] = value
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_SSH_COMMAND"] = pinned_ssh_command(validated)
    env["GIT_SSH_VARIANT"] = "ssh"
    return env


_FORBIDDEN_GIT_ARGS = {
    "--force",
    "-f",
    "--force-with-lease",
    "--force-if-includes",
    "--mirror",
    "--all",
    "--tags",
    "--prune",
}


def validate_git_args(args: Iterable[str], *, run_id: str) -> list[str]:
    """Validate constrained Git arguments for sandbox run-owned refs."""
    items = [str(item) for item in args]
    _validate_run_id(run_id)
    if not items:
        raise AuthorizationError("Git command arguments are required")
    for item in items:
        if "\n" in item or "\r" in item or "\x00" in item:
            raise AuthorizationError("Git arguments contain control characters")
        if item in _FORBIDDEN_GIT_ARGS or item.startswith("--force"):
            raise AuthorizationError("force or broad Git options were rejected")
        if item.startswith("--upload-pack") or item.startswith("--receive-pack"):
            raise AuthorizationError("unsupported Git transport option")
        if "://" in item or re.match(r"^[^ ]+@[^ ]+:", item):
            raise AuthorizationError("URL or token-bearing Git arguments were rejected")
    subcommand = items[0]
    if subcommand == "push":
        if len(items) < 3:
            raise AuthorizationError("push requires origin and explicit refspec")
        if items[1] != "origin":
            raise AuthorizationError("push remote must be origin")
        for refspec in items[2:]:
            if refspec.startswith("-") or refspec.startswith("+"):
                raise AuthorizationError("push refspec options were rejected")
            if "*" in refspec or refspec.count(":") > 1:
                raise AuthorizationError("push refspec must be explicit")
            if ":" in refspec:
                source, dest = refspec.split(":", 1)
            else:
                source, dest = refspec, refspec
            validate_owned_ref(dest, run_id)
            if source:
                validate_owned_ref(source, run_id)
        return items
    if subcommand == "fetch":
        if len(items) < 3 or items[1] != "origin":
            raise AuthorizationError("fetch requires origin and explicit refspec")
        for refspec in items[2:]:
            if refspec.startswith("-") or "*" in refspec:
                raise AuthorizationError("fetch refspec must be explicit")
            if refspec.startswith("+"):
                raise AuthorizationError("force fetch refspec was rejected")
            if ":" not in refspec:
                raise AuthorizationError(
                    "fetch refspec needs an explicit run-owned destination"
                )
            source, dest = refspec.split(":", 1)
            allowed_dest_prefixes = (
                f"refs/{BRANCH_PREFIX}/{run_id}/",
                f"refs/remotes/{BRANCH_PREFIX}/{run_id}/",
            )
            if not dest.startswith(allowed_dest_prefixes):
                raise AuthorizationError("fetch destination is not run-owned")
            if not (
                source.startswith(f"refs/heads/{BRANCH_PREFIX}/{run_id}/")
                or source.startswith(f"{BRANCH_PREFIX}/{run_id}/")
            ):
                raise AuthorizationError("fetch source is not run-owned")
        return items
    return items


def validate_force_push_args(
    args: Iterable[str], *, run_id: str, ref: str, expected_tip: str
) -> list[str]:
    """Validate one explicit leased force-push to a run-owned branch."""
    items = [str(item) for item in args]
    _validate_run_id(run_id)
    validate_owned_ref(ref, run_id)
    if (
        not isinstance(expected_tip, str)
        or not _HEX40_RE.match(expected_tip)
        or expected_tip == "0" * 40
    ):
        raise AuthorizationError("force-push requires a full nonzero prior tip")
    if len(items) != 4 or items[0] != "push" or items[2] != "origin":
        raise AuthorizationError("force-push requires one explicit owned refspec")
    expected_lease = f"--force-with-lease={ref}:{expected_tip}"
    if items[1] != expected_lease:
        raise AuthorizationError("force-push requires an explicit owned-branch lease")
    for item in items:
        if "\n" in item or "\r" in item or "\x00" in item:
            raise AuthorizationError("Git arguments contain control characters")
        if "://" in item or re.match(r"^[^ ]+@[^ ]+:", item):
            raise AuthorizationError("URL or token-bearing Git arguments were rejected")
    refspec = items[3]
    if refspec.startswith(("+", "-")) or "*" in refspec or refspec.count(":") != 1:
        raise AuthorizationError("force-push refspec must be explicit and unforced")
    source, dest = refspec.split(":", 1)
    validate_owned_ref(dest, run_id)
    validate_owned_ref(source, run_id)
    if dest != ref:
        raise AuthorizationError("force-push must target the leased owned branch")
    return items


def _local_git_env(alias: str) -> dict[str, str]:
    return build_git_env(alias)


def configure_sandbox_remote(repo_dir: Path | str, alias: str) -> str:
    """Point the local origin at the approved SSH alias URL for this actor."""
    url = sandbox_remote_url(alias)
    repo = str(repo_dir)
    env = _local_git_env(alias)
    current = subprocess.run(
        ["git", "-C", repo, "remote", "get-url", "origin"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    command = (
        ["git", "-C", repo, "remote", "set-url", "origin", url]
        if current.returncode == 0
        else ["git", "-C", repo, "remote", "add", "origin", url]
    )
    result = subprocess.run(
        command, env=env, capture_output=True, text=True, timeout=30, check=False
    )
    if result.returncode != 0:
        raise GitCommandError("could not configure the sandbox remote")
    return url


def _validate_repo_remote_origin(repo_dir: Path | str, alias: str) -> None:
    url = sandbox_remote_url(alias)
    env = _local_git_env(alias)
    result = subprocess.run(
        ["git", "-C", str(repo_dir), "remote", "get-url", "origin"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 0 or result.stdout.strip() != url:
        raise AuthorizationError("sandbox remote does not match the approved SSH alias")


def run_git_ssh(
    repo_dir: Path | str,
    run_id: str,
    alias: str,
    args: Iterable[str],
    *,
    extra_env: Mapping[str, str] | None = None,
    timeout: float = 120.0,
    force_lease: tuple[str, str] | None = None,
) -> str:
    """Run a constrained Git command with pinned SSH and isolated config."""
    validated_alias = validate_ssh_alias(alias)
    if force_lease is not None:
        items = validate_force_push_args(
            args, run_id=run_id, ref=force_lease[0], expected_tip=force_lease[1]
        )
    else:
        items = validate_git_args(args, run_id=run_id)
    env = build_git_env(validated_alias)
    if extra_env:
        for key, value in extra_env.items():
            if key not in _SAFE_GIT_EXTRA_ENV:
                raise AuthorizationError("unsupported extra Git environment value")
            env[key] = str(value)
    for key in TOKEN_KEYS:
        env.pop(key, None)
    if items[0] in {"push", "fetch"}:
        _validate_repo_remote_origin(repo_dir, validated_alias)
    command = [
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        f"core.sshCommand={pinned_ssh_command(validated_alias)}",
        *items,
    ]
    try:
        result = subprocess.run(
            command,
            cwd=str(repo_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise GitCommandError(f"git {items[0]} exceeded its deadline") from None
    if result.returncode != 0:
        raise GitCommandError(
            f"git {items[0]} failed with exit status {result.returncode}"
        )
    return result.stdout.strip()


def force_push_owned_branch(
    repo_dir: Path | str,
    run_id: str,
    alias: str,
    branch: str,
    *,
    expected_tip: str,
    timeout: float = 120.0,
) -> str:
    """Force-rewrite one run-owned branch with an explicit prior-tip lease."""
    validate_owned_branch_name(branch, run_id)
    ref = f"refs/heads/{branch}"
    args = [
        "push",
        f"--force-with-lease={ref}:{expected_tip}",
        "origin",
        f"{ref}:{ref}",
    ]
    return run_git_ssh(
        repo_dir,
        run_id,
        alias,
        args,
        timeout=timeout,
        force_lease=(ref, expected_tip),
    )


_SUBMITTABLE_OPS = {
    "create_ref",
    "update_ref",
    "delete_ref",
    "create_mr",
    "merge_mr",
    "close_mr",
}


@dataclasses.dataclass
class SandboxIntent:
    intent_id: str
    run_id: str
    case_id: str
    operation: str
    project_id: int
    ref: str | None = None
    source_branch: str | None = None
    target_branch: str | None = None
    expected_prior: str | None = None
    expected_result: str | None = None
    marker: str | None = None
    mr_iid: int | None = None
    submitted: bool = False
    outcome: str = "pending"

    def __repr__(self) -> str:
        return (
            f"SandboxIntent(id={self.intent_id}, op={self.operation}, "
            f"project={self.project_id}, outcome={self.outcome})"
        )


@dataclasses.dataclass
class SandboxResource:
    kind: str
    project_id: int
    name: str
    owned: bool = False
    ownership_evidence: str = ""
    last_confirmed_head: str | None = None
    marker: str | None = None
    iid: int | None = None
    source_branch: str | None = None
    target_branch: str | None = None
    state: str | None = None

    def __repr__(self) -> str:
        return (
            f"SandboxResource(kind={self.kind}, project={self.project_id}, "
            f"name={self.name}, owned={self.owned})"
        )


class SandboxLedger:
    """Per-case intent and ownership record; unknown ownership never cleans."""

    def __init__(
        self,
        *,
        run_id: str,
        case_id: str,
        project_id: int,
        protected_refs: Iterable[str] = (),
        preexisting_refs: Iterable[str] = (),
    ) -> None:
        _validate_run_id(run_id)
        if not isinstance(case_id, str) or not re.fullmatch(
            r"[A-Za-z0-9._-]+", case_id
        ):
            raise LedgerError("case identifier is invalid")
        if (
            not isinstance(project_id, int)
            or isinstance(project_id, bool)
            or project_id <= 0
        ):
            raise LedgerError("project id must be a positive integer")
        self.run_id = run_id
        self.case_id = case_id
        self.project_id = project_id
        self.protected_refs = tuple(str(item) for item in protected_refs)
        self.preexisting_refs = tuple(str(item) for item in preexisting_refs)
        self.intents: list[SandboxIntent] = []
        self.resources: dict[tuple[str, str], SandboxResource] = {}
        self.cleanup_started = False
        self._counter = 0

    def _next_id(self) -> str:
        self._counter += 1
        return f"{self.run_id}:{self.case_id}:{self._counter}"

    def record_intent(
        self,
        operation: str,
        *,
        ref: str | None = None,
        source_branch: str | None = None,
        target_branch: str | None = None,
        expected_prior: str | None = None,
        expected_result: str | None = None,
        marker: str | None = None,
        mr_iid: int | None = None,
    ) -> SandboxIntent:
        if self.cleanup_started:
            raise LedgerError("cannot record a new intent after cleanup started")
        if operation not in _SUBMITTABLE_OPS:
            raise LedgerError("unsupported sandbox operation")
        if operation in {"create_ref", "update_ref", "delete_ref"}:
            if ref is None:
                raise LedgerError("ref operation requires an exact temporary ref")
            validate_owned_ref(
                ref,
                self.run_id,
                protected_refs=self.protected_refs,
                preexisting_refs=self.preexisting_refs,
            )
            if operation == "create_ref":
                if expected_prior is not None:
                    raise LedgerError("a new ref must have been absent")
                if not expected_result and not marker:
                    raise LedgerError(
                        "create_ref needs an expected tip or unique marker"
                    )
            elif operation == "update_ref":
                if not expected_prior or not _HEX40_RE.match(expected_prior):
                    raise LedgerError("update_ref requires the expected prior tip")
                if not expected_result or not _HEX40_RE.match(expected_result):
                    raise LedgerError("update_ref requires the expected resulting tip")
            else:
                if expected_prior is not None and not _HEX40_RE.match(expected_prior):
                    raise LedgerError("delete_ref prior tip must be a full SHA")
        elif operation == "create_mr":
            if not source_branch or not target_branch:
                raise LedgerError("create_mr requires exact source and target branches")
            validate_owned_branch_name(source_branch, self.run_id)
            validate_owned_branch_name(target_branch, self.run_id)
            if not marker or not marker.strip():
                raise LedgerError("create_mr requires a unique write marker")
        else:
            if mr_iid is None or mr_iid <= 0:
                raise LedgerError("MR operation requires a merge request IID")
            if operation == "merge_mr":
                if not source_branch or not target_branch:
                    raise LedgerError(
                        "merge_mr requires exact source and target branches"
                    )
                validate_owned_branch_name(source_branch, self.run_id)
                validate_owned_branch_name(target_branch, self.run_id)
        intent = SandboxIntent(
            intent_id=self._next_id(),
            run_id=self.run_id,
            case_id=self.case_id,
            operation=operation,
            project_id=self.project_id,
            ref=ref,
            source_branch=source_branch,
            target_branch=target_branch,
            expected_prior=expected_prior,
            expected_result=expected_result,
            marker=marker,
            mr_iid=mr_iid,
        )
        self.intents.append(intent)
        return intent

    def mark_submitted(self, intent: SandboxIntent) -> None:
        if intent not in self.intents:
            raise LedgerError("intent does not belong to this case ledger")
        if intent.submitted:
            raise LedgerError("intent was already submitted once")
        if intent.outcome != "pending":
            raise LedgerError("intent outcome is already set")
        intent.submitted = True

    def set_outcome(self, intent: SandboxIntent, outcome: str) -> None:
        if intent not in self.intents:
            raise LedgerError("intent does not belong to this case ledger")
        if outcome not in {"pending", "confirmed", "absent", "unknown"}:
            raise LedgerError("unsupported intent outcome")
        intent.outcome = outcome

    def claim_branch(
        self,
        ref: str,
        *,
        intent_id: str,
        ownership_evidence: str,
        head: str | None = None,
        marker: str | None = None,
    ) -> SandboxResource:
        if not isinstance(ownership_evidence, str) or not ownership_evidence.strip():
            raise LedgerError("explicit ownership evidence is required")
        validate_owned_ref(
            ref,
            self.run_id,
            protected_refs=self.protected_refs,
            preexisting_refs=self.preexisting_refs,
        )
        intent = self._intent_for(intent_id)
        if intent.operation not in {"create_ref", "update_ref"} or intent.ref != ref:
            raise LedgerError("branch claim does not match a recorded ref intent")
        resource = SandboxResource(
            kind="branch",
            project_id=self.project_id,
            name=ref,
            owned=True,
            ownership_evidence=ownership_evidence.strip(),
            last_confirmed_head=head,
            marker=marker,
        )
        self.resources[("branch", ref)] = resource
        return resource

    def claim_mr(
        self,
        iid: int,
        *,
        intent_id: str,
        ownership_evidence: str,
        marker: str,
        source_branch: str,
        target_branch: str,
        state: str | None = None,
    ) -> SandboxResource:
        intent = self._intent_for(intent_id)
        if intent.operation != "create_mr":
            raise LedgerError("MR claim requires a recorded create_mr intent")
        if not isinstance(ownership_evidence, str) or not ownership_evidence.strip():
            raise LedgerError("explicit ownership evidence is required")
        if not isinstance(marker, str) or not marker.strip():
            raise LedgerError("MR ownership requires an observed run marker")
        if intent.marker and marker != intent.marker:
            raise LedgerError("MR marker does not match the recorded intent marker")
        if (
            intent.source_branch != source_branch
            or intent.target_branch != target_branch
        ):
            raise LedgerError("MR branches do not match the recorded intent")
        if not isinstance(iid, int) or iid <= 0:
            raise LedgerError("MR IID must be a positive integer")
        name = f"!{iid}"
        resource = SandboxResource(
            kind="mr",
            project_id=self.project_id,
            name=name,
            owned=True,
            ownership_evidence=ownership_evidence.strip(),
            marker=marker,
            iid=iid,
            source_branch=source_branch,
            target_branch=target_branch,
            state=state,
        )
        self.resources[("mr", name)] = resource
        return resource

    def record_unverified(self, kind: str, name: str) -> SandboxResource:
        if (
            kind not in {"branch", "mr"}
            or not isinstance(name, str)
            or not name.strip()
        ):
            raise LedgerError("unverifiable resource needs a kind and name")
        resource = SandboxResource(
            kind=kind,
            project_id=self.project_id,
            name=name,
            owned=False,
            ownership_evidence="",
        )
        self.resources[(kind, name)] = resource
        return resource

    def _intent_for(self, intent_id: str) -> SandboxIntent:
        for intent in self.intents:
            if intent.intent_id == intent_id:
                return intent
        raise LedgerError("intent does not belong to this case ledger")

    def owned_branches(self) -> list[SandboxResource]:
        return [
            resource
            for resource in self.resources.values()
            if resource.kind == "branch" and resource.owned
        ]

    def owned_mrs(self) -> list[SandboxResource]:
        return [
            resource
            for resource in self.resources.values()
            if resource.kind == "mr" and resource.owned
        ]


@dataclasses.dataclass
class ReconcileResult:
    outcome: str
    mr: Mapping[str, Any] | None = None
    head: str | None = None

    def __repr__(self) -> str:
        return f"ReconcileResult(outcome={self.outcome}, has_mr={self.mr is not None})"


@dataclasses.dataclass
class CleanupReport:
    actions: list[str] = dataclasses.field(default_factory=list)
    unresolved: list[str] = dataclasses.field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.unresolved

    def __repr__(self) -> str:
        return (
            f"CleanupReport(actions={len(self.actions)}, "
            f"unresolved={len(self.unresolved)})"
        )


def _normalize_mr_state(value: Any) -> str:
    state = str(value or "").strip().lower()
    if state in {"opened", "open"}:
        return "open"
    if state in {"closed", "merged"}:
        return "closed"
    if state == "locked":
        return "open"
    return "unknown"


def _reconcile_pending_intents(
    ledger: SandboxLedger, backend: Any, report: CleanupReport
) -> tuple[set[str], set[int]]:
    uncertain_refs: set[str] = set()
    uncertain_mrs: set[int] = set()
    for intent in ledger.intents:
        if intent.outcome in {"confirmed", "absent"}:
            continue
        if not intent.submitted:
            continue
        try:
            result = backend.reconcile_intent(intent)
        except Exception:
            result = ReconcileResult(outcome="unknown")
        if isinstance(result, str):
            result = ReconcileResult(outcome=result)
        outcome = getattr(result, "outcome", "unknown")
        if outcome not in {"confirmed", "absent", "unknown"}:
            outcome = "unknown"
        intent.outcome = outcome
        if outcome == "unknown":
            if intent.ref:
                uncertain_refs.add(intent.ref)
            if intent.mr_iid:
                uncertain_mrs.add(intent.mr_iid)
            target = intent.ref or f"!{intent.mr_iid}"
            report.unresolved.append(
                f"project {ledger.project_id} intent {intent.operation} "
                f"{target}: outcome could not be reconciled"
            )
            continue
        if outcome != "confirmed":
            continue
        if intent.operation in {"create_ref", "update_ref"} and intent.ref:
            key = ("branch", intent.ref)
            if key not in ledger.resources:
                try:
                    ledger.claim_branch(
                        intent.ref,
                        intent_id=intent.intent_id,
                        ownership_evidence=(
                            f"reconciled {intent.operation} for run {ledger.run_id}"
                        ),
                        head=getattr(result, "head", None) or intent.expected_result,
                        marker=intent.marker,
                    )
                except Exception:
                    report.unresolved.append(
                        f"project {ledger.project_id} ref {intent.ref}: "
                        "ownership could not be recorded"
                    )
                    uncertain_refs.add(intent.ref)
        elif intent.operation == "create_mr":
            mr_payload = getattr(result, "mr", None)
            if isinstance(mr_payload, Mapping):
                iid = mr_payload.get("iid")
                mr_marker: Any = mr_payload.get("marker") or intent.marker
                source = mr_payload.get("source_branch") or intent.source_branch
                target_branch_payload: Any = (
                    mr_payload.get("target_branch") or intent.target_branch
                )
                state = mr_payload.get("state")
                if (
                    isinstance(iid, int)
                    and not isinstance(iid, bool)
                    and iid > 0
                    and isinstance(source, str)
                    and isinstance(target_branch_payload, str)
                ):
                    try:
                        ledger.claim_mr(
                            iid,
                            intent_id=intent.intent_id,
                            ownership_evidence=(
                                f"reconciled create_mr for run {ledger.run_id}"
                            ),
                            marker=str(mr_marker or ""),
                            source_branch=source,
                            target_branch=target_branch_payload,
                            state=str(state) if state is not None else None,
                        )
                    except Exception:
                        uncertain_mrs.add(iid)
                        report.unresolved.append(
                            f"project {ledger.project_id} MR !{iid}: "
                            "ownership could not be recorded"
                        )
            else:
                report.unresolved.append(
                    f"project {ledger.project_id} intent create_mr: "
                    "reconciled resource was incomplete"
                )
    return uncertain_refs, uncertain_mrs


def cleanup_resources(ledger: SandboxLedger, backend: Any) -> CleanupReport:
    """Reconcile intents, close owned MRs, then delete owned temporary refs."""
    ledger.cleanup_started = True
    report = CleanupReport()
    for (kind, name), resource in ledger.resources.items():
        if not resource.owned:
            report.unresolved.append(
                f"project {resource.project_id} {kind} {name}: " "ownership unverified"
            )
    uncertain_refs, uncertain_mrs = _reconcile_pending_intents(ledger, backend, report)
    for resource in list(ledger.resources.values()):
        if resource.kind != "mr" or not resource.owned:
            continue
        iid = resource.iid
        if iid is None:
            report.unresolved.append(
                f"project {resource.project_id} MR {resource.name}: "
                "identifier unverified"
            )
            continue
        if iid in uncertain_mrs:
            report.unresolved.append(
                f"project {resource.project_id} MR !{iid}: pending outcome"
            )
            continue
        try:
            fresh = backend.get_merge_request(iid)
        except Exception:
            report.unresolved.append(
                f"project {resource.project_id} MR !{iid}: state unreadable"
            )
            continue
        if fresh is None:
            report.unresolved.append(
                f"project {resource.project_id} MR !{iid}: record unavailable"
            )
            continue
        if not isinstance(fresh, Mapping):
            report.unresolved.append(
                f"project {resource.project_id} MR !{iid}: state unreadable"
            )
            continue
        state = _normalize_mr_state(fresh.get("state"))
        if state == "closed":
            resource.state = "closed"
            continue
        if state == "unknown":
            report.unresolved.append(
                f"project {resource.project_id} MR !{iid}: state unrecognized"
            )
            continue
        try:
            backend.close_merge_request(iid)
        except Exception:
            pass
        try:
            confirmed = backend.get_merge_request(iid)
        except Exception:
            confirmed = None
        state_after = (
            _normalize_mr_state(confirmed.get("state"))
            if isinstance(confirmed, Mapping)
            else "unknown"
        )
        if state_after == "closed":
            resource.state = "closed"
            report.actions.append(
                f"project {resource.project_id} MR !{iid}: closed and verified"
            )
        else:
            report.unresolved.append(
                f"project {resource.project_id} MR !{iid}: remains open"
            )
    for resource in list(ledger.resources.values()):
        if resource.kind != "branch" or not resource.owned:
            continue
        ref = resource.name
        if ref in uncertain_refs:
            report.unresolved.append(
                f"project {resource.project_id} ref {ref}: pending outcome"
            )
            continue
        try:
            exists = bool(backend.ref_exists(ref))
        except Exception:
            report.unresolved.append(
                f"project {resource.project_id} ref {ref}: state unreadable"
            )
            continue
        if not exists:
            resource.last_confirmed_head = None
            continue
        try:
            backend.delete_ref(ref)
        except Exception:
            pass
        try:
            remaining = bool(backend.ref_exists(ref))
        except Exception:
            remaining = True
        if not remaining:
            resource.last_confirmed_head = None
            report.actions.append(
                f"project {resource.project_id} ref {ref}: deleted and verified"
            )
        else:
            report.unresolved.append(
                f"project {resource.project_id} ref {ref}: remains present"
            )
    return report


def _intent_identifier(intent: SandboxIntent) -> str:
    target = intent.ref or f"!{intent.mr_iid}"
    return (
        f"project {intent.project_id} run {intent.run_id} "
        f"case {intent.case_id} {intent.operation} {target}"
    )


def submit_once(
    ledger: SandboxLedger,
    intent: SandboxIntent,
    submit: Callable[[], Any],
    confirm: Callable[[], str],
    *,
    expected: str = "confirmed",
    timeout_s: float = 30.0,
    poll_interval_s: float = 0.5,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> SandboxIntent:
    """Submit one write, ignore acknowledgment, and reconcile via fresh reads."""
    ledger.mark_submitted(intent)
    try:
        submit()
    except Exception:
        pass
    deadline = clock() + timeout_s
    while True:
        try:
            status = confirm()
        except Exception:
            status = "unknown"
        if status == expected:
            ledger.set_outcome(intent, status)
            return intent
        if clock() >= deadline:
            ledger.set_outcome(intent, "unknown")
            raise UncertainWriteError(
                f"{_intent_identifier(intent)}: expected outcome not established"
            )
        sleep(poll_interval_s)


def poll_bounded(
    fetch: Callable[[], Any],
    predicate: Callable[[Any], bool],
    *,
    timeout_s: float = 60.0,
    poll_interval_s: float = 1.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    message: str = "bounded wait",
) -> Any:
    """Poll fresh reads within a deadline and raise a safe timeout."""
    deadline = clock() + timeout_s
    while True:
        try:
            value = fetch()
        except Exception:
            value = None
        if value is not None and predicate(value):
            return value
        if clock() >= deadline:
            raise WaitTimeout(message)
        sleep(poll_interval_s)


class SandboxCase:
    """Per-case context manager entering finally before the first mutating intent."""

    def __init__(
        self,
        name: str,
        *,
        run_id: str,
        project_id: int,
        backend: Any,
        protected_refs: Iterable[str] = (),
        preexisting_refs: Iterable[str] = (),
    ) -> None:
        self.run_id = run_id
        self.case_id = name
        self.backend = backend
        self.ledger = SandboxLedger(
            run_id=run_id,
            case_id=name,
            project_id=project_id,
            protected_refs=protected_refs,
            preexisting_refs=preexisting_refs,
        )
        self.cleanup_report: CleanupReport | None = None
        self._entered = False
        self._exited = False

    def __enter__(self) -> "SandboxCase":
        if self._entered:
            raise LedgerError("sandbox case context cannot be entered twice")
        self._entered = True
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Literal[False]:
        if self._exited:
            return False
        self._exited = True
        report = cleanup_resources(self.ledger, self.backend)
        self.cleanup_report = report
        if report.ok:
            return False
        error = CleanupFailureError(report)
        if exc is not None:
            raise error from exc
        raise error

    def branch_ref(self, suffix: str) -> str:
        return owned_branch_ref(self.run_id, f"{self.case_id}-{suffix}")

    def branch_name(self, suffix: str) -> str:
        return owned_branch(self.run_id, f"{self.case_id}-{suffix}")

    def marker(self, suffix: str) -> str:
        return f"{BRANCH_PREFIX}-{self.run_id}-{self.case_id}-{suffix}"


def make_run_id(prefix: str = "run") -> str:
    """Return a unique run identifier for a fresh live sandbox invocation."""
    safe_prefix = re.sub(r"[^A-Za-z0-9._-]", "-", prefix) or "run"
    nonce = os.urandom(4).hex()
    return f"{safe_prefix}-{time.time_ns()}-{nonce}"
