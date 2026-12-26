"""Offline E2E local YAML config and CLI robustness contracts."""

import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import (
    CONFIG_DUMMY_TOKEN,
    CONFIG_SOURCE_SENTINEL,
    CONFIG_UNREADABLE,
    E1_STAGES,
    A,
    B,
    _assert_token_only_in_auth_header,
    _cli_exit_status,
    _cli_output,
    _exclusion_fixture,
    _install_capturing_cli,
    _pipeline_fixture,
    _scope_line,
    _stage_setup,
    _terminal_stage_setup,
    _terminal_throttle,
    _today_text,
    html_reports,
    install_real_config_cli,
    invoke_config_cli,
    scenario_scope,
    sha,
    write_config_file,
)
from support import (
    DecodeErrorResponse,
    FakeClock,
    FakeGitLab,
    FakeResponse,
    NullJsonResponse,
    make_commit,
    make_push_event,
)

from kuper import cli as kuper_cli
from kuper.gitlab_activity import (
    KuperAPIError,
    KuperOutput,
    KuperReportError,
    KuperService,
)
from kuper.gitlab_transport import GitLabTransport, GitLabTransportError


@pytest.mark.parametrize(
    ("name", "content", "category"),
    [
        ("missing", None, "Config file not found"),
        ("unreadable", CONFIG_UNREADABLE, "Could not read config file"),
        ("undecodable", b"token: \xff\xfe\x80dummy\n", "Could not decode config file"),
        (
            "malformed_quoted",
            f'token: "{CONFIG_DUMMY_TOKEN}-{CONFIG_SOURCE_SENTINEL}\n',
            "invalid YAML in config file",
        ),
        (
            "malformed_multiline",
            f"token: |\n  {CONFIG_DUMMY_TOKEN}\n  second line\n"
            f"{CONFIG_SOURCE_SENTINEL}: [unclosed\n",
            "invalid YAML in config file",
        ),
        ("empty", "", "must contain a YAML mapping"),
        ("non_mapping", f"- {CONFIG_SOURCE_SENTINEL}\n", "must contain a YAML mapping"),
        ("missing_token", "excludes: []\n", "'token' not found in config file"),
        ("blank_token", 'token: "   "\n', "non-empty string"),
        ("non_text_token", "token: 12345\n", "non-empty string"),
        (
            "excludes_not_list",
            f"token: {CONFIG_DUMMY_TOKEN}\nexcludes: repo-a\n",
            "list of strings",
        ),
        (
            "excludes_non_text_entry",
            f"token: {CONFIG_DUMMY_TOKEN}\nexcludes: [repo-a, 123]\n",
            "list of strings",
        ),
        (
            "excludes_null",
            f"token: {CONFIG_DUMMY_TOKEN}\nexcludes:\n",
            "list of strings",
        ),
    ],
)
def test_invalid_config_exits_safely_without_network_or_report(
    monkeypatch, tmp_path, capsys, name, content, category
):
    workdir = tmp_path / name
    workdir.mkdir()
    if content is CONFIG_UNREADABLE:
        (workdir / "config.yaml").mkdir()
    elif isinstance(content, bytes):
        (workdir / "config.yaml").write_bytes(content)
    elif content is not None:
        (workdir / "config.yaml").write_text(content, encoding="utf-8")
    gitlab, created = install_real_config_cli(monkeypatch, workdir)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    assert _cli_exit_status(exc) == 1
    assert category in combined
    assert "Traceback (most recent call last)" not in combined
    assert CONFIG_DUMMY_TOKEN not in combined
    assert "dummy-config-credential" not in combined
    assert "NONCREDENTIAL-SOURCE-SENTINEL" not in combined
    assert "Config file not found" in combined or name != "missing"
    assert created == []
    assert gitlab.calls == []
    assert html_reports(workdir) == []
    assert "Report generated:" not in combined
    assert "Fetching commits" not in combined
    assert "Report scope:" not in combined


