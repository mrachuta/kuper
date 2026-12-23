import datetime

import pytest
import requests

from kuper import cli as kuper_cli
from kuper import gitlab_activity as kuper


def test_get_config_reads_token_and_excludes(tmp_path):
    service = kuper.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        'token: "abc123"\nexcludes:\n  - group/repo\nauthor_emails:\n  - dev@alias.example\n',
        encoding="utf-8",
    )

    config = service.get_config(str(config_path))

    assert config["token"] == "abc123"
    assert config["excludes"] == ["group/repo"]
    assert config["author_emails"] == ["dev@alias.example"]


def test_get_config_exits_when_file_missing(tmp_path, capsys):
    service = kuper.KuperService()
    missing_path = tmp_path / "missing.yaml"

    with pytest.raises(SystemExit) as exc:
        service.get_config(str(missing_path))

    captured = capsys.readouterr()
    assert exc.value.code == 1
    assert f"Error: Config file not found at '{missing_path}'" in captured.out


def test_get_config_exits_when_token_missing(tmp_path, capsys):
    service = kuper.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text("excludes: []\n", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        service.get_config(str(config_path))

    captured = capsys.readouterr()
    assert exc.value.code == 1
    assert "Error: 'token' not found in config file." in captured.out


def test_get_config_exits_cleanly_on_invalid_yaml(tmp_path):
    service = kuper.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text('token: "abc123"\nexcludes: [repo-a\n', encoding="utf-8")

    with pytest.raises(SystemExit, match="invalid YAML"):
        service.get_config(str(config_path))


def test_get_config_invalid_yaml_does_not_echo_source(tmp_path):
    service = kuper.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text('token: "secret-token-yaml-123"\n: :\n', encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        service.get_config(str(config_path))

    message = str(exc.value)
    assert "Error: invalid YAML in config file" in message
    assert "secret-token-yaml-123" not in message
    assert "token: " not in message
    assert ": :" not in message
    assert "***" not in message


def test_get_config_exits_cleanly_when_file_is_empty(tmp_path):
    service = kuper.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text("", encoding="utf-8")

    with pytest.raises(SystemExit, match="must contain a YAML mapping"):
        service.get_config(str(config_path))


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ('token: ""\n', "non-empty string"),
        ("token: 123\n", "non-empty string"),
        ("token: valid\nexcludes: repo-a\n", "list of strings"),
        ("token: valid\nexcludes: [repo-a, 123]\n", "list of strings"),
        ("token: valid\nauthor_emails: dev@example.com\n", "list of strings"),
    ],
)
def test_get_config_rejects_invalid_value_types(tmp_path, contents, message):
    service = kuper.KuperService()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(contents, encoding="utf-8")

    with pytest.raises(SystemExit, match=message):
        service.get_config(str(config_path))


