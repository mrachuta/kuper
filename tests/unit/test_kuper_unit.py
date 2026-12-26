import datetime

import pytest
import requests
from support import FakeClock, FakeResponse, RecordingClient, install_cli_service

from kuper import cli as kuper_cli
from kuper import gitlab_activity as kuper


def test_get_current_user_returns_json_through_governed_transport(capsys):
    clock = FakeClock()
    client = RecordingClient(
        lambda url, params, calls: FakeResponse(
            {"email": "dev@example.com", "username": "devuser"}
        ),
        clock,
    )
    service = kuper.KuperService(
        http_client=client, clock=clock.monotonic, sleeper=clock.sleep
    )

    user = service.get_current_user("https://gitlab.example", "token-1")

    assert user == {"email": "dev@example.com", "username": "devuser"}
    call = client.calls[0]
    assert call["url"] == "https://gitlab.example/api/v4/user"
    assert call["headers"] == {"PRIVATE-TOKEN": "token-1"}
    assert call["timeout"] == 10
    assert call["allow_redirects"] is False
    assert "token-1" not in capsys.readouterr().out


def test_get_current_user_returns_none_on_request_error(capsys):
    clock = FakeClock()

    def handler(url, params, calls):
        raise requests.exceptions.Timeout("request timed out")

    client = RecordingClient(handler, clock)
    service = kuper.KuperService(
        http_client=client, clock=clock.monotonic, sleeper=clock.sleep
    )

    user = service.get_current_user("https://gitlab.example", "token-1")

    captured = capsys.readouterr()
    assert user is None
    assert "Error fetching current user details" in captured.out
    assert "token-1" not in captured.out + captured.err


def test_get_current_user_returns_none_when_server_rejects_request(capsys):
    clock = FakeClock()
    client = RecordingClient(
        lambda url, params, calls: FakeResponse({"message": "denied"}, status_code=401),
        clock,
    )
    service = kuper.KuperService(
        http_client=client, clock=clock.monotonic, sleeper=clock.sleep
    )

    user = service.get_current_user("https://gitlab.example", "token-1")

    captured = capsys.readouterr()
    assert user is None
    assert "Error fetching current user details" in captured.out
    assert "HTTP 401" in captured.out


def _result(commits=None, status="complete", gaps=None, detail="not_requested"):
    return {
        "status": status,
        "commits": commits or [],
        "gaps": gaps or [],
        "detail": detail,
        "period": {
            "start": "2026-12-22",
            "end": "2026-12-22",
            "start_at": "2026-12-22T00:00:00+00:00",
            "end_at": "2026-12-23T00:00:00+00:00",
            "cutoff": "2026-12-23T00:00:00+00:00",
        },
        "scope": {
            "instance": "https://gitlab.com",
            "account": "dev@example.com",
            "aliases": [],
            "excludes": [],
            "projects": ["team/repo"],
            "pairs": ["team/repo@main"],
        },
    }


def _row(start="2026-12-22", url="https://example/commit/1"):
    return {
        "sha": "a" * 40,
        "repo_name": "team/repo",
        "date": f"{start} 10:00",
        "branch": "main",
        "short_sha": "abc12345",
        "url": url,
        "message": "msg",
        "diff": "",
        "detail": "not_requested",
    }


def test_main_accepts_start_date_exactly_32_calendar_days_ago(monkeypatch, capsys):
    boundary_date = (datetime.date.today() - datetime.timedelta(days=32)).isoformat()
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", boundary_date],
    )
    install_cli_service(monkeypatch, _result([]))

    kuper_cli.main()

    out = capsys.readouterr().out
    assert "Coverage status: complete" in out
    assert "No qualifying commits found within the verified scope." in out


def test_main_prints_when_no_commits(monkeypatch, capsys):
    start_date = datetime.datetime.now().strftime("%Y-%m-%d")
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", start_date],
    )
    install_cli_service(monkeypatch, _result([]))

    kuper_cli.main()

    out = capsys.readouterr().out
    assert "Fetching commits for dev@example.com from" in out
    assert "No qualifying commits found within the verified scope." in out
    assert "No new commits found." not in out