def test_default_config_controls_authentication_and_alias_scope(
    monkeypatch, tmp_path, capsys
):
    clock = FakeClock()
    gitlab = _pipeline_fixture(clock, [(1, "team/repo", "dev@alias.example")])
    write_config_file(
        tmp_path / "config.yaml",
        "dummy-default-token-4401",
        excludes=["archive/old"],
        aliases=["dev@alias.example"],
    )
    monkeypatch.setattr(
        "builtins.input", lambda *args: pytest.fail("credential was prompted")
    )
    gitlab_fixture, created = install_real_config_cli(
        monkeypatch, tmp_path, clock, gitlab
    )

    invoke_config_cli(monkeypatch, "--report")

    captured = capsys.readouterr()
    assert created == ["dummy-default-token-4401"]
    assert all(
        call["headers"]["PRIVATE-TOKEN"] == "dummy-default-token-4401"
        for call in gitlab.calls
    )
    expected_scope = (
        "instance https://gitlab.example; account dev@example.com; "
        "authors dev@example.com, dev@alias.example; excludes archive/old; "
        "projects team/repo; branches team/repo@main"
    )
    assert _scope_line(captured.out) == f"Report scope: {expected_scope}"
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Scope:" not in html_report
    assert expected_scope not in html_report
    assert "excludes" not in html_report.lower()
    assert "dev@alias.example" not in html_report
    assert "<strong>Instance:</strong> https://gitlab.example" in html_report
    assert "<strong>Account:</strong> dev@example.com" in html_report
    assert "===> REPOSITORY: team/repo" in captured.out
    assert "Commit in team/repo" in html_report
    assert "Error" not in captured.err


def test_explicit_config_controls_authentication_and_exclusions_without_fallback(
    monkeypatch, tmp_path, capsys
):
    clock = FakeClock()
    gitlab = _pipeline_fixture(
        clock,
        [
            (1, "team/repo", "dev@example.com"),
            (2, "archive/old", "dev@example.com"),
        ],
    )
    write_config_file(
        tmp_path / "config.yaml",
        "dummy-default-token-4411",
        excludes=["archive/old"],
    )
    override = tmp_path / "custom" / "override.yaml"
    write_config_file(
        override,
        "dummy-override-token-4412",
        excludes=["team/repo"],
    )
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    invoke_config_cli(monkeypatch, "--config", str(override), "--report")

    captured = capsys.readouterr()
    assert gitlab.calls
    assert all(
        call["headers"]["PRIVATE-TOKEN"] == "dummy-override-token-4412"
        for call in gitlab.calls
    )
    assert "dummy-default-token-4411" not in captured.out + captured.err
    expected_scope = (
        "instance https://gitlab.example; account dev@example.com; "
        "authors dev@example.com; excludes team/repo; "
        "projects archive/old; branches archive/old@main"
    )
    assert _scope_line(captured.out) == f"Report scope: {expected_scope}"
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert "Scope:" not in html_report
    assert expected_scope not in html_report
    assert "excludes" not in html_report.lower()
    assert "team/repo@main" not in html_report
    assert "archive/old@main" not in html_report
    assert "<strong>Instance:</strong> https://gitlab.example" in html_report
    assert "<strong>Account:</strong> dev@example.com" in html_report
    assert "===> REPOSITORY: archive/old" in captured.out
    assert "Commit in archive/old" in html_report
    assert "===> REPOSITORY: team/repo" not in captured.out
    assert "Commit in team/repo" not in html_report
    paths = gitlab.paths()
    assert "/api/v4/projects/1" in paths
    assert not any(path.startswith("/api/v4/projects/1/") for path in paths)


def test_missing_override_does_not_fall_back_to_valid_default(
    monkeypatch, tmp_path, capsys
):
    clock = FakeClock()
    gitlab = _pipeline_fixture(clock, [(1, "team/repo", "dev@example.com")])
    write_config_file(
        tmp_path / "config.yaml", "dummy-default-token-4421", excludes=["team/repo"]
    )
    missing = tmp_path / "absent.yaml"
    gitlab_fixture, created = install_real_config_cli(
        monkeypatch, tmp_path, clock, gitlab
    )

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--config", str(missing), "--report")

    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    assert _cli_exit_status(exc) == 1
    assert f"Config file not found at '{missing}'" in combined
    assert "dummy-default-token-4421" not in combined
    assert created == []
    assert gitlab.calls == []
    assert html_reports(tmp_path) == []
    assert "Report generated:" not in combined


