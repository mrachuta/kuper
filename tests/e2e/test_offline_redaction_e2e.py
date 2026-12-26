"""Offline E2E credential redaction contract across CLI boundaries."""

import datetime
import os
import sys
from pathlib import Path

import pytest
from conftest import (
    SECRET,
    A,
    _complete_empty_result,
    _run_cli_script,
    _short_token_result,
    _split_write_script,
    _today_text,
    cli_script,
    html_reports,
    install_stub,
    install_stub_with_token,
    make_result,
    make_row,
    run_cli,
    run_cli_script,
    sha,
    write_config_file,
)
from support import FakeClock, FakeGitLab, FakeResponse, make_commit, make_push_event

from kuper import cli as kuper_cli
from kuper.gitlab_transport import GitLabTransport, GitLabTransportError


def test_configured_credential_embedded_in_collected_content_is_redacted_everywhere(
    monkeypatch, tmp_path, capsys
):
    today = datetime.datetime.now(datetime.timezone.utc).date()
    today_text = today.isoformat()
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    project_path = f"team/{SECRET}"
    branch = f"branch-{SECRET}"
    gitlab.add_project(1, project_path)
    first = make_commit(
        sha("1"),
        message=f"Ship {SECRET} change",
        short_id="first001",
        web_url=(
            f"https://gitlab.example/{project_path}/-/commit/{sha('1')}"
            f"?token={SECRET}"
        ),
    )
    second = make_commit(
        sha("2"),
        message="Second redacted row",
        short_id="second02",
        web_url=f"https://gitlab.example/{project_path}/-/commit/{sha('2')}",
    )
    gitlab.events.append(
        make_push_event(1, branch, A, sha("1"), f"{today_text}T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, branch, A, sha("2"), f"{today_text}T10:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, sha("1"), [first])
    gitlab.add_range(1, A, sha("2"), [second])
    gitlab.diffs[("1", sha("1"))] = [
        {
            "old_path": "a.py",
            "new_path": "a.py",
            "diff": f"+secret {SECRET} value",
            "new_file": False,
        }
    ]
    gitlab.diffs[("1", sha("2"))] = FakeResponse(
        {"message": "diff failed"}, status_code=500
    )

    def fake_config(self, path=None):
        return {"token": SECRET, "excludes": [], "author_emails": []}

    def fake_transport(self, instance, token):
        return GitLabTransport(
            instance,
            token,
            http_client=gitlab,
            clock=clock.monotonic,
            sleeper=clock.sleep,
            wall_clock=clock.wall,
        )

    monkeypatch.setattr(kuper_cli.KuperService, "get_config", fake_config)
    monkeypatch.setattr(kuper_cli.KuperService, "create_transport", fake_transport)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper",
            "--instance",
            "https://gitlab.example",
            "--start-date",
            today_text,
            "--end-date",
            today_text,
            "--report",
        ],
    )

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()
    assert exc.value.code == 1

    captured = capsys.readouterr()
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    assert SECRET not in str(reports[0])
    html_report = reports[0].read_text(encoding="utf-8")
    assert SECRET not in captured.out + captured.err
    assert SECRET not in html_report
    assert "Ship *** change" in captured.out or "Ship *** change" in html_report
    assert "Ship *** change" in html_report
    assert "team/***" in captured.out
    assert "team/***" in html_report
    assert "branch-***" in html_report
    assert "token=***" in html_report
    assert "+secret *** value" in html_report
    assert "Second redacted row" not in html_report
    assert (
        "GAP [content deduplication] team/***@branch-*** commit 22222222" in html_report
    )
    assert "Coverage status:</strong> incomplete" in html_report
    assert "Coverage status: incomplete" in captured.out
    assert "Report generated:" in captured.out


def test_collection_and_write_errors_redact_configured_credential(
    monkeypatch, tmp_path, capsys
):
    from kuper.gitlab_activity import KuperAPIError
    from kuper.gitlab_transport import GitLabTransportError

    install_stub(monkeypatch, make_result([make_row()]))

    def fail_collection_with_api_error(self, *args, **kwargs):
        raise KuperAPIError(f"Could not fetch GitLab events: denied for token {SECRET}")

    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_gitlab_commits",
        fail_collection_with_api_error,
    )

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert SECRET not in str(exc.value)
    assert "***" in str(exc.value)
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err
    assert html_reports(tmp_path) == []

    def fail_collection_with_transport_error(self, *args, **kwargs):
        raise GitLabTransportError(
            f"Could not fetch GitLab events: upstream rejected {SECRET}"
        )

    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_gitlab_commits",
        fail_collection_with_transport_error,
    )

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert SECRET not in str(exc.value)
    assert "***" in str(exc.value)
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err
    assert html_reports(tmp_path) == []

    from kuper import gitlab_activity

    install_stub(monkeypatch, make_result([make_row()]))

    def fail_replace(source, destination):
        raise OSError(f"simulated replace failure for {SECRET}")

    monkeypatch.setattr(gitlab_activity.os, "replace", fail_replace)

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert SECRET not in str(exc.value)
    assert "***" in str(exc.value)
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err
    assert "Report generated:" not in captured.out
    assert html_reports(tmp_path) == []
    assert list(tmp_path.iterdir()) == []