def test_main_exits_cleanly_when_commit_collection_fails(monkeypatch):
    start_date = datetime.datetime.now().strftime("%Y-%m-%d")
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", start_date],
    )
    install_cli_service(monkeypatch, _result([]))

    def fail_collection(self, *args, **kwargs):
        raise kuper.KuperAPIError("Could not fetch GitLab events: network issue")

    monkeypatch.setattr(kuper_cli.KuperService, "get_gitlab_commits", fail_collection)

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert str(exc.value) == "Error: Could not fetch GitLab events: network issue"


def test_main_exits_when_user_profile_is_unavailable(monkeypatch):
    start_date = datetime.datetime.now().strftime("%Y-%m-%d")
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", start_date],
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_config",
        lambda self, path=None: {"token": "t1", "excludes": []},
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "create_transport",
        lambda self, instance, token: object(),
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_current_user",
        lambda self, instance, token, transport=None: None,
    )

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert str(exc.value) == "Error: Could not fetch user profile"


@pytest.mark.parametrize(
    "user",
    [
        {"username": "devuser"},
        {"email": "dev@example.com"},
        {"email": "", "username": "devuser"},
    ],
)
def test_main_exits_when_user_profile_lacks_required_fields(monkeypatch, user):
    start_date = datetime.datetime.now().strftime("%Y-%m-%d")
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", start_date],
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_config",
        lambda self, path=None: {"token": "t1", "excludes": []},
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "create_transport",
        lambda self, instance, token: object(),
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_current_user",
        lambda self, instance, token, transport=None: user,
    )

    with pytest.raises(SystemExit, match="missing a valid email and username"):
        kuper_cli.main()


def _fix_report_clock(monkeypatch, moment):
    original = kuper_cli.build_report_period

    def fixed_period(start_value, end_value=None, now=None):
        return original(start_value, end_value, now=moment)

    monkeypatch.setattr(kuper_cli, "build_report_period", fixed_period)


def test_main_report_flow_passes_status_and_rows_to_report_generation(
    monkeypatch, tmp_path, capsys
):
    start_date = "2026-12-22"
    _fix_report_clock(
        monkeypatch,
        datetime.datetime(2026, 12, 22, 12, 0, tzinfo=datetime.timezone.utc),
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper.py",
            "--instance",
            "https://gitlab.com",
            "--start-date",
            start_date,
            "--report",
        ],
    )
    install_cli_service(monkeypatch, _result([_row(start=start_date)]))
    monkeypatch.setattr(
        kuper_cli,
        "utc_generation_timestamp",
        lambda now=None: "2026-12-22 12:34 UTC",
    )

    called = {"print_console_output": False, "report": None}

    def fake_print_console_output(self, commits, fetch_diffs=False):
        called["print_console_output"] = True
        assert fetch_diffs is True
        assert len(commits) == 1

    def fake_generate_report(
        self, commits, report_title, output_filename, report_meta=None, secret=None
    ):
        called["report"] = (commits, report_title, output_filename, report_meta)

    monkeypatch.setattr(
        kuper_cli.KuperOutput, "print_console_output", fake_print_console_output
    )
    monkeypatch.setattr(kuper_cli.KuperOutput, "generate_report", fake_generate_report)

    kuper_cli.main()

    assert called["print_console_output"] is True
    assert called["report"] is not None
    commits, report_title, output_filename, report_meta = called["report"]
    assert len(commits) == 1
    assert "Commit Report for dev@example.com" in report_title
    assert f"Period: {start_date} to {start_date}" in report_title
    assert output_filename.startswith("commit_report_devuser_")
    assert output_filename.endswith(".html")
    assert report_meta["report_status"] == "complete"
    assert report_meta["report_period"] == "2026-12-22 – 2026-12-22"
    assert report_meta["report_generated"] == "2026-12-22 12:34 UTC"
    assert report_meta["report_account"] == "dev@example.com"
    assert report_meta["report_period_exact"] == (
        "2026-12-22 00:00:00 – 2026-12-23 00:00:00 UTC"
    )
    assert report_meta["report_instance"] == "https://gitlab.com"
    assert "report_scope" not in report_meta
    assert "Report generated:" in capsys.readouterr().out