@pytest.mark.parametrize("include_excludes_key", [False, True])
def test_omitted_and_empty_excludes_preserve_scope_with_alias(
    monkeypatch, tmp_path, capsys, include_excludes_key
):
    workdir = tmp_path / ("empty" if include_excludes_key else "omitted")
    workdir.mkdir()
    clock = FakeClock()
    gitlab = _pipeline_fixture(clock, [(1, "team/repo", "dev@alias.example")])
    write_config_file(
        workdir / "config.yaml",
        "dummy-scope-token-4431",
        excludes=[],
        aliases=["dev@alias.example"],
        include_excludes_key=include_excludes_key,
    )
    install_real_config_cli(monkeypatch, workdir, clock, gitlab)

    invoke_config_cli(monkeypatch, "--report")

    captured = capsys.readouterr()
    scope = _scope_line(captured.out)
    assert scenario_scope(scope) == (
        "instance https://gitlab.example; account dev@example.com; "
        "authors dev@example.com, dev@alias.example; "
        "projects team/repo; branches team/repo@main"
    )
    html_report = html_reports(workdir)[0].read_text(encoding="utf-8")
    assert "Scope:" not in html_report
    assert scenario_scope(scope) not in html_report
    assert "dev@alias.example" not in html_report
    assert "team/repo@main" not in html_report
    assert "<strong>Instance:</strong> https://gitlab.example" in html_report
    assert "<strong>Account:</strong> dev@example.com" in html_report
    assert "===> REPOSITORY: team/repo" in captured.out
    assert "Commit in team/repo" in html_report


@pytest.mark.parametrize(
    "exclude_entries",
    [
        ["team/repo", "archive/old"],
        [
            " /team/repo/ ",
            "team/repo",
            "archive/old//",
            "  archive/old  ",
            "/",
            "   ",
            "",
        ],
    ],
)
def test_exclusions_hide_paths_and_descendants_in_both_outputs_without_gaps(
    monkeypatch, tmp_path, capsys, exclude_entries
):
    clock = FakeClock()
    gitlab, projects = _exclusion_fixture(clock)
    write_config_file(
        tmp_path / "config.yaml",
        "dummy-exclude-token-5501",
        excludes=exclude_entries,
    )
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    invoke_config_cli(monkeypatch, "--report")

    captured = capsys.readouterr()
    out = captured.out
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    expected_scope = (
        "instance https://gitlab.example; account dev@example.com; "
        "authors dev@example.com; excludes team/repo, archive/old; "
        "projects team/repo-tools; branches team/repo-tools@main"
    )
    assert _scope_line(out) == f"Report scope: {expected_scope}"
    assert "Scope:" not in html_report
    assert expected_scope not in html_report
    assert "excludes" not in html_report.lower()
    assert "archive/old" not in html_report
    assert "team/repo@" not in html_report
    assert "team/repo-tools@main" not in html_report
    assert "<strong>Instance:</strong> https://gitlab.example" in html_report
    assert "<strong>Account:</strong> dev@example.com" in html_report
    assert "Coverage status: complete" in out
    assert "Coverage status:</strong> complete" in html_report
    assert "GAP [" not in out
    assert "GAP [" not in html_report
    assert "Report incomplete" not in out
    assert "INCLUDED-SIBLING-COMMIT" in html_report
    assert "===> REPOSITORY: team/repo-tools" in out
    assert [
        line for line in out.splitlines() if line.startswith("===> REPOSITORY:")
    ] == ["===> REPOSITORY: team/repo-tools"]
    for _pid, path, message in projects[:3]:
        assert message not in out
        assert message not in html_report
        assert f"===> REPOSITORY: {path}" not in out.splitlines()

    paths = gitlab.paths()
    for pid in (1, 2, 3):
        assert f"/api/v4/projects/{pid}" in paths
        assert not any(path.startswith(f"/api/v4/projects/{pid}/") for path in paths)
    assert "/api/v4/projects/4/repository/commits" in paths
    assert not any("/repository/compare" in path for path in paths)


def test_valid_token_is_sent_only_in_auth_header_and_never_disclosed(
    monkeypatch, tmp_path, capsys
):
    token = "dummy-valid-token-7701"
    today = _today_text()
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    after = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, after, f"{today}T09:00:00Z", event_id=1)
    )
    commit = make_commit(
        after,
        message=f"Ship {token} change",
        web_url=(f"https://gitlab.example/team/{token}/-/commit/{after}?token={token}"),
    )
    gitlab.add_range(1, A, after, [commit])
    gitlab.diffs[("1", after)] = [
        {
            "old_path": "a.py",
            "new_path": "a.py",
            "diff": f"+secret {token} value",
            "new_file": False,
        }
    ]
    write_config_file(tmp_path / "config.yaml", token)
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    invoke_config_cli(monkeypatch, "--report")

    captured = capsys.readouterr()
    _assert_token_only_in_auth_header(gitlab, token)
    assert token not in captured.out + captured.err
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert token not in html_report
    assert "Ship *** change" in html_report
    assert "+secret *** value" in html_report
    assert "Report generated:" in captured.out


