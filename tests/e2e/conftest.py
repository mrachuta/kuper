"""Shared offline fixtures and subprocess helpers for E2E tests."""

import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from kuper import cli as kuper_cli
from kuper.gitlab_activity import (
    KuperAPIError,
    KuperOutput,
    KuperReportError,
    KuperService,
)
from kuper.gitlab_transport import GitLabTransport, GitLabTransportError

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
sys.path.insert(0, str(ROOT / "tests" / "unit"))

from support import (  # noqa: E402
    DecodeErrorResponse,
    FakeClock,
    FakeGitLab,
    FakeResponse,
    NullJsonResponse,
    make_commit,
    make_push_event,
    make_real_response,
    run_collect,
)

SECRET = "secret-token-contract-987"


ROW_URL = "https://gitlab.example/team/repo/-/commit/" + "aaaa" * 10


def make_row(
    sha="a" * 40,
    short_sha="aaaaaaaa",
    repo_name="team/repo",
    branch="main",
    date="2026-12-22 10:15",
    url=ROW_URL,
    message="Ship trustworthy reporting",
    diff="",
    detail="not_requested",
):
    return {
        "sha": sha,
        "short_sha": short_sha,
        "repo_name": repo_name,
        "branch": branch,
        "date": date,
        "url": url,
        "message": message,
        "diff": diff,
        "detail": detail,
        "project_id": 11,
    }


def make_result(
    commits, status="complete", gaps=None, detail="not_requested", advisories=None
):
    return {
        "status": status,
        "commits": commits,
        "gaps": gaps or [],
        "advisories": advisories or [],
        "detail": detail,
        "period": {
            "start": "2026-12-22",
            "end": "2026-12-22",
            "start_at": "2026-12-22T00:00:00+00:00",
            "end_at": "2026-12-23T00:00:00+00:00",
            "cutoff": "2026-12-23T00:00:00+00:00",
        },
        "scope": {
            "instance": "https://gitlab.example",
            "account": "dev@example.com",
            "aliases": [],
            "excludes": [],
            "projects": ["team/repo"],
            "pairs": ["team/repo@main"],
        },
    }


def install_stub(monkeypatch, result):
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_config",
        lambda self, path=None: {
            "token": SECRET,
            "excludes": [],
            "author_emails": [],
        },
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "create_transport",
        lambda self, instance, token: object(),
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_current_user",
        lambda self, instance, token, transport=None: {
            "email": "dev@example.com",
            "username": "devuser",
        },
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_gitlab_commits",
        lambda self, *args, **kwargs: result,
    )


def run_cli(
    monkeypatch,
    tmp_path,
    *extra,
    start_date="2026-12-22",
    end_date="2026-12-22",
):
    monkeypatch.chdir(tmp_path)
    argv = [
        "kuper",
        "--instance",
        "https://gitlab.example",
        "--start-date",
        start_date,
    ]
    if end_date is not None:
        argv.extend(["--end-date", end_date])
    argv.extend(extra)
    monkeypatch.setattr(kuper_cli.sys, "argv", argv)
    kuper_cli.main()


def html_reports(tmp_path):
    return sorted(Path(tmp_path).glob("commit_report_*.html"))


A = "a" * 40


B = "b" * 40


def sha(char):
    return char * 40


NOTICE_PL = (
    "Niniejszy raport ma charakter zestawienia technicznego i może obejmować "
    "commity dodatkowe (kontekstowe, porządkowe lub inne niż działalność twórcza). "
    "Wykaz commitów zakwalifikowanych jako praca twórcza określa powiązana notatka "
    "autora w systemie raportowania — wyłącznie oba dokumenty łącznie (wraz z "
    "właściwą akceptacją/ewidencją wg umowy lub regulaminu) stanowią podstawę do "
    "dokumentowania honorarium autorskiego."
)


def fixed_generation(monkeypatch, timestamp):
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", timestamp):
        timestamp = f"{timestamp} 00:00 UTC"
    monkeypatch.setattr(
        kuper_cli, "utc_generation_timestamp", lambda now=None: timestamp, raising=False
    )


def header_region(html_report):
    return html_report.split("</header>", 1)[0]


def header_after_title(html_report):
    after_title = html_report.split("</h1>", 1)[1].lstrip()
    match = re.match(r'<p[^>]*\blang="pl"[^>]*>(.*?)</p>', after_title, re.DOTALL)
    return match.group(1) if match else None


def header_generated_timestamp(html_report):
    match = re.search(
        r"<strong>Generated \(UTC\):</strong>\s*"
        r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC)",
        html_report,
    )
    return match.group(1) if match else None