def test_report_metadata_carries_footer_fields_and_omits_scope(
    monkeypatch, tmp_path, capsys
):
    _fix_report_clock(
        monkeypatch,
        datetime.datetime(2026, 12, 22, 12, 0, tzinfo=datetime.timezone.utc),
    )
    monkeypatch.setattr(
        kuper_cli,
        "utc_generation_timestamp",
        lambda now=None: "2026-12-22 12:34 UTC",
    )
    monkeypatch.chdir(tmp_path)
    result = _result([_row()])
    result["scope"].update(
        {
            "excludes": ["archive/old"],
            "aliases": ["alias@work.example"],
            "authors": ["dev@example.com", "alias@work.example"],
            "pairs": ["team/repo@main"],
            "projects": ["team/repo"],
        }
    )
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper.py",
            "--instance",
            "https://gitlab.com",
            "--start-date",
            "2026-12-22",
            "--end-date",
            "2026-12-22",
            "--report",
        ],
    )
    install_cli_service(monkeypatch, result, token="meta-token-2901")
    captured = {}

    def fake_generate_report(
        self, commits, report_title, output_filename, report_meta=None, secret=None
    ):
        captured["meta"] = report_meta
        captured["title"] = report_title
        return tmp_path / output_filename

    monkeypatch.setattr(kuper_cli.KuperOutput, "generate_report", fake_generate_report)

    kuper_cli.main()

    meta = captured["meta"]
    assert "report_scope" not in meta
    assert meta["report_period"] == "2026-12-22 – 2026-12-22"
    assert meta["report_period_exact"] == (
        "2026-12-22 00:00:00 – 2026-12-23 00:00:00 UTC"
    )
    assert meta["report_instance"] == "https://gitlab.com"
    assert meta["report_account"] == "dev@example.com"
    assert meta["report_detail"] == "optional diffs not requested"
    assert meta["report_generated"] == "2026-12-22 12:34 UTC"
    assert "report_gaps" in meta
    assert "cut-off" not in captured["title"].lower()
    assert "cutoff" not in captured["title"].lower()