def test_token_not_disclosed_on_simulated_service_error(monkeypatch, tmp_path, capsys):
    token = "dummy-error-token-7702"
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.overrides["/api/v4/user"] = FakeResponse(
        {"message": f"denied for {token}"}, status_code=401
    )
    write_config_file(tmp_path / "config.yaml", token)
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    assert _cli_exit_status(exc) == 1
    _assert_token_only_in_auth_header(gitlab, token)
    assert token not in combined
    assert "Error fetching current user details" in combined
    assert html_reports(tmp_path) == []
    assert "Report generated:" not in combined


def test_token_not_disclosed_on_unexpected_service_exception(
    monkeypatch, tmp_path, capsys
):
    token = "dummy-exception-token-7703"
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.overrides["/api/v4/user"] = RuntimeError(f"upstream echoed {token}")
    write_config_file(tmp_path / "config.yaml", token)
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    assert exc.value.code == 1
    _assert_token_only_in_auth_header(gitlab, token)
    assert token not in combined
    assert "***" in captured.err
    assert html_reports(tmp_path) == []
    assert "Report generated:" not in combined


def test_cli_rejects_unrelated_same_origin_next_target_and_preserves_rows(
    monkeypatch, tmp_path, capsys
):
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    today = _today_text()
    token = "dummy-r6-token-5001"
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "archive/old")
    gitlab.add_project(3, "team/fail")
    surviving = make_commit(
        sha("1"),
        message="Verified surviving row",
        web_url="https://gitlab.example/team/repo/-/commit/" + sha("1"),
    )
    rejected = make_commit(
        sha("2"),
        message="Row from rejected continuation",
        web_url="https://gitlab.example/team/fail/-/commit/" + sha("2"),
    )
    failing_event = make_push_event(
        3, "main", A, sha("3"), f"{today}T09:20:00Z", event_id=3
    )
    gitlab.events.extend(
        [
            make_push_event(1, "main", A, sha("1"), f"{today}T09:00:00Z", event_id=1),
            make_push_event(2, "main", A, sha("2"), f"{today}T09:10:00Z", event_id=2),
            failing_event,
        ]
    )
    gitlab.add_range(1, A, sha("1"), [surviving])
    gitlab.ranges[("3", A, sha("3"))] = FakeResponse(
        [rejected],
        links={"next": {"url": "/api/v4/projects/3/merge_requests?page=2"}},
    )
    write_config_file(tmp_path / "config.yaml", token, excludes=["archive/old"])
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    assert exc.value.code == 1
    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    assert "Coverage status: incomplete" in combined
    assert "No qualifying commits found within the verified scope." not in combined
    assert sha("1")[:8] in combined
    assert rejected["message"] not in combined
    assert token not in combined
    assert (
        "GAP [push evidence] team/fail@main event 3: unverified push range" in combined
    )
    scope_line = _scope_line(captured.out)
    assert "projects team/fail, team/repo" in scope_line
    assert "projects archive/old" not in scope_line

    paths = gitlab.paths()
    assert "/api/v4/projects/3/merge_requests" not in paths
    assert not any(path.startswith("/api/v4/projects/2/repository") for path in paths)
    assert not any(
        path.startswith("/api/v4/projects/3/repository/compare") for path in paths
    )
    assert not any(path == "/api/v4/projects/1/merge_requests" for path in paths)
    assert "/api/v4/projects/2" in paths
    assert all(
        call["url"].startswith("https://gitlab.example/") for call in gitlab.calls
    )
    assert all(call["headers"] == {"PRIVATE-TOKEN": token} for call in gitlab.calls)
    for call in gitlab.calls:
        assert token not in call["url"]
        assert token not in str(call["params"])

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert surviving["message"] in html_report
    assert rejected["message"] not in html_report
    assert (
        "GAP [push evidence] team/fail@main event 3: unverified push range"
        in html_report
    )
    assert token not in html_report


