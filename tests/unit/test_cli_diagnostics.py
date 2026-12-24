"""Unit regressions for CLI redaction wording and exit routing (FR-003/FR-005)."""

import pytest

from kuper import cli as kuper_cli
from kuper.gitlab_activity import KuperAPIError

EMPTY_COMPLETE_RESULT = {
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


def _install_cli(monkeypatch, tmp_path, token, collector):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper",
            "--instance",
            "https://gitlab.example",
            "--start-date",
            "2026-12-22",
            "--end-date",
            "2026-12-22",
        ],
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_config",
        lambda self, path=None: {
            "token": token,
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
    monkeypatch.setattr(kuper_cli.KuperService, "get_gitlab_commits", collector)


def _complete(monkeypatch, tmp_path, token):
    _install_cli(
        monkeypatch,
        tmp_path,
        token,
        lambda self, *args, **kwargs: EMPTY_COMPLETE_RESULT,
    )


def test_safe_cli_message_picks_safe_variant_or_suppresses():
    assert (
        kuper_cli._safe_cli_message(("Error: TOKEN here", "safe wording"), "TOKEN")
        == "safe wording"
    )
    assert kuper_cli._safe_cli_message(("Error: TOKEN here",), "TOKEN") is None
    assert kuper_cli._safe_cli_message(("plain wording",), "   ") == ("plain wording")


def test_display_status_and_footer_alternatives_and_exhaustion():
    assert kuper_cli._display_status("incomplete", "incomplete") == ("NOT VERIFIED")
    assert kuper_cli._display_status("complete", "complete") == "VERIFIED"
    assert kuper_cli._display_status("STATUS", "S") is None
    assert kuper_cli._display_status("complete", "token") == "complete"
    assert kuper_cli._incomplete_footer("incomplete") == (
        "Verification failed: required evidence is missing; output above is partial."
    )
    assert kuper_cli._incomplete_footer("e") is None


def test_gap_lines_keep_fields_for_guard_redaction():
    assert kuper_cli._gap_lines(
        [
            {
                "stage": "push evidence",
                "scope": "team/repo@main event 1",
                "reason": "unverified push range",
                "description": "Direct range lookup returned nothing.",
            }
        ]
    ) == [
        "GAP [push evidence] team/repo@main event 1: unverified push range - "
        "Direct range lookup returned nothing."
    ]


def test_main_routes_service_error_through_guard_and_exits_numerically(
    monkeypatch, tmp_path, capsys
):
    token = "svc-token-010"

    def fail(self, *args, **kwargs):
        raise KuperAPIError(f"denied {token} twice {token}")

    _install_cli(monkeypatch, tmp_path, token, fail)

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert token not in combined
    assert captured.err.count("denied") == 1
    assert "***" in captured.err
    assert "Traceback" not in captured.err
    assert token not in str(exc.value)


def test_main_routes_string_system_exit_once_with_terminator(
    monkeypatch, tmp_path, capsys
):
    token = "exit-token-010"

    def stop(self, *args, **kwargs):
        raise SystemExit(f"Error: {token} halted")

    _install_cli(monkeypatch, tmp_path, token, stop)

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert token not in captured.out + captured.err
    assert captured.err.count("halted") == 1
    assert "Error: *** halted" in captured.err
    assert captured.err.endswith("\n")
    assert "Traceback" not in captured.err
    assert token not in str(exc.value)


def test_main_preserves_integer_and_none_system_exit_codes(monkeypatch, tmp_path):
    for code in (7, None):

        def stop(self, *args, **kwargs):
            raise SystemExit(code)

        _install_cli(monkeypatch, tmp_path, "int-token-010", stop)
        with pytest.raises(SystemExit) as exc:
            kuper_cli.main()
        assert exc.value.code == code


def test_main_routes_unexpected_exception_traceback_through_guard(
    monkeypatch, tmp_path, capsys
):
    token = "trace-token-010"

    def boom(self, *args, **kwargs):
        raise RuntimeError(f"boom {token} end")

    _install_cli(monkeypatch, tmp_path, token, boom)

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert token not in captured.out + captured.err
    assert "Traceback (most recent call last)" in captured.err
    assert "RuntimeError: boom *** end" in captured.err
    assert captured.err.count("RuntimeError: boom") == 1


def test_main_status_wording_exhaustion_exits_without_unsafe_wording(
    monkeypatch, tmp_path, capsys
):
    token = "S"
    result = dict(EMPTY_COMPLETE_RESULT)
    result.update({"status": "STATUS", "gaps": []})
    _install_cli(
        monkeypatch,
        tmp_path,
        token,
        lambda self, *args, **kwargs: result,
    )

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert token not in captured.out + captured.err
    assert "coverage status cannot be displayed safely" in captured.err.lower()
    assert "Traceback" not in captured.err
    assert token not in str(exc.value)


def test_main_normalizes_non_mapping_result(monkeypatch, tmp_path, capsys):
    token = "shape-token-011"
    _install_cli(monkeypatch, tmp_path, token, lambda self, *args, **kwargs: None)

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert token not in combined
    assert "Report incomplete" in combined or "Coverage status: incomplete" in combined


def test_main_status_wording_suppression_exits_one(monkeypatch, tmp_path, capsys):
    token = "S"
    result = dict(EMPTY_COMPLETE_RESULT)
    result.update({"status": "STATUS", "gaps": []})
    _install_cli(monkeypatch, tmp_path, token, lambda self, *args, **kwargs: result)
    monkeypatch.setattr(kuper_cli, "_safe_cli_message", lambda *args, **kwargs: None)

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    assert token not in captured.out + captured.err
    assert "Traceback" not in captured.out + captured.err


def test_main_report_error_with_empty_detail_exits_silently(
    monkeypatch, tmp_path, capsys
):
    token = "report-empty-012"
    _complete(monkeypatch, tmp_path, token)
    kuper_cli.sys.argv.append("--report")

    def fail_report(self, *args, **kwargs):
        from kuper.gitlab_activity import KuperReportError

        raise KuperReportError("")

    monkeypatch.setattr(kuper_cli.KuperOutput, "generate_report", fail_report)
    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert token not in combined
    assert "Report generated:" not in combined
    assert "Error:" not in combined
    assert "Traceback" not in combined


def test_main_string_exit_withheld_when_redaction_stored_empty(
    monkeypatch, tmp_path, capsys
):
    token = "stored-empty-013"

    def stop(self, *args, **kwargs):
        raise SystemExit("Error: " + token + " halted")

    _install_cli(monkeypatch, tmp_path, token, stop)
    monkeypatch.setattr(kuper_cli, "redact_secret_text", lambda value, secret: "")

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    assert token not in captured.out + captured.err
    assert str(exc.value) == ""