class _Clock:
    def __init__(self, start=500.0):
        self.now = start
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class _Response:
    def __init__(self, payload=None, status_code=200, links=None, headers=None):
        self.payload = payload if payload is not None else []
        self.status_code = status_code
        self.links = links or {}
        self.headers = headers or {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")


class _ReadOnlyClient:
    """Test HTTP client that only supports explicit GET reads."""

    def __init__(self, handler, clock):
        self.handler = handler
        self.clock = clock
        self.calls = []

    def get(self, url, headers=None, params=None, timeout=None, allow_redirects=True):
        call = {
            "url": url,
            "headers": headers,
            "params": params,
            "timeout": timeout,
            "allow_redirects": allow_redirects,
            "at": self.clock.monotonic(),
        }
        self.calls.append(call)
        return self.handler(url, params, self.calls)

    def __getattr__(self, name):
        raise AssertionError(f"Only GET reads are allowed, got {name!r}")


def test_get_current_user_returns_json_through_governed_transport(capsys):
    clock = _Clock()
    client = _ReadOnlyClient(
        lambda url, params, calls: _Response(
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
    clock = _Clock()

    def handler(url, params, calls):
        raise requests.exceptions.Timeout("request timed out")

    client = _ReadOnlyClient(handler, clock)
    service = kuper.KuperService(
        http_client=client, clock=clock.monotonic, sleeper=clock.sleep
    )

    user = service.get_current_user("https://gitlab.example", "token-1")

    captured = capsys.readouterr()
    assert user is None
    assert "Error fetching current user details" in captured.out
    assert "token-1" not in captured.out + captured.err


def test_get_current_user_returns_none_when_server_rejects_request(capsys):
    clock = _Clock()
    client = _ReadOnlyClient(
        lambda url, params, calls: _Response({"message": "denied"}, status_code=401),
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


def test_generate_report_creates_html(tmp_path, monkeypatch):
    templates = tmp_path / "templates"
    templates.mkdir()
    output = kuper.KuperOutput(template_dir=templates)
    (templates / "template.html").write_text(
        "<html><body><h1>{{ report_title }}</h1>{{ commits }}</body></html>",
        encoding="utf-8",
    )
    (templates / "commit_template.html").write_text(
        "<article>{{ sha }} {{ branch }} {{ date }} {{ commit_message }} {{ diff }}</article>",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    generated_path = output.generate_report(
        commits=[
            {
                "repo_name": "team/repo-a",
                "url": "https://example/commit/1",
                "message": "Initial commit\nextra details",
                "diff": "",
                "short_sha": "abc12345",
                "branch": "main",
                "date": "2026-04-19 10:00",
            },
            {
                "repo_name": "team/repo-b",
                "url": "https://example/commit/2",
                "message": "Second commit",
                "diff": "diff --git a b",
                "short_sha": "def67890",
                "branch": "feature/x",
                "date": "2026-04-19 10:15",
            },
        ],
        report_title="Unit Test Report",
        output_filename="report.html",
    )

    report = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert generated_path == tmp_path / "report.html"
    assert "Unit Test Report" in report
    assert "<h2>team/repo-a</h2>" in report
    assert "<h2>team/repo-b</h2>" in report
    assert "Initial commit" in report
    assert "Diff not available." in report
    assert "diff --git a b" in report


def test_generate_report_escapes_gitlab_content_and_rejects_unsafe_url(
    tmp_path, monkeypatch
):
    templates = tmp_path / "templates"
    templates.mkdir()
    output = kuper.KuperOutput(template_dir=templates)
    (templates / "template.html").write_text(
        "<title>{{ report_title }}</title>{{ commits }}", encoding="utf-8"
    )
    (templates / "commit_template.html").write_text(
        '<a href="{{ commit_url }}">{{ commit_message }}</a>'
        "<pre>{{ diff }}</pre><span>{{ branch }} {{ sha }} {{ date }}</span>",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    output.generate_report(
        commits=[
            {
                "repo_name": '<img src=x onerror="alert(1)">',
                "url": "javascript:alert(1)",
                "message": "<script>alert(2)</script>",
                "diff": "</pre><script>alert(3)</script>",
                "short_sha": "abc<123",
                "branch": 'main" onclick="alert(4)',
                "date": "2026-04-19 <bad>",
            }
        ],
        report_title="Report <unsafe>",
        output_filename="report.html",
    )

    report = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "<script>" not in report
    assert "<img" not in report
    assert "javascript:" not in report
    assert "Report &lt;unsafe&gt;" in report
    assert "&lt;script&gt;alert(2)&lt;/script&gt;" in report
    assert "&lt;/pre&gt;&lt;script&gt;alert(3)&lt;/script&gt;" in report
    assert 'href="#"' in report


def test_render_report_preserves_literal_polish_markup_and_slot_like_text(
    tmp_path,
):
    output = kuper.KuperOutput()
    message = "Zażółć gęślą jaźń <b>markup</b> {{ report_status }} {{ sha }}"
    diff = "+literal {{ report_title }} <script>alert(1)</script>"
    commit = _row(start="2026-12-22")
    commit.update(
        {
            "message": message,
            "short_sha": "abc12345",
            "diff": diff,
            "detail": "available",
        }
    )
    report_path = tmp_path / "report.html"

    output.generate_report(
        [commit],
        "Literal <report>",
        str(report_path),
        report_meta={
            "report_status": "complete",
            "report_period": "2026-12-22 to 2026-12-22 (UTC)",
            "report_scope": "instance https://gitlab.com; account dev@example.com",
            "report_gaps": "None",
            "report_detail": "optional diffs available",
        },
    )

    report = report_path.read_text(encoding="utf-8")
    assert "Zażółć gęślą jaźń" in report
    assert "&lt;b&gt;markup&lt;/b&gt;" in report
    assert "<b>markup</b>" not in report
    assert "{{ report_status }}" in report
    assert "{{ sha }}" in report
    assert "{{ report_title }}" in report
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in report
    assert "<script>alert(1)</script>" not in report
    assert "Coverage status:</strong> complete" in report


def test_generate_report_handles_missing_templates(tmp_path, monkeypatch, capsys):
    output = kuper.KuperOutput(template_dir=tmp_path / "missing-templates")
    monkeypatch.chdir(tmp_path)

    with pytest.raises(kuper.KuperReportError, match="read report templates"):
        output.generate_report([], "Empty Report", "report.html")

    assert not (tmp_path / "report.html").exists()


def test_generate_report_default_templates_do_not_depend_on_working_directory(
    tmp_path, monkeypatch
):
    output = kuper.KuperOutput()
    monkeypatch.chdir(tmp_path)
    report_path = tmp_path / "report.html"

    output.generate_report(
        [
            {
                "repo_name": "team/repo",
                "url": "https://example/commit/1",
                "message": "message",
                "diff": "",
                "short_sha": "abc12345",
                "branch": "main",
                "date": "2026-04-19 10:00",
            }
        ],
        "Report",
        report_path,
        report_meta={
            "report_status": "complete",
            "report_period": "2026-04-19 to 2026-04-19 (UTC)",
            "report_scope": "instance https://example; account dev@example.com",
            "report_gaps": "None",
            "report_detail": "optional diffs not requested",
        },
    )

    report = report_path.read_text(encoding="utf-8")
    assert "Coverage status:</strong> complete" in report
    assert "2026-04-19 to 2026-04-19 (UTC)" in report
    assert "Diff omitted (report not requested)." in report
    assert "{{" not in report


def test_print_console_output_for_list_and_diff_modes(capsys):
    renderer = kuper.KuperOutput()
    commits = [
        {
            "repo_name": "team/repo",
            "date": "2026-04-19 10:00",
            "branch": "main",
            "short_sha": "abc12345",
            "url": "https://example/commit/1",
            "message": "Commit title\nDetails",
            "diff": "",
        }
    ]

    renderer.print_console_output(commits, fetch_diffs=False)
    rendered_output = capsys.readouterr().out
    assert "===> REPOSITORY: team/repo" in rendered_output
    assert "abc12345" in rendered_output
    assert "'Commit title'" in rendered_output

    renderer.print_console_output(commits, fetch_diffs=True)
    rendered_output = capsys.readouterr().out
    assert "https://example/commit/1" in rendered_output


def test_main_exits_for_invalid_date(monkeypatch):
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", "2026/04/19"],
    )

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert str(exc.value) == "Error: date must be YYYY-MM-DD"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("normal-user", "normal-user"), ("../../bad user", "bad_user"), ("...", "user")],
)
def test_safe_filename_component(value, expected):
    assert kuper_cli.safe_filename_component(value) == expected


def test_main_exits_when_end_date_is_before_start_date(monkeypatch):
    start_date = datetime.datetime.now().strftime("%Y-%m-%d")
    end_date = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime(
        "%Y-%m-%d"
    )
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
        ],
    )

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert str(exc.value) == "Error: end-date must be on or after start-date"


def test_main_exits_for_too_old_date(monkeypatch):
    old_date = (datetime.datetime.now() - datetime.timedelta(days=40)).strftime(
        "%Y-%m-%d"
    )
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", old_date],
    )

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert "Error: start-date must be on or after" in str(exc.value)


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