@pytest.mark.parametrize("stage,payload_kind", E1_STAGES)
def test_cli_read_stage_decode_and_shape_failures_route_to_safe_matching_gaps(
    monkeypatch, tmp_path, capsys, stage, payload_kind
):
    token = "dummy-e1-token-6001"
    gitlab = _stage_setup(stage, payload_kind, token)
    expected = {
        "events_first": (
            "activity",
            "https://gitlab.example events",
            "push activity unavailable",
        ),
        "events_later": (
            "activity",
            "https://gitlab.example events",
            "push activity unavailable",
        ),
        "project_metadata": (
            "project metadata",
            "project 1",
            "metadata unavailable",
        ),
        "probe": (
            "push evidence",
            "push range capability",
            "push range API unavailable",
        ),
        "actual_range": (
            "push evidence",
            "team/repo@main event 1",
            "unverified push range",
        ),
        "classification": (
            "commit classification",
            "team/repo@main event 1",
            "commit classification unavailable",
        ),
    }[stage]
    expected_stage, expected_scope, expected_reason = expected
    if stage in {"probe", "actual_range", "classification"}:
        fragment = (
            "invalid JSON response"
            if payload_kind == "decode"
            else "expected a list response"
        )
    elif stage == "project_metadata":
        fragment = (
            "invalid JSON response"
            if payload_kind == "decode"
            else "expected an object response"
        )
    else:
        fragment = (
            "invalid JSON response"
            if payload_kind == "decode"
            else "expected a list response"
        )
    write_config_file(tmp_path / "config.yaml", token)
    install_real_config_cli(monkeypatch, tmp_path, gitlab.clock, gitlab)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    assert _cli_exit_status(exc) == 1
    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    gap_line = f"GAP [{expected_stage}] {expected_scope}: {expected_reason}"
    assert "Coverage status: incomplete" in combined
    assert gap_line in combined
    assert "No qualifying commits found within the verified scope." not in combined
    assert "Report generated:" in combined
    assert fragment in combined
    assert token not in combined
    assert "parser excerpt" not in combined
    assert "<script>alert(1)</script>" not in combined
    assert "alert(1)" not in combined
    if payload_kind == "null":
        assert "invalid JSON response" not in combined

    paths = gitlab.paths()
    assert paths[0] == "/api/v4/user"
    assert all(
        call["url"].startswith("https://gitlab.example/") for call in gitlab.calls
    )
    assert all(call["headers"] == {"PRIVATE-TOKEN": token} for call in gitlab.calls)
    assert all(call["allow_redirects"] is False for call in gitlab.calls)
    assert not any("/repository/compare" in path for path in paths)
    assert not any(path.endswith("/diff") for path in paths)
    if stage in {"events_first", "events_later"}:
        assert not any(path.startswith("/api/v4/projects") for path in paths)
        if stage == "events_later":
            assert len([path for path in paths if path == "/api/v4/events"]) == 2
    elif stage == "project_metadata":
        assert not any(
            path.startswith("/api/v4/projects/1/repository") for path in paths
        )
    elif stage in {"probe", "actual_range"}:
        assert not any("/repository/commits/" in path for path in paths)
        assert not any("/merge_requests" in path for path in paths)
    else:
        assert "/api/v4/projects/1/merge_requests" not in paths

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert gap_line in html_report
    assert fragment in html_report
    assert "No qualifying commits found within the verified scope." not in html_report
    assert token not in html_report
    assert "parser excerpt" not in html_report
    assert "<script>alert(1)</script>" not in html_report


@pytest.mark.parametrize("payload_kind", ["decode", "null"])
def test_cli_profile_decode_or_shape_failure_is_fatal_without_artifact(
    monkeypatch, tmp_path, capsys, payload_kind
):
    token = "dummy-profile-token-6002"
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    detail = f"decoder {token} parser excerpt <script>alert(1)</script>"
    gitlab.sequences["/api/v4/user"] = [
        DecodeErrorResponse(detail) if payload_kind == "decode" else NullJsonResponse()
    ]
    write_config_file(tmp_path / "config.yaml", token)
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    assert _cli_exit_status(exc) == 1
    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    assert "Could not fetch user profile" in combined
    assert "Fetching commits" not in combined
    assert "Report generated:" not in combined
    assert "Coverage status:" not in combined
    assert html_reports(tmp_path) == []
    assert token not in combined
    assert "parser excerpt" not in combined
    assert "<script>alert(1)</script>" not in combined
    assert gitlab.paths() == ["/api/v4/user"]
    assert all(call["headers"] == {"PRIVATE-TOKEN": token} for call in gitlab.calls)
    if payload_kind == "decode":
        assert "invalid JSON response" in combined
    else:
        assert "expected an object response" in combined
        assert "invalid JSON response" not in combined