def test_main_passes_period_end_date_to_service_and_report_title(monkeypatch, tmp_path):
    start_date = "2026-12-22"
    end_date = "2026-12-22"
    _fix_report_clock(
        monkeypatch,
        datetime.datetime(2026, 12, 22, 12, 0, tzinfo=datetime.timezone.utc),
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper.py",
            "--instance",
            "https://gitlab.com",
            "--start-date",
            start_date,
            "--end-date",
            end_date,
            "--report",
        ],
    )
    captured = {}

    def collect(self, *args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return _result([_row(start=start_date)])

    install_cli_service(monkeypatch, _result([]), collector=collect)
    report_title = {}

    monkeypatch.setattr(
        kuper_cli.KuperOutput, "print_console_output", lambda self, *args: None
    )
    monkeypatch.setattr(
        kuper_cli.KuperOutput,
        "generate_report",
        lambda self, commits, title, filename, report_meta=None, secret=None: report_title.setdefault(
            "title", title
        ),
    )

    kuper_cli.main()

    assert captured["kwargs"]["end_date"] == datetime.date.fromisoformat(end_date)
    assert f"Period: {start_date} to {end_date}" in report_title["title"]


def test_main_uses_empty_excludes_when_missing_in_config(monkeypatch, capsys):
    start_date = datetime.datetime.now().strftime("%Y-%m-%d")
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", start_date],
    )

    monkeypatch.setattr(
        kuper_cli.KuperService, "get_config", lambda self, path=None: {"token": "t1"}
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
    captured = {"excludes": None}

    def fake_collect(
        self, instance_url, token, start, email, excludes, fetch, **kwargs
    ):
        captured["excludes"] = excludes
        return _result([])

    monkeypatch.setattr(kuper_cli.KuperService, "get_gitlab_commits", fake_collect)

    kuper_cli.main()

    assert captured["excludes"] == []


def test_normalize_excludes_trims_dedupes_and_discards_empty_entries():
    assert kuper.normalize_excludes(
        [
            "  team/repo/  ",
            "/team/repo",
            "team/repo",
            "archive/old//",
            "   ",
            "/",
            "//",
            "",
            7,
        ]
    ) == ["team/repo", "archive/old"]


def test_exclusion_paths_match_exact_and_descendant_cases_only():
    prefixes = kuper.normalize_excludes(["team/repo", "archive/old"])

    assert kuper.is_excluded_path("team/repo", prefixes) is True
    assert kuper.is_excluded_path("team/repo/sub/dir", prefixes) is True
    assert kuper.is_excluded_path("archive/old/child", prefixes) is True
    assert kuper.is_excluded_path("team/repo-tools", prefixes) is False
    assert kuper.is_excluded_path("team/repository", prefixes) is False
    assert kuper.is_excluded_path("team/REPO", prefixes) is False
    assert kuper.is_excluded_path("TEAM/repo/sub", prefixes) is False
    assert kuper.is_excluded_path("archive/old2/child", prefixes) is False
    assert kuper.is_excluded_path("archive", prefixes) is False


def test_slash_only_and_blank_excludes_absent_from_effective_scope():
    from support import FakeGitLab, run_collect

    assert kuper.normalize_excludes(["/", "//", "   ", "", " / "]) == []
    result = run_collect(FakeGitLab(), excludes=["/", "//", "   ", "team/repo/"])
    assert result["scope"]["excludes"] == ["team/repo"]


def _advisory_result(advisories, commits=None, status="complete"):
    result = _result(commits, status=status)
    result["advisories"] = advisories
    return result


def test_cli_renders_non_fatal_advisory_section_and_metadata(
    monkeypatch, tmp_path, capsys
):
    start_date = "2026-12-22"
    _fix_report_clock(
        monkeypatch,
        datetime.datetime(2026, 12, 22, 12, 0, tzinfo=datetime.timezone.utc),
    )
    monkeypatch.chdir(tmp_path)
    advisories = [
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/zeta",
            "branch": "main",
            "occurrence_count": 3,
        },
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/alpha",
            "branch": "main",
            "occurrence_count": 2,
        },
    ]
    result = _advisory_result(advisories, commits=[_row(start=start_date)])
    captured = {}

    def fake_generate_report(
        self, commits, report_title, output_filename, report_meta=None, secret=None
    ):
        captured["meta"] = report_meta
        return tmp_path / output_filename

    monkeypatch.setattr(kuper_cli.KuperOutput, "generate_report", fake_generate_report)
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper.py",
            "--instance",
            "https://gitlab.com",
            "--start-date",
            start_date,
            "--report",
        ],
    )
    install_cli_service(monkeypatch, result)
    monkeypatch.setattr(
        kuper_cli, "utc_generation_timestamp", lambda now=None: "2026-12-22 12:34 UTC"
    )

    kuper_cli.main()

    out = capsys.readouterr().out
    assert "Coverage status: complete" in out
    assert "Advisories:" in out
    lines = out.splitlines()
    first = next(
        line for line in lines if line.strip().startswith("ADVISORY [history_rewrite]")
    )
    second = next(
        line
        for line in lines
        if line.strip().startswith("ADVISORY [rewritten_third_party_commits]")
    )
    assert "ADVISORY [history_rewrite] team/alpha @ main: 2" in first
    assert "ADVISORY [rewritten_third_party_commits] team/zeta @ main: 3" in second
    assert lines.index("Advisories:") < lines.index(first)
    assert lines.index(first) < lines.index(second)
    assert captured["meta"]["report_advisory_lines"] == (
        "ADVISORY [history_rewrite] team/alpha @ main: 2\n"
        "ADVISORY [rewritten_third_party_commits] team/zeta @ main: 3"
    )
    assert "report_advisories" not in captured["meta"]