def install_stub_with_token(monkeypatch, result, token):
    install_stub(monkeypatch, result)
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_config",
        lambda self, path=None: {
            "token": token,
            "excludes": [],
            "author_emails": [],
        },
    )


CONFIG_DUMMY_TOKEN = "dummy-config-credential-3501"


CONFIG_SOURCE_SENTINEL = "NONCREDENTIAL-SOURCE-SENTINEL-4721"


CONFIG_UNREADABLE = object()


def install_real_config_cli(monkeypatch, workdir, clock=None, gitlab=None):
    """Keep the real loader and CLI, replacing only transport setup."""
    clock = clock or FakeClock()
    gitlab = gitlab if gitlab is not None else FakeGitLab(clock)
    created = []

    def fake_transport(self, instance, token):
        created.append(token)
        return GitLabTransport(
            instance,
            token,
            http_client=gitlab,
            clock=clock.monotonic,
            sleeper=clock.sleep,
            wall_clock=clock.wall,
        )

    monkeypatch.setattr(kuper_cli.KuperService, "create_transport", fake_transport)
    monkeypatch.chdir(workdir)
    return gitlab, created


def invoke_config_cli(monkeypatch, *extra):
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    argv = [
        "kuper",
        "--instance",
        "https://gitlab.example",
        "--start-date",
        today,
        "--end-date",
        today,
    ]
    argv.extend(extra)
    monkeypatch.setattr(kuper_cli.sys, "argv", argv)
    kuper_cli.main()


def _cli_output(captured, exc=None):
    parts = [captured.out, captured.err]
    if exc is not None and isinstance(exc.value.code, str):
        parts.append(exc.value.code)
    return "\n".join(parts)


def _cli_exit_status(exc):
    code = exc.value.code
    if isinstance(code, str):
        return 1 if code.strip() else 0
    return code


def write_config_file(
    path, token, excludes=None, aliases=None, include_excludes_key=True
):
    lines = [f"token: {json.dumps(token)}"]
    if include_excludes_key:
        if excludes:
            lines.append("excludes:")
            lines.extend(f"  - {json.dumps(exclude)}" for exclude in excludes)
        else:
            lines.append("excludes: []")
    if aliases:
        lines.append("author_emails:")
        lines.extend(f"  - {json.dumps(alias)}" for alias in aliases)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _today_text():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def _pipeline_fixture(clock, projects):
    """Build a simulated GitLab with one commit per (pid, path, email)."""
    gitlab = FakeGitLab(clock)
    today = _today_text()
    for index, (pid, path, email) in enumerate(projects, start=1):
        gitlab.add_project(pid, path)
        branch = "main"
        after = sha(str(index))
        gitlab.events.append(
            make_push_event(
                pid,
                branch,
                A,
                after,
                f"{today}T09:00:00Z",
                event_id=pid,
            )
        )
        gitlab.add_range(
            pid,
            A,
            after,
            [make_commit(after, email=email, message=f"Commit in {path}")],
        )
    return gitlab


def _scope_line(output):
    return next(
        line for line in output.splitlines() if line.startswith("Report scope: ")
    )


def scenario_scope(scope_line):
    return scope_line.split("Report scope: ", 1)[1]


def _exclusion_fixture(clock):
    today = _today_text()
    gitlab = FakeGitLab(clock)
    projects = [
        (1, "team/repo", "EXCLUDED-TEAM-REPO-COMMIT"),
        (2, "archive/old", "EXCLUDED-ARCHIVE-ROOT-COMMIT"),
        (3, "archive/old/child", "EXCLUDED-ARCHIVE-CHILD-COMMIT"),
        (4, "team/repo-tools", "INCLUDED-SIBLING-COMMIT"),
    ]
    for pid, path, message in projects:
        gitlab.add_project(pid, path)
        after = sha(str(pid))
        gitlab.events.append(
            make_push_event(pid, "main", A, after, f"{today}T09:00:00Z", event_id=pid)
        )
        commit = make_commit(
            after,
            message=message,
            web_url=f"https://gitlab.example/{path}/-/commit/{after}",
        )
        gitlab.add_range(pid, A, after, [commit])
        gitlab.add_mr(
            pid,
            100 + pid,
            f"feature-{pid}",
            "main",
            merge_commit_sha=sha("9"),
            commits=[commit],
        )
    return gitlab, projects


def _assert_token_only_in_auth_header(gitlab, token):
    assert gitlab.calls
    for call in gitlab.calls:
        assert call["headers"] == {"PRIVATE-TOKEN": token}
        assert token not in call["url"]
        assert token not in str(call["params"])
        assert call["url"].startswith("https://gitlab.example/")
        assert call["timeout"] is not None
        assert call["allow_redirects"] is False