def test_unexpected_exception_after_config_redacts_interpreter_diagnostics(tmp_path):
    src = Path(__file__).resolve().parents[2] / "src"
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    script = cli_script(
        f"""
TOKEN = os.environ["KUPER_TEST_TOKEN"]

class BoomService:
    def get_config(self, path=None):
        return {{"token": TOKEN, "excludes": [], "author_emails": []}}

    def create_transport(self, instance, token):
        raise RuntimeError("unexpected transport setup failure for " + token)

kuper_cli.KuperService = BoomService
""",
        today=today,
        report=True,
    )
    env = os.environ.copy()
    env["KUPER_TEST_TOKEN"] = SECRET
    proc = run_cli_script(script, tmp_path, env=env)
    combined = proc.stdout + proc.stderr
    assert proc.returncode != 0
    assert SECRET not in combined
    assert "RuntimeError" in combined
    assert "unexpected transport setup failure for ***" in combined
    assert html_reports(tmp_path) == []


def test_integer_system_exit_after_config_preserves_exit_code(
    monkeypatch, tmp_path, capsys
):
    install_stub_with_token(monkeypatch, make_result([make_row()]), SECRET)

    def stop_with_code(self, *args, **kwargs):
        raise SystemExit(7)

    monkeypatch.setattr(kuper_cli.KuperService, "get_gitlab_commits", stop_with_code)

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 7
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err
    assert html_reports(tmp_path) == []