def test_cli_omits_advisory_section_and_keeps_verified_zero_wording(
    monkeypatch, tmp_path, capsys
):
    start_date = "2026-12-22"
    _fix_report_clock(
        monkeypatch,
        datetime.datetime(2026, 12, 22, 12, 0, tzinfo=datetime.timezone.utc),
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper.py",
            "--instance",
            "https://gitlab.com",
            "--start-date",
            start_date,
        ],
    )
    install_cli_service(monkeypatch, _advisory_result([]))

    kuper_cli.main()

    out = capsys.readouterr().out
    assert "Advisories:" not in out
    assert "No qualifying commits found within the verified scope." in out

    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper.py",
            "--instance",
            "https://gitlab.com",
            "--start-date",
            start_date,
        ],
    )
    with_adv = _advisory_result(
        [
            {
                "advisory_type": "history_rewrite",
                "path_with_namespace": "team/repo",
                "branch": "main",
                "occurrence_count": 1,
            }
        ]
    )
    install_cli_service(monkeypatch, with_adv)

    kuper_cli.main()

    output = capsys.readouterr().out
    assert "Coverage status: complete" in output
    assert "Advisories:" in output
    assert "ADVISORY [history_rewrite] team/repo @ main: 1" in output
    assert "No qualifying commits found within the verified scope." in output


def test_cli_renders_new_dedup_advisory_types_in_deterministic_order(
    monkeypatch, capsys, tmp_path
):
    advisories = [
        {
            "advisory_type": "non_comparable_diff",
            "path_with_namespace": "team/zeta",
            "branch": "main",
            "occurrence_count": 4,
        },
        {
            "advisory_type": "duplicate_content_merged",
            "path_with_namespace": "team/alpha",
            "branch": "main",
            "occurrence_count": 2,
        },
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/alpha",
            "branch": "main",
            "occurrence_count": 1,
        },
        {
            "advisory_type": "duplicate_content_merged",
            "path_with_namespace": "team/alpha",
            "branch": "feature",
            "occurrence_count": 3,
        },
    ]
    start_date = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    token = "new-advisory-token-1111"
    result = _advisory_result(advisories, commits=[_row(start=start_date)])
    install_cli_service(
        monkeypatch,
        result,
        token=token,
        config={"token": token, "excludes": [], "author_emails": []},
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper",
            "--instance",
            "https://gitlab.example",
            "--start-date",
            start_date,
            "--end-date",
            start_date,
        ],
    )
    kuper_cli.main()
    out = capsys.readouterr().out
    lines = [
        "ADVISORY [duplicate_content_merged] team/alpha @ feature: 3",
        "ADVISORY [duplicate_content_merged] team/alpha @ main: 2",
        "ADVISORY [history_rewrite] team/alpha @ main: 1",
        "ADVISORY [non_comparable_diff] team/zeta @ main: 4",
    ]
    assert "Coverage status: complete" in out
    assert "Advisories:" in out
    positions = [out.index(line) for line in lines]
    assert positions == sorted(positions)
    assert token not in out


def test_cli_verified_zero_preserves_wording_with_new_advisory_type(
    monkeypatch, capsys, tmp_path
):
    start_date = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    advisories = [
        {
            "advisory_type": "duplicate_content_merged",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]
    install_cli_service(monkeypatch, _advisory_result(advisories, commits=[]))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        [
            "kuper",
            "--instance",
            "https://gitlab.example",
            "--start-date",
            start_date,
            "--end-date",
            start_date,
        ],
    )
    kuper_cli.main()
    out = capsys.readouterr().out
    assert "Coverage status: complete" in out
    assert "No qualifying commits found within the verified scope." in out
    assert "ADVISORY [duplicate_content_merged] team/repo @ main: 1" in out