def test_multi_commit_dedup_decode_failure_omits_commit_and_keeps_verified_detail(
    monkeypatch, tmp_path, capsys
):
    token = "dummy-optional-token-6003"
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    today = _today_text()
    first_sha = sha("1")
    second_sha = sha("2")
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, sha("3"), f"{today}T09:00:00Z", event_id=1)
    )
    gitlab.add_range(
        1,
        A,
        sha("3"),
        [
            make_commit(first_sha, message="Dedup failure commit"),
            make_commit(second_sha, message="Dedup success commit"),
        ],
    )
    detail = f"decoder {token} parser excerpt <script>alert(1)</script>"
    gitlab.diffs[("1", first_sha)] = DecodeErrorResponse(detail)
    gitlab.diffs[("1", second_sha)] = [
        {
            "old_path": "b.py",
            "new_path": "b.py",
            "diff": "+second-detail",
            "new_file": False,
        }
    ]
    write_config_file(tmp_path / "config.yaml", token)
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")
    assert exc.value.code == 1

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "Coverage status: incomplete" in combined
    assert (
        f"GAP [content deduplication] team/repo@main commit {first_sha[:8]}: "
        "unverified commit diff"
    ) in combined
    assert "WARNING: Optional diff unavailable" not in captured.err
    assert token not in combined
    assert "parser excerpt" not in combined
    assert "<script>alert(1)</script>" not in combined
    diff_paths = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_paths == [
        "/api/v4/projects/1/repository/commits/" + first_sha + "/diff",
        "/api/v4/projects/1/repository/commits/" + second_sha + "/diff",
    ]
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert (
        "GAP [content deduplication] team/repo@main commit " + first_sha[:8]
        in html_report
    )
    assert "Dedup failure commit" not in html_report
    assert "Dedup success commit" in html_report
    assert "+second-detail" in html_report
    assert "Optional diff unavailable for this commit." not in html_report
    assert token not in html_report
    assert "parser excerpt" not in html_report
    assert "<script>alert(1)</script>" not in html_report


@pytest.mark.parametrize("with_sibling", [False, True])
def test_e6_malformed_required_read_agrees_in_terminal_and_html_safely(
    monkeypatch, tmp_path, capsys, with_sibling
):
    token = "dummy-e6-token-6004"
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    today = _today_text()
    detail = f"decoder {token} parser excerpt <script>alert(1)</script>"
    gitlab.add_project(1, "team/markup<b>repo</b>")
    gitlab.events.append(
        make_push_event(1, "main", A, sha("3"), f"{today}T09:00:00Z", event_id=1)
    )
    gitlab.range_sequences[("1", A, sha("3"))] = [DecodeErrorResponse(detail)]
    if with_sibling:
        surviving = make_commit(
            sha("1"),
            message="Verified E6 row",
            web_url="https://gitlab.example/team/good/-/commit/" + sha("1"),
        )
        gitlab.add_project(2, "team/good")
        gitlab.events.append(
            make_push_event(2, "main", A, sha("1"), f"{today}T10:00:00Z", event_id=2)
        )
        gitlab.add_range(2, A, sha("1"), [surviving])
    write_config_file(tmp_path / "config.yaml", token)
    install_real_config_cli(monkeypatch, tmp_path, clock, gitlab)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    assert _cli_exit_status(exc) == 1
    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    raw_scope = "GAP [push evidence] team/markup<b>repo</b>@main event 1"
    assert "Coverage status: incomplete" in combined
    assert raw_scope + ": unverified push range" in combined
    assert token not in combined
    assert "parser excerpt" not in combined
    assert "<script>alert(1)</script>" not in combined
    assert "alert(1)" not in combined
    assert "No qualifying commits found within the verified scope." not in combined
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert (
        "GAP [push evidence] team/markup&lt;b&gt;repo&lt;/b&gt;@main event 1: "
        "unverified push range" in html_report
    )
    assert raw_scope not in html_report
    assert token not in html_report
    assert "parser excerpt" not in html_report
    assert "<script>alert(1)</script>" not in html_report
    assert "alert(1)" not in html_report
    assert "No qualifying commits found within the verified scope." not in html_report
    if with_sibling:
        assert sha("1")[:8] in combined
        assert "Verified E6 row" in html_report
    else:
        assert "Verified E6 row" not in combined
        assert "Verified E6 row" not in html_report