def _stub_cli_service(monkeypatch, result, captured=None):
    captured = captured if captured is not None else {}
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
        lambda self, instance, token, transport=None: {
            "email": "dev@example.com",
            "username": "devuser",
        },
    )

    def fake_collect(self, *args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return result

    monkeypatch.setattr(kuper_cli.KuperService, "get_gitlab_commits", fake_collect)
    return captured


def test_main_accepts_start_date_exactly_32_calendar_days_ago(monkeypatch, capsys):
    boundary_date = (datetime.date.today() - datetime.timedelta(days=32)).isoformat()
    monkeypatch.setattr(
        kuper_cli.sys,
        "argv",
        ["kuper.py", "--instance", "https://gitlab.com", "--start-date", boundary_date],
    )
    _stub_cli_service(monkeypatch, _result([]))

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
    _stub_cli_service(monkeypatch, _result([]))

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
    _stub_cli_service(monkeypatch, _result([]))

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
    _stub_cli_service(monkeypatch, _result([_row(start=start_date)]))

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
    assert "report_period" in report_meta and "report_scope" in report_meta
    assert "Report generated:" in capsys.readouterr().out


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
    captured = _stub_cli_service(monkeypatch, _result([_row(start=start_date)]))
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


def _service_fixture(clock, diff_failure=False):
    commit = {
        "id": "b" * 40,
        "short_id": "bbbbbbbb",
        "author_email": "dev@example.com",
        "created_at": "2026-12-20T09:00:00Z",
        "web_url": "https://gitlab.example/team/repo/-/commit/" + "b" * 40,
        "message": "Work in progress\n\ndetails",
        "parent_ids": ["a" * 40],
    }
    event = {
        "id": 1,
        "action_name": "pushed to",
        "project_id": 11,
        "created_at": "2026-12-22T10:00:00Z",
        "push_data": {
            "action": "pushed",
            "ref": "refs/heads/feature/x",
            "ref_type": "branch",
            "commit_from": "a" * 40,
            "commit_to": "b" * 40,
            "commit_count": 1,
        },
    }

    def handler(url, params, calls):
        path = url.split("gitlab.example", 1)[1].split("?", 1)[0]
        if path == "/api/v4/user":
            return _Response({"email": "dev@example.com", "username": "devuser"})
        if path == "/api/v4/events":
            return _Response([event])
        if path == "/api/v4/projects/11":
            return _Response(
                {"id": 11, "path_with_namespace": "team/repo", "default_branch": "main"}
            )
        if path == "/api/v4/projects/11/merge_requests":
            return _Response([])
        if path == "/api/v4/projects/11/repository/commits":
            ref = (params or {}).get("ref_name", "")
            before, _, after = ref.partition("..")
            if before == after:
                return _Response([])
            return _Response([commit])
        if (
            path
            == "/api/v4/projects/11/repository/commits/" + "b" * 40 + "/merge_requests"
        ):
            return _Response([])
        if "/repository/commits/" in path and path.endswith("/diff"):
            if diff_failure:
                return _Response({"message": "nope"}, status_code=500)
            return _Response(
                [
                    {
                        "old_path": "a.py",
                        "new_path": "a.py",
                        "diff": "+hello",
                        "new_file": False,
                    }
                ]
            )
        raise AssertionError(f"Unexpected URL: {url}")

    client = _ReadOnlyClient(handler, clock)
    service = kuper.KuperService(
        http_client=client, clock=clock.monotonic, sleeper=clock.sleep
    )
    return service, client, commit


def test_service_routes_profile_metadata_list_groups_and_diffs_through_one_transport(
    capsys,
):
    clock = _Clock()
    service, client, commit = _service_fixture(clock)

    transport = service.create_transport("https://gitlab.example", "token-seam-1")
    user = service.get_current_user(
        "https://gitlab.example", "token-seam-1", transport=transport
    )
    result = service.get_gitlab_commits(
        "https://gitlab.example",
        "token-seam-1",
        datetime.datetime(2026, 12, 22),
        user["email"],
        fetch_diffs=True,
        transport=transport,
        run_started_at=datetime.datetime(
            2026, 12, 22, 12, 0, tzinfo=datetime.timezone.utc
        ),
    )

    assert service.transport is transport
    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == ["b" * 40]
    paths = [
        call["url"].split("gitlab.example", 1)[1].split("?", 1)[0]
        for call in client.calls
    ]
    assert "/api/v4/user" in paths
    assert "/api/v4/projects/11" in paths
    assert "/api/v4/events" in paths
    assert "/api/v4/projects/11/repository/commits" in paths
    assert (
        "/api/v4/projects/11/repository/commits/" + "b" * 40 + "/merge_requests"
        in paths
    )
    assert any(path.endswith("/diff") for path in paths)
    assert not any("/repository/compare" in path for path in paths)
    assert all(
        call["headers"] == {"PRIVATE-TOKEN": "token-seam-1"} for call in client.calls
    )
    assert all(call["allow_redirects"] is False for call in client.calls)
    assert all(call["timeout"] is not None for call in client.calls)
    starts = [call["at"] for call in client.calls]
    for index, start in enumerate(starts):
        assert (
            len([other for other in starts[: index + 1] if 0 <= start - other < 1.0])
            <= 3
        )

    out = capsys.readouterr()
    diagnostics = out.out + out.err + str(result)
    assert "token-seam-1" not in diagnostics
    assert commit["id"] in str(result)


def test_service_diagnostics_never_contain_credentials_on_transport_failure(capsys):
    clock = _Clock()
    service, client, _ = _service_fixture(clock)

    client.handler = lambda url, params, calls: _Response(
        {"message": "denied"}, status_code=401
    )

    user = service.get_current_user("https://gitlab.example", "token-seam-2")

    assert user is None
    captured = capsys.readouterr()
    assert "Error fetching current user details" in captured.out
    assert "token-seam-2" not in captured.out + captured.err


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