def python_script(body="", *, imports=(), argv=None, call=None):
    """Assemble an inline Python script from reusable boilerplate sections."""
    lines = list(imports)
    if body:
        lines.extend(body.strip("\n").splitlines())
    if argv is not None:
        lines.append(f"sys.argv = {argv!r}")
    if call is not None:
        lines.append(call)
    return "\n".join(lines) + "\n"


def cli_script(
    body="",
    *,
    today=None,
    report=False,
    extra_args=(),
    imports=("import os, sys", "from kuper import cli as kuper_cli"),
    call="kuper_cli.main()",
):
    """Build a CLI subprocess script with the standard argv and main call."""
    today = today or _today_text()
    argv = [
        "kuper",
        "--instance",
        "https://gitlab.example",
        "--start-date",
        today,
        "--end-date",
        today,
    ]
    if report:
        argv.append("--report")
    argv.extend(extra_args)
    return python_script(body, imports=imports, argv=argv, call=call)


def _subprocess_env(env=None):
    full_env = os.environ.copy()
    pythonpath = full_env.get("PYTHONPATH")
    full_env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(SRC), pythonpath) if part
    )
    if env:
        full_env.update(env)
    return full_env


def _run_python(argv, cwd, env=None, timeout=60):
    return subprocess.run(
        [sys.executable, *argv],
        cwd=cwd,
        env=_subprocess_env(env),
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def run_cli_script(script, cwd, env=None, timeout=60):
    """Run an inline Python CLI script with src on PYTHONPATH (offline)."""
    return _run_python(["-c", script], cwd, env=env, timeout=timeout)


_run_cli_script = run_cli_script


def _short_token_result(token, base_url):
    return {
        "status": "complete",
        "commits": [
            {
                "repo_name": f"team/{token}-repo",
                "url": f"{base_url}/{token}/commit/1",
                "message": f"shipped {token} marker",
                "diff": f"+diff {token} line",
                "short_sha": "abc12345",
                "branch": f"{token}-branch",
                "date": "2026-12-22 08:00",
                "detail": "available",
            }
        ],
        "gaps": [],
        "detail": "available",
        "period": {},
        "scope": {
            "instance": base_url,
            "account": "dev@example.com",
            "authors": ["dev@example.com"],
            "excludes": [],
            "projects": [f"team/{token}-repo"],
            "pairs": [f"team/{token}-repo@{token}-branch"],
        },
    }


def _complete_empty_result():
    return {
        "status": "complete",
        "commits": [],
        "gaps": [],
        "detail": "not_requested",
        "period": {},
        "scope": {
            "instance": "https://gitlab.example",
            "account": "dev@example.com",
            "authors": ["dev@example.com"],
            "excludes": [],
            "projects": [],
            "pairs": [],
        },
    }


def _split_write_script(src, today, body_lines, result):
    body = "\n".join("    " + line for line in body_lines)
    return f"""
import atexit
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

_RESULT = {result!r}
kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)


def _commits(self, *args, **kwargs):
{body}
    return _RESULT


kuper_cli.KuperService.get_gitlab_commits = _commits
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
]
kuper_cli.main()
"""


E1_STAGES = [
    ("events_first", "decode"),
    ("events_first", "null"),
    ("events_later", "decode"),
    ("events_later", "null"),
    ("project_metadata", "decode"),
    ("project_metadata", "null"),
    ("probe", "decode"),
    ("probe", "null"),
    ("actual_range", "decode"),
    ("actual_range", "null"),
    ("classification", "decode"),
    ("classification", "null"),
]


def _stage_setup(stage, payload_kind, token):
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    today = _today_text()
    detail = f"decoder {token} parser excerpt <script>alert(1)</script>"
    payload = (
        DecodeErrorResponse(detail) if payload_kind == "decode" else NullJsonResponse()
    )
    if stage in {"events_first", "events_later"}:
        if stage == "events_first":
            gitlab.sequences["/api/v4/events"] = [payload]
        else:
            gitlab.add_project(1, "team/repo")
            event = make_push_event(
                1, "main", A, sha("1"), f"{today}T09:00:00Z", event_id=1
            )
            gitlab.sequences["/api/v4/events"] = [
                FakeResponse([event], links={"next": {"url": "/api/v4/events?page=2"}}),
                payload,
            ]
    elif stage == "project_metadata":
        gitlab.add_project(1, "team/repo")
        gitlab.events.append(
            make_push_event(1, "main", A, sha("1"), f"{today}T09:00:00Z", event_id=1)
        )
        gitlab.overrides["/api/v4/projects/1"] = payload
    elif stage == "probe":
        gitlab.add_project(1, "team/repo")
        gitlab.events.append(
            make_push_event(1, "main", A, sha("1"), f"{today}T09:00:00Z", event_id=1)
        )
        gitlab.range_sequences[("1", A, A)] = [payload]
    elif stage == "actual_range":
        gitlab.add_project(1, "team/repo")
        gitlab.events.append(
            make_push_event(1, "main", A, sha("1"), f"{today}T09:00:00Z", event_id=1)
        )
        gitlab.range_sequences[("1", A, sha("1"))] = [payload]
    else:
        gitlab.add_project(1, "team/repo")
        commit_sha = sha("1")
        gitlab.events.append(
            make_push_event(1, "main", A, commit_sha, f"{today}T09:00:00Z", event_id=1)
        )
        gitlab.add_range(1, A, commit_sha, [make_commit(commit_sha)])
        gitlab.commit_mrs[("1", commit_sha)] = payload
    return gitlab


def _terminal_throttle():
    return FakeResponse({"message": "too many requests"}, status_code=429, headers={})


def _install_capturing_cli(monkeypatch, workdir, clock, gitlab, token):
    from kuper.gitlab_transport import GitLabTransport as Transport

    write_config_file(workdir / "config.yaml", token)
    transports = []

    def fake_transport(self, instance, token_value):
        transport = Transport(
            instance,
            token_value,
            http_client=gitlab,
            clock=clock.monotonic,
            sleeper=clock.sleep,
            wall_clock=clock.wall,
        )
        transports.append(transport)
        return transport

    monkeypatch.setattr(kuper_cli.KuperService, "create_transport", fake_transport)
    monkeypatch.chdir(workdir)
    return transports


def _terminal_stage_setup(stage):
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    today = _today_text()
    if stage == "profile":
        gitlab.sequences["/api/v4/user"] = [_terminal_throttle()]
    elif stage == "events_continuation":
        gitlab.add_project(1, "team/repo")
        event = make_push_event(
            1, "main", A, sha("1"), f"{today}T09:00:00Z", event_id=1
        )
        gitlab.sequences["/api/v4/events"] = [
            FakeResponse([event], links={"next": {"url": "/api/v4/events?page=2"}}),
            _terminal_throttle(),
        ]
    elif stage == "project_lookup":
        gitlab.add_project(1, "team/repo")
        gitlab.add_project(2, "team/other")
        gitlab.events.append(
            make_push_event(1, "main", A, sha("1"), f"{today}T09:00:00Z", event_id=1)
        )
        gitlab.events.append(
            make_push_event(2, "main", A, sha("2"), f"{today}T10:00:00Z", event_id=2)
        )
        gitlab.overrides["/api/v4/projects/2"] = _terminal_throttle()
    elif stage == "probe":
        gitlab.add_project(1, "team/repo")
        gitlab.events.append(
            make_push_event(1, "main", A, sha("1"), f"{today}T09:00:00Z", event_id=1)
        )
        gitlab.range_sequences[("1", A, A)] = [_terminal_throttle()]
    elif stage == "range":
        gitlab.add_project(1, "team/repo")
        gitlab.events.append(
            make_push_event(1, "main", A, B, f"{today}T09:00:00Z", event_id=1)
        )
        gitlab.events.append(
            make_push_event(
                1, "main", "c" * 40, "d" * 40, f"{today}T10:00:00Z", event_id=2
            )
        )
        gitlab.add_range(
            1,
            A,
            B,
            [
                make_commit(
                    sha("1"),
                    message="Verified before terminal range",
                    web_url="https://gitlab.example/team/repo/-/commit/" + sha("1"),
                )
            ],
        )
        gitlab.range_sequences[("1", "c" * 40, "d" * 40)] = [_terminal_throttle()]
    else:
        gitlab.add_project(1, "team/repo")
        first_sha = sha("1")
        second_sha = sha("2")
        gitlab.events.append(
            make_push_event(1, "main", A, sha("3"), f"{today}T09:00:00Z", event_id=1)
        )
        gitlab.add_range(
            1,
            A,
            sha("3"),
            [
                make_commit(
                    first_sha,
                    message="Verified before terminal classification",
                    web_url=("https://gitlab.example/team/repo/-/commit/" + first_sha),
                ),
                make_commit(
                    second_sha,
                    message="Rejected at terminal classification",
                    web_url=("https://gitlab.example/team/repo/-/commit/" + second_sha),
                ),
            ],
        )
        gitlab.commit_mrs[("1", second_sha)] = _terminal_throttle()
    return gitlab