@pytest.mark.parametrize(
    "stage",
    [
        "profile",
        "events_continuation",
        "project_lookup",
        "probe",
        "range",
        "classification",
    ],
)
def test_cli_terminal_throttle_at_required_stage_stops_reads_and_waits(
    monkeypatch, tmp_path, capsys, stage
):
    from kuper.gitlab_transport import GitLabTransportError

    token = "dummy-terminal-token-6101"
    gitlab = _terminal_stage_setup(stage)
    transports = _install_capturing_cli(
        monkeypatch, tmp_path, gitlab.clock, gitlab, token
    )

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    assert _cli_exit_status(exc) == 1
    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    transport = transports[0]
    assert transport.terminal_error is not None
    assert "unusable retry delay" in transport.terminal_error
    assert token not in combined
    assert all(call["headers"] == {"PRIVATE-TOKEN": token} for call in gitlab.calls)
    assert all(
        call["url"].startswith("https://gitlab.example/") for call in gitlab.calls
    )
    assert not any(path.endswith("/diff") for path in gitlab.paths())
    assert not any("/repository/compare" in path for path in gitlab.paths())

    calls_at_terminal = len(gitlab.calls)
    sleeps_at_terminal = list(gitlab.clock.sleeps)
    with pytest.raises(GitLabTransportError):
        transport.get_json("/api/v4/user")
    assert len(gitlab.calls) == calls_at_terminal
    assert gitlab.clock.sleeps == sleeps_at_terminal

    if stage == "profile":
        assert "Could not fetch user profile" in combined
        assert "Fetching commits" not in combined
        assert "Coverage status:" not in combined
        assert "GAP [" not in combined
        assert "Report generated:" not in combined
        assert html_reports(tmp_path) == []
        assert gitlab.paths() == ["/api/v4/user"]
        return

    assert "Coverage status: incomplete" in combined
    assert "Report generated:" in combined
    assert "No qualifying commits found within the verified scope." not in combined
    trigger_line = {
        "events_continuation": (
            "GAP [activity] https://gitlab.example events: " "push activity unavailable"
        ),
        "project_lookup": ("GAP [project metadata] project 2: metadata unavailable"),
        "probe": (
            "GAP [push evidence] push range capability: " "push range API unavailable"
        ),
        "range": (
            "GAP [push evidence] team/repo@main event 2: " "unverified push range"
        ),
        "classification": (
            "GAP [commit classification] team/repo@main event 1: "
            "commit classification unavailable"
        ),
    }[stage]
    terminal_line = (
        "GAP [request limit] https://gitlab.example: terminal throttling stop"
    )
    assert trigger_line in combined
    assert terminal_line in combined
    assert "unusable retry delay" in combined

    paths = gitlab.paths()
    if stage == "events_continuation":
        assert len([path for path in paths if path == "/api/v4/events"]) == 2
        assert not any(path.startswith("/api/v4/projects") for path in paths)
    elif stage == "project_lookup":
        assert not any(
            path.startswith("/api/v4/projects/1/repository") for path in paths
        )
        assert not any(
            path.startswith("/api/v4/projects/2/repository") for path in paths
        )
    elif stage == "probe":
        assert not any("/repository/commits/" in path for path in paths)
        assert not any("/merge_requests" in path for path in paths)
    elif stage == "range":
        assert not any(path.endswith("/diff") for path in paths)
        assert "/api/v4/projects/1/merge_requests" not in paths
        assert sha("1")[:8] in combined
        assert (
            "GAP [push evidence] team/repo@main event 1: push range unverifiable"
            not in combined
        )
    else:
        assert sha("1")[:8] in combined
        assert "Verified before terminal classification" not in combined
        assert "Rejected at terminal classification" not in combined

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert trigger_line in html_report
    assert terminal_line in html_report
    assert "No qualifying commits found within the verified scope." not in html_report
    assert token not in html_report
    if stage == "range":
        assert "Verified before terminal range" in html_report
        assert "Optional diff unavailable for this commit." in html_report
    elif stage == "classification":
        assert "Verified before terminal classification" in html_report
        assert "Rejected at terminal classification" not in html_report
        assert "Optional diff unavailable for this commit." in html_report
        assert sha("2")[:8] in combined
        assert sha("2")[:8] in html_report