@pytest.mark.parametrize(
    ("name", "token", "config_text", "fragments"),
    [
        (
            "malformed_yaml_word",
            "YAML",
            'token: "YAML"\n: :\n',
            ("invalid", "config file"),
        ),
        (
            "invalid_excludes_word",
            "Error",
            'token: "Error"\nexcludes: repo-a\n',
            ("excludes", "list of strings"),
        ),
        (
            "non_mapping_word",
            "mapping",
            "- token: mapping\n",
            ("config file", "YAML"),
        ),
    ],
)
def test_config_diagnostic_redacts_colliding_token_in_subprocess(
    tmp_path, name, token, config_text, fragments
):
    workdir = tmp_path / name
    workdir.mkdir()
    (workdir / "config.yaml").write_text(config_text, encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = cli_script(
        f"""
def _forbidden_transport(self, instance, token):
    raise AssertionError("transport must not be created before config validation")


kuper_cli.KuperService.create_transport = _forbidden_transport
""",
        today=today,
        report=True,
    )

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    for fragment in fragments:
        assert fragment in combined
    assert "Traceback" not in combined
    assert "commmits" not in combined
    assert "Fetching commits" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize(
    "token, marker, forbid_star",
    [("***", "[REDACTED]", True)],
)
def test_report_written_safely_with_credential_in_subprocess(
    tmp_path, token, marker, forbid_star
):
    workdir = tmp_path / f"report-ok-{len(token)}-{token.count('*')}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    today = _today_text()
    result = _short_token_result(token, "https://gitlab.example")
    script = cli_script(
        f"""
kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)
kuper_cli.KuperService.get_gitlab_commits = lambda self, *args, **kwargs: {result!r}
""",
        today=today,
        report=True,
    )

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    if forbid_star:
        assert "*" not in combined
        assert marker in combined
    assert "Report generated:" in combined
    assert "Traceback" not in combined
    reports = html_reports(workdir)
    assert len(reports) == 1
    report_text = reports[0].read_text(encoding="utf-8")
    assert token not in report_text
    assert marker in report_text
    if forbid_star:
        assert "*" not in report_text


def test_token_complete_with_incomplete_coverage_identifies_incomplete_without_leak(
    monkeypatch, tmp_path, capsys
):
    token = "complete"
    gap = {
        "stage": "push evidence",
        "scope": "team/repo@main event 9",
        "reason": "unverified push range",
        "description": "Direct range lookup returned nothing.",
    }
    row = make_row(sha="1" * 40, short_sha="11111111", message="Verified row")
    install_stub_with_token(
        monkeypatch,
        make_result(
            [row],
            status="incomplete",
            gaps=[gap],
            detail="not_requested",
        ),
        token,
    )

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    captured = capsys.readouterr()
    out = captured.out
    assert token not in out + captured.err
    assert "in***" not in out
    assert "Coverage status: NOT VERIFIED" in out
    assert "No qualifying commits found within the verified scope." not in out
    assert "Verification failed: required evidence is missing" in out
    assert "GAP [push evidence] team/repo@main event 9: unverified push range" in out
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert token not in html_report
    assert "in***" not in html_report
    assert "Coverage status:</strong> NOT VERIFIED" in html_report
    assert "No qualifying commits found within the verified scope." not in html_report
    assert "GAP [push evidence] team/repo@main event 9: unverified push range" in (
        html_report
    )
    assert "Verified row" in html_report


@pytest.mark.parametrize("stream", ["stdout"])
def test_split_credential_redacted_across_same_stream_writes(tmp_path, stream):
    workdir = tmp_path / f"split-same-{stream}"
    workdir.mkdir()
    token = "split-credential-9001"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.{stream}.write("safe-before " + {token[:7]!r})',
        f"sys.{stream}.flush()",
        f'sys.{stream}.write({token[7:]!r} + " safe-after\\n")',
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in proc.stdout
    assert token not in proc.stderr
    assert token not in combined
    assert "safe-before " in combined
    assert "safe-after" in combined
    assert "***" in combined
    assert "commmits" in proc.stdout
    assert "(c) 2026" in proc.stdout
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


def test_unmatched_stdout_prefix_survives_stderr_write_and_redacts_later_completion(
    tmp_path,
):
    workdir = tmp_path / "route-then-complete"
    workdir.mkdir()
    token = "route-credential-9014"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stdout.write("stdout-before " + {token[:7]!r})',
        "sys.stdout.flush()",
        'sys.stderr.write("stderr-safe\\n")',
        "sys.stderr.flush()",
        f'sys.stdout.write({token[7:]!r} + " stdout-after\\n")',
        "sys.stdout.flush()",
        "raise SystemExit(0)",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in proc.stdout
    assert token not in proc.stderr
    assert token not in combined
    assert "stdout-before " + token[:7] in proc.stdout
    assert "stdout-after" in proc.stdout
    assert "***" in proc.stdout
    assert "stderr-safe" in proc.stderr
    assert "stderr-safe" not in proc.stdout
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


def test_redaction_contract_subprocess_text_system_exit_redacted_once(tmp_path):
    workdir = tmp_path / "contract-text-exit"
    workdir.mkdir()
    token = "exit-contract-1101"
    write_config_file(workdir / "config.yaml", token)
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = cli_script(
        f"""
kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)


def _stop(self, *args, **kwargs):
    raise SystemExit("Error: " + {token!r} + " halted")


kuper_cli.KuperService.get_gitlab_commits = _stop
""",
        today=today,
        report=True,
    )

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    assert "Error: *** halted" in proc.stderr
    assert proc.stderr.count("halted") == 1
    assert proc.stderr.endswith("\n")
    assert "Traceback" not in proc.stderr
    assert "Report generated:" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize("existing_destination", [False, True])
def test_redaction_contract_subprocess_report_refusal_leaves_no_new_artifact(
    tmp_path, existing_destination
):
    workdir = tmp_path / f"refusal-{existing_destination}"
    workdir.mkdir()
    token = "div"
    write_config_file(workdir / "config.yaml", token)
    existing = workdir / "commit_report_devuser_2026-12-22_00-00-00.html"
    if existing_destination:
        existing.write_text("PRE-EXISTING", encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    result = make_result([make_row(message="Plain conflict row")])
    script = _split_write_script(
        src,
        _today_text(),
        [
            "pass",
        ],
        result,
    )
    script = (
        "import datetime as _dt\n"
        "class _FixedDateTime(_dt.datetime):\n"
        "    @classmethod\n"
        "    def now(cls, tz=None):\n"
        "        return cls(2026, 12, 22, 0, 0, 0)\n"
        + script.replace(
            "from kuper import cli as kuper_cli",
            "from kuper import cli as kuper_cli\nkuper_cli.datetime.datetime = _FixedDateTime",
            1,
        ).replace("kuper_cli.main()", 'sys.argv.append("--report")\nkuper_cli.main()')
    )

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    assert "Report generated:" not in combined
    assert "Traceback" not in combined
    assert "credential" in combined or "conflict" in combined
    assert html_reports(workdir) == ([existing] if existing_destination else [])
    if existing_destination:
        assert existing.read_text(encoding="utf-8") == "PRE-EXISTING"
    assert list(workdir.glob("*.tmp")) == []
    assert list(workdir.glob(".*.tmp")) == []