def test_cli_new_run_resets_terminal_throttle_latch(monkeypatch, tmp_path, capsys):
    token = "dummy-reset-token-6102"
    first_clock = FakeClock()
    first_gitlab = FakeGitLab(first_clock)
    today = _today_text()
    first_gitlab.add_project(1, "team/repo")
    first_gitlab.events.append(
        make_push_event(1, "main", A, B, f"{today}T09:00:00Z", event_id=1)
    )
    first_gitlab.range_sequences[("1", A, B)] = [_terminal_throttle()]
    _install_capturing_cli(monkeypatch, tmp_path, first_clock, first_gitlab, token)
    with pytest.raises(SystemExit) as first_exc:
        invoke_config_cli(monkeypatch, "--report")
    assert _cli_exit_status(first_exc) == 1
    first_captured = capsys.readouterr()
    first_combined = _cli_output(first_captured, first_exc)
    assert "Coverage status: incomplete" in first_combined
    assert "terminal throttling stop" in first_combined
    for report in html_reports(tmp_path):
        report.unlink()

    second_clock = FakeClock()
    second_gitlab = FakeGitLab(second_clock)
    second_gitlab.add_project(1, "team/repo")
    second_gitlab.events.append(
        make_push_event(1, "main", A, B, f"{today}T09:00:00Z", event_id=1)
    )
    second_gitlab.add_range(
        1,
        A,
        B,
        [
            make_commit(
                sha("1"),
                message="Fresh run after terminal stop",
                web_url="https://gitlab.example/team/repo/-/commit/" + sha("1"),
            )
        ],
    )
    second_transports = _install_capturing_cli(
        monkeypatch, tmp_path, second_clock, second_gitlab, token
    )
    invoke_config_cli(monkeypatch, "--report")
    second_captured = capsys.readouterr()
    second_combined = second_captured.out + second_captured.err
    assert "Coverage status: complete" in second_combined
    assert "GAP [" not in second_combined
    assert "Report generated:" in second_combined
    assert second_transports[0].terminal_error is None
    assert any(
        path == "/api/v4/projects/1/repository/commits"
        for path in second_gitlab.paths()
    )
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Fresh run after terminal stop" in html_report
    assert token not in second_combined
    assert token not in html_report
    assert all(sleep > 0 for sleep in second_clock.sleeps)


def test_malformed_mr_field_cli_output_omits_untrusted_iid(
    monkeypatch, tmp_path, capsys
):
    token = "dummy-t030-token-6201"
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    today = _today_text()
    untrusted_iid = f"iid-{token} <script>alert(1)</script>"
    commit_sha = sha("1")
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, commit_sha, f"{today}T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, commit_sha, [make_commit(commit_sha)])
    gitlab.commit_mrs[("1", commit_sha)] = [
        {
            "iid": untrusted_iid,
            "source_branch": "feature/x",
            "target_branch": "main",
            "merge_commit_sha": "not-a-sha",
            "squash_commit_sha": None,
        }
    ]
    _install_capturing_cli(monkeypatch, tmp_path, clock, gitlab, token)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    assert _cli_exit_status(exc) == 1
    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    assert "Coverage status: incomplete" in combined
    assert (
        "GAP [commit classification] team/repo@main event 1: "
        "malformed classification response" in combined
    )
    assert "merge_commit_sha" in combined
    assert untrusted_iid not in combined
    assert "iid-" not in combined
    assert token not in combined
    assert "alert(1)" not in combined
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert "malformed classification response" in html_report
    assert "merge_commit_sha" in html_report
    assert untrusted_iid not in html_report
    assert "iid-" not in html_report
    assert token not in html_report
    assert "alert(1)" not in html_report
    assert "No qualifying commits found within the verified scope." not in html_report


def test_overflowing_activity_timestamp_cli_reports_incomplete_without_traceback(
    monkeypatch, tmp_path, capsys
):
    token = "dummy-t034-token-7301"
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    today = _today_text()
    commit_sha = sha("1")
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "main",
            A,
            commit_sha,
            "0001-01-01T00:00:00+14:00",
            event_id=6,
        )
    )
    gitlab.events.append(
        make_push_event(
            1,
            "main",
            A,
            commit_sha,
            f"{today}T09:00:00Z",
            event_id=7,
        )
    )
    gitlab.add_range(1, A, commit_sha, [make_commit(commit_sha)])
    _install_capturing_cli(monkeypatch, tmp_path, clock, gitlab, token)

    with pytest.raises(SystemExit) as exc:
        invoke_config_cli(monkeypatch, "--report")

    assert _cli_exit_status(exc) == 1
    captured = capsys.readouterr()
    combined = _cli_output(captured, exc)
    assert "Coverage status: incomplete" in combined
    assert "GAP [discovery] project 1 event 6: missing event timestamp" in combined
    assert "Traceback" not in combined
    assert "OverflowError" not in combined
    assert commit_sha[:8] in combined
    assert token not in combined
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert "missing event timestamp" in html_report
    assert "Traceback" not in html_report
    assert "OverflowError" not in html_report
    assert commit_sha[:8] in html_report
    assert token not in html_report
    assert "No qualifying commits found within the verified scope." not in html_report
