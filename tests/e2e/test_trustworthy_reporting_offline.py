import re
import subprocess
from pathlib import Path

import pytest

from kuper import cli as kuper_cli
from kuper.gitlab_activity import KuperReportError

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


def make_result(commits, status="complete", gaps=None, detail="not_requested"):
    return {
        "status": status,
        "commits": commits,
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


def run_cli(monkeypatch, tmp_path, *extra, end_date="2026-12-22"):
    monkeypatch.chdir(tmp_path)
    argv = [
        "kuper",
        "--instance",
        "https://gitlab.example",
        "--start-date",
        "2026-12-22",
    ]
    if end_date is not None:
        argv.extend(["--end-date", end_date])
    argv.extend(extra)
    monkeypatch.setattr(kuper_cli.sys, "argv", argv)
    kuper_cli.main()


def html_reports(tmp_path):
    return sorted(Path(tmp_path).glob("commit_report_*.html"))


def test_complete_report_matches_between_terminal_and_html_without_credentials(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([make_row()]))

    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    assert "Report period: 2026-12-22 to 2026-12-22 (UTC)" in out
    assert "Report scope:" in out and "https://gitlab.example" in out
    assert "dev@example.com" in out and "team/repo@main" in out
    assert "Coverage status: complete" in out
    assert "aaaaaaaa" in out and ROW_URL in out
    assert "Report generated:" in out
    assert SECRET not in out

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> complete" in html_report
    assert "2026-12-22 to 2026-12-22 (UTC)" in html_report
    assert "https://gitlab.example" in html_report
    assert "team/repo@main" in html_report
    assert ROW_URL in html_report
    assert "aaaaaaaa" in html_report
    assert "Ship trustworthy reporting" in html_report
    assert SECRET not in html_report


def test_verified_zero_reports_no_qualifying_commits_and_exits_zero(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([]))

    run_cli(monkeypatch, tmp_path)

    out = capsys.readouterr().out
    assert "Coverage status: complete" in out
    assert "No qualifying commits found within the verified scope." in out
    assert "No new commits found." not in out


def test_verified_zero_with_report_writes_artifact_and_announces_path(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([]))

    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    assert "Coverage status: complete" in out
    assert "No qualifying commits found within the verified scope." in out
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    assert f"Report generated: {reports[0]}" in out
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> complete" in html_report
    assert "No qualifying commits found within the verified scope." in html_report
    assert "GAP [" not in html_report


def test_incomplete_zero_rows_with_report_retains_gaps_and_never_claims_verified_zero(
    monkeypatch, tmp_path, capsys
):
    gap = {
        "stage": "push evidence",
        "scope": "team/repo@main event 7",
        "reason": "unverified push range",
        "description": "Merge request lookup returned nothing.",
    }
    install_stub(monkeypatch, make_result([], status="incomplete", gaps=[gap]))

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert "Coverage status: incomplete" in out
    assert "Report generated:" in out
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert "GAP [push evidence] team/repo@main event 7: unverified push range" in (
        html_report
    )
    assert "No qualifying commits found within the verified scope." not in html_report


def test_omitted_report_flag_creates_no_artifact_and_no_optional_diff_requests(
    monkeypatch, tmp_path, capsys
):
    today = datetime.datetime.now(datetime.timezone.utc).date()
    today_text = today.isoformat()
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    commit = make_commit(
        sha("1"),
        message="Offline no-report run",
        web_url="https://gitlab.example/team/repo/-/commit/" + sha("1"),
    )
    gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), f"{today_text}T09:15:00Z", event_id=1)
    )
    gitlab.add_range(1, A, sha("1"), [commit])

    def fake_config(self, path=None):
        return {"token": SECRET, "excludes": [], "author_emails": []}

    def fake_transport(self, instance, token):
        transport = GitLabTransport(
            instance,
            token,
            http_client=gitlab,
            clock=clock.monotonic,
            sleeper=clock.sleep,
            wall_clock=clock.wall,
        )
        return transport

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
        ],
    )

    kuper_cli.main()

    out = capsys.readouterr().out
    assert "Coverage status: complete" in out
    assert sha("1")[:8] in out
    assert "Report generated:" not in out
    assert html_reports(tmp_path) == []
    paths = gitlab.paths()
    assert not any(path.endswith("/diff") for path in paths)
    assert SECRET not in out


def test_incomplete_coverage_exits_nonzero_with_gap_and_matching_html(
    monkeypatch, tmp_path, capsys
):
    gap = {
        "stage": "push evidence",
        "scope": "team/repo@main event 9",
        "reason": "unverified push range",
        "description": "Compare timed out and no targeted merge request resolved it.",
    }
    install_stub(
        monkeypatch,
        make_result([make_row()], status="incomplete", gaps=[gap]),
    )

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert "Coverage status: incomplete" in out
    assert "GAP [push evidence] team/repo@main event 9: unverified push range" in out
    assert "Compare timed out" in out
    assert "No qualifying commits found within the verified scope." not in out
    assert "Report incomplete: required coverage could not be verified" in out
    assert "aaaaaaaa" in out

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert "unverified push range" in html_report
    assert "team/repo@main event 9" in html_report
    assert "aaaaaaaa" in html_report
    assert "No qualifying commits found" not in html_report


def test_invalid_input_with_report_writes_no_artifact(monkeypatch, tmp_path, capsys):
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
            "2026-12-21",
            "--report",
        ],
    )
    monkeypatch.setattr(
        kuper_cli.KuperService,
        "get_config",
        lambda self, path=None: (_ for _ in ()).throw(
            AssertionError("invalid input must not read config")
        ),
    )

    with pytest.raises(SystemExit) as exc:
        kuper_cli.main()

    assert str(exc.value) == "Error: end-date must be on or after start-date"
    out = capsys.readouterr().out
    assert "Report generated:" not in out
    assert html_reports(tmp_path) == []


def test_fatal_collection_failure_with_report_writes_no_artifact(
    monkeypatch, tmp_path, capsys
):
    from kuper.gitlab_activity import KuperAPIError

    install_stub(monkeypatch, make_result([]))

    def fail_collection(self, *args, **kwargs):
        raise KuperAPIError("Could not fetch GitLab events: simulated failure")

    monkeypatch.setattr(kuper_cli.KuperService, "get_gitlab_commits", fail_collection)

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert str(exc.value) == "Error: Could not fetch GitLab events: simulated failure"
    out = capsys.readouterr().out
    assert "Report generated:" not in out
    assert "No qualifying commits found within the verified scope." not in out
    assert html_reports(tmp_path) == []
    assert list(tmp_path.iterdir()) == []


def test_report_write_failure_at_replace_leaves_no_artifact_or_temp_file(
    monkeypatch, tmp_path, capsys
):
    from kuper import gitlab_activity

    install_stub(monkeypatch, make_result([make_row()]))

    def fail_replace(source, destination):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(gitlab_activity.os, "replace", fail_replace)

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert str(exc.value) == (
        "Error: Could not write report: simulated replace failure"
    )
    out = capsys.readouterr().out
    assert "Report generated:" not in out
    assert html_reports(tmp_path) == []
    assert list(tmp_path.iterdir()) == []


def test_report_write_failure_never_announces_a_path(monkeypatch, tmp_path, capsys):
    install_stub(monkeypatch, make_result([make_row()]))

    def fail_write(self, *args, **kwargs):
        raise KuperReportError("Could not write report: disk full")

    monkeypatch.setattr(kuper_cli.KuperOutput, "generate_report", fail_write)

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert str(exc.value) == "Error: Could not write report: disk full"
    out = capsys.readouterr().out
    assert "Report generated:" not in out
    assert ".html" not in out
    assert html_reports(tmp_path) == []


def test_html_distinguishes_omitted_and_unavailable_optional_details(
    monkeypatch, tmp_path, capsys
):
    install_stub(
        monkeypatch,
        make_result(
            [make_row(detail="unavailable", diff="")],
            detail="unavailable",
        ),
    )
    run_cli(monkeypatch, tmp_path, "--report")
    unavailable_html = html_reports(tmp_path)[-1].read_text(encoding="utf-8")
    assert "Optional diff unavailable for this commit." in unavailable_html
    assert "optional diffs unavailable" in unavailable_html
    assert "Coverage status:</strong> complete" in unavailable_html

    for report in html_reports(tmp_path):
        report.unlink()
    capsys.readouterr()

    install_stub(
        monkeypatch,
        make_result(
            [make_row(detail="not_requested", diff="")],
            detail="not_requested",
        ),
    )
    run_cli(monkeypatch, tmp_path, "--report")
    omitted_html = html_reports(tmp_path)[-1].read_text(encoding="utf-8")
    assert "Diff omitted (report not requested)." in omitted_html
    assert "optional diffs not requested" in omitted_html
    assert "Coverage status:</strong> complete" in omitted_html


# --- Full-pipeline offline cases (no stubbed collector) ---------------------

import datetime
import os
import sys

from kuper.gitlab_activity import KuperOutput, KuperReportError, KuperService
from kuper.gitlab_transport import GitLabTransport

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))
from support import (  # noqa: E402
    DecodeErrorResponse,
    FakeClock,
    FakeGitLab,
    FakeResponse,
    NullJsonResponse,
    make_commit,
    make_push_event,
    run_collect,
)

A = "a" * 40
B = "b" * 40


def sha(char):
    return char * 40


def test_full_pipeline_reference_set_dedup_and_rate_windows_include_profile_pages_retry_diffs(
    capsys,
):
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo", default_branch="main")
    gitlab.add_project(2, "fork/repo", default_branch="main")
    original = sha("1")
    merge_commit = sha("9")
    gitlab.sequences["/api/v4/events"] = [
        FakeResponse(
            [
                make_push_event(
                    1, "feature/work", A, original, "2026-12-22T08:00:00Z", event_id=1
                ),
                make_push_event(
                    1, "release", A, merge_commit, "2026-12-22T10:00:00Z", event_id=2
                ),
            ],
            links={"next": {"url": "/api/v4/events?page=2"}},
        ),
        FakeResponse(
            [
                make_push_event(
                    2, "main", A, original, "2026-12-22T09:00:00Z", event_id=3
                )
            ]
        ),
    ]
    # First direct range lookup is throttled once with an explicit zero-second
    # delay; the retry must pass through the same rolling gate.
    gitlab.range_sequences[("1", A, original)] = [
        FakeResponse(
            {"message": "slow down"}, status_code=429, headers={"Retry-After": "0"}
        ),
        FakeResponse([make_commit(original)]),
    ]
    gitlab.add_range(
        1,
        A,
        merge_commit,
        [
            make_commit(original),
            make_commit(merge_commit, email="merger@example.com"),
        ],
    )
    gitlab.add_mr(
        1,
        22,
        source_branch="feature/work",
        target_branch="release",
        sha=original,
        merge_commit_sha=merge_commit,
        commits=[make_commit(original)],
    )
    gitlab.add_range(2, A, original, [make_commit(original)])

    service = KuperService(
        http_client=gitlab,
        clock=clock.monotonic,
        sleeper=clock.sleep,
        wall_clock=clock.wall,
    )
    transport = service.create_transport("https://gitlab.example", "tok-full-1")
    profile = service.get_current_user(
        "https://gitlab.example", "tok-full-1", transport=transport
    )
    result = service.get_gitlab_commits(
        "https://gitlab.example",
        "tok-full-1",
        datetime.date(2026, 12, 22),
        profile["email"],
        fetch_diffs=True,
        end_date=datetime.date(2026, 12, 22),
        transport=transport,
        run_started_at=datetime.datetime(
            2026, 12, 23, 0, 0, tzinfo=datetime.timezone.utc
        ),
    )

    # Independently enumerated reference set: one row, target representative,
    # earliest observed push date, no duplicate from the fork/MR/source.
    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert len(result["commits"]) == 1
    row = result["commits"][0]
    assert row["sha"] == original
    assert row["repo_name"] == "team/repo"
    assert row["branch"] == "release"
    assert row["date"] == "2026-12-22 08:00"
    assert row["detail"] == "available"
    assert result["detail"] == "available"

    paths = gitlab.paths()
    # Profile, pages, retries and diffs all used the same governed client.
    assert paths.count("/api/v4/user") == 1
    assert paths.count("/api/v4/events") == 2
    # Project 1 range-list calls: capability probe, throttled attempt, retry,
    # and the second direct range. Project 2 has one direct range.
    assert paths.count("/api/v4/projects/1/repository/commits") == 4
    assert paths.count("/api/v4/projects/2/repository/commits") == 1
    assert (
        paths.count(f"/api/v4/projects/1/repository/commits/{original}/merge_requests")
        == 1
    )
    assert sum(1 for path in paths if path.endswith("/diff")) == 1
    assert not any("/repository/compare" in path for path in paths)
    assert all(call["allow_redirects"] is False for call in gitlab.calls)

    starts = [call["at"] for call in gitlab.calls]
    assert len(starts) >= 12
    for index, start in enumerate(starts):
        in_window = [other for other in starts[: index + 1] if 0 <= start - other < 1.0]
        assert len(in_window) <= 3

    diagnostics = capsys.readouterr()
    assert "tok-full-1" not in diagnostics.out + diagnostics.err + str(result)


def test_full_pipeline_incomplete_and_verified_empty_outcomes_stay_distinct():
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.ranges[("1", A, sha("1"))] = (404, {"message": "not found"})

    service = KuperService(
        http_client=gitlab,
        clock=clock.monotonic,
        sleeper=clock.sleep,
        wall_clock=clock.wall,
    )
    transport = service.create_transport("https://gitlab.example", "tok")
    incomplete = service.get_gitlab_commits(
        "https://gitlab.example",
        "tok",
        datetime.date(2026, 12, 22),
        "dev@example.com",
        end_date=datetime.date(2026, 12, 22),
        transport=transport,
        run_started_at=datetime.datetime(
            2026, 12, 23, 0, 0, tzinfo=datetime.timezone.utc
        ),
    )

    assert incomplete["status"] == "incomplete"
    assert incomplete["commits"] == []
    assert incomplete["gaps"]

    empty_clock = FakeClock()
    empty_gitlab = FakeGitLab(empty_clock)
    empty_gitlab.add_project(1, "team/repo")
    empty_gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), "2026-12-22T09:00:00Z", event_id=1)
    )
    empty_gitlab.add_range(1, A, sha("1"), [])
    empty_service = KuperService(
        http_client=empty_gitlab,
        clock=empty_clock.monotonic,
        sleeper=empty_clock.sleep,
        wall_clock=empty_clock.wall,
    )
    empty_transport = empty_service.create_transport("https://gitlab.example", "tok")
    verified_empty = empty_service.get_gitlab_commits(
        "https://gitlab.example",
        "tok",
        datetime.date(2026, 12, 22),
        "dev@example.com",
        end_date=datetime.date(2026, 12, 22),
        transport=empty_transport,
        run_started_at=datetime.datetime(
            2026, 12, 23, 0, 0, tzinfo=datetime.timezone.utc
        ),
    )

    assert verified_empty["status"] == "complete"
    assert verified_empty["commits"] == []
    assert verified_empty["gaps"] == []


def test_html_only_walkthrough_identifies_period_scope_status_and_source_link(
    monkeypatch, tmp_path, capsys
):
    today = datetime.datetime.now(datetime.timezone.utc).date()
    today_text = today.isoformat()
    today_timestamp = f"{today_text}T09:15:00Z"
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    commit = make_commit(
        sha("1")[:40],
        message="HTML walkthrough commit",
        web_url="https://gitlab.example/team/repo/-/commit/" + sha("1"),
    )
    gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), today_timestamp, event_id=1)
    )
    gitlab.add_range(1, A, sha("1"), [commit])

    def fake_config(self, path=None):
        return {"token": SECRET, "excludes": [], "author_emails": []}

    def fake_transport(self, instance, token):
        transport = GitLabTransport(
            instance,
            token,
            http_client=gitlab,
            clock=clock.monotonic,
            sleeper=clock.sleep,
            wall_clock=clock.wall,
        )
        self.transport = transport
        return transport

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

    kuper_cli.main()
    capsys.readouterr()  # HTML-only review: ignore terminal output here

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert today_text in html_report
    assert "Coverage status:</strong> complete" in html_report
    assert "https://gitlab.example" in html_report
    assert "dev@example.com" in html_report
    assert "team/repo@main" in html_report
    assert "HTML walkthrough commit" in html_report
    assert "https://gitlab.example/team/repo/-/commit/" + sha("1") in html_report
    assert SECRET not in html_report


def test_omitted_end_cutoff_and_accepted_author_identities_match_terminal_and_html(
    monkeypatch, tmp_path, capsys
):
    result = make_result([make_row()])
    result["period"] = {
        "start": "2026-12-22",
        "end": "2026-12-22",
        "start_at": "2026-12-22T00:00:00+00:00",
        "end_at": None,
        "cutoff": "2026-12-22T11:15:30+00:00",
    }
    result["scope"].update(
        {
            "account": "dev@example.com",
            "aliases": ["alias@work.example"],
            "authors": ["dev@example.com", "alias@work.example"],
        }
    )
    install_stub(monkeypatch, result)

    run_cli(monkeypatch, tmp_path, "--report", end_date=None)

    out = capsys.readouterr().out
    period_line = next(
        line for line in out.splitlines() if line.startswith("Report period: ")
    )
    scope_line = next(
        line for line in out.splitlines() if line.startswith("Report scope: ")
    )
    period_value = period_line.split("Report period: ", 1)[1]
    scope_value = scope_line.split("Report scope: ", 1)[1]
    assert period_value == (
        "2026-12-22 00:00 to 2026-12-22 11:15:30 UTC (run-start cutoff)"
    )
    assert "authors dev@example.com, alias@work.example" in scope_value
    assert "alias@work.example" in out

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert period_value in html_report
    assert scope_value in html_report
    assert "alias@work.example" in html_report
    assert (
        period_value in html_report.split("</title>")[0] or period_value in html_report
    )
    assert SECRET not in html_report


# --- T033 offline full-pipeline convergence fixtures ------------------------


def test_report_rows_match_expected_distinct_commits_across_repositories(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/one")
    gitlab.add_project(2, "team/two")
    first = make_commit(
        sha("5"),
        message="First subject",
        short_id="same1234",
        web_url="https://gitlab.example/team/one/-/commit/" + sha("5"),
    )
    second = make_commit(
        sha("6"),
        message="Second subject",
        short_id="same1234",
        web_url="https://gitlab.example/team/two/-/commit/" + sha("6"),
    )
    gitlab.events.append(
        make_push_event(1, "main", A, sha("5"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(2, "main", A, sha("5"), "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.events.append(
        make_push_event(2, "main", A, sha("6"), "2026-12-22T09:00:00Z", event_id=3)
    )
    gitlab.add_range(1, A, sha("5"), [first])
    gitlab.add_range(2, A, sha("5"), [first])
    gitlab.add_range(2, A, sha("6"), [second])

    result = run_collect(gitlab)
    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("5"), sha("6")]
    install_stub(monkeypatch, result)

    run_cli(monkeypatch, tmp_path, "--report")

    captured = capsys.readouterr()
    out = captured.out
    assert SECRET not in out + captured.err
    period_line = next(
        line for line in out.splitlines() if line.startswith("Report period: ")
    )
    scope_line = next(
        line for line in out.splitlines() if line.startswith("Report scope: ")
    )
    period_value = period_line.split("Report period: ", 1)[1]
    scope_value = scope_line.split("Report scope: ", 1)[1]
    assert period_value == "2026-12-22 to 2026-12-22 (UTC)"
    assert "team/one@main" in scope_value and "team/two@main" in scope_value

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    first_url = "https://gitlab.example/team/one/-/commit/" + sha("5")
    second_url = "https://gitlab.example/team/two/-/commit/" + sha("6")
    assert out.count(first_url) == 1 and out.count(second_url) == 1
    assert html_report.count(f'href="{first_url}"') == 1
    assert html_report.count(f'href="{second_url}"') == 1
    assert html_report.count("same1234") == 2
    assert html_report.count("<h2>team/one</h2>") == 1
    assert html_report.count("<h2>team/two</h2>") == 1
    assert html_report.count("First subject") == 1
    assert html_report.count("Second subject") == 1
    assert html_report.count("2026-12-22 09:00") == 2
    assert html_report.count("<strong>Branch:</strong> main") == 2
    assert period_value in html_report
    assert scope_value in html_report
    assert "Coverage status:</strong> complete" in html_report
    assert SECRET not in html_report


NOTICE_PL = (
    "Niniejszy raport ma charakter zestawienia technicznego i może obejmować "
    "commity dodatkowe (kontekstowe, porządkowe lub inne niż działalność twórcza). "
    "Wykaz commitów zakwalifikowanych jako praca twórcza określa powiązana notatka "
    "autora w systemie raportowania — wyłącznie oba dokumenty łącznie (wraz z "
    "właściwą akceptacją/ewidencją wg umowy lub regulaminu) stanowią podstawę do "
    "dokumentowania honorarium autorskiego."
)


def fixed_generation(monkeypatch, iso_date):
    monkeypatch.setattr(
        kuper_cli, "utc_generation_date", lambda now=None: iso_date, raising=False
    )


def header_after_title(html_report):
    after_title = html_report.split("</h1>", 1)[1].lstrip()
    match = re.match(r'<p[^>]*\blang="pl"[^>]*>(.*?)</p>', after_title, re.DOTALL)
    return match.group(1) if match else None


def header_generated_date(html_report):
    match = re.search(
        r"<strong>Generated \(UTC\):</strong>\s*(\d{4}-\d{2}-\d{2})",
        html_report,
    )
    return match.group(1) if match else None


def test_header_notice_and_generation_date_for_explicit_end(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([make_row()]))
    fixed_generation(monkeypatch, "2026-12-23")

    run_cli(monkeypatch, tmp_path, "--report", end_date="2026-12-22")

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert header_after_title(html_report) == NOTICE_PL
    assert html_report.index("</h1>") < html_report.index("<details")
    assert "Period:</strong> 2026-12-22 to 2026-12-22 (UTC)" in html_report
    assert header_generated_date(html_report) == "2026-12-23"


def test_header_notice_and_cutoff_for_omitted_end(monkeypatch, tmp_path, capsys):
    result = make_result([make_row()])
    result["period"] = {
        "start": "2026-12-22",
        "end": "2026-12-22",
        "start_at": "2026-12-22T00:00:00+00:00",
        "end_at": None,
        "cutoff": "2026-12-22T11:15:30+00:00",
    }
    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")

    run_cli(monkeypatch, tmp_path, "--report", end_date=None)

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert header_after_title(html_report) == NOTICE_PL
    assert (
        "2026-12-22 00:00 to 2026-12-22 11:15:30 UTC (run-start cutoff)" in html_report
    )
    assert header_generated_date(html_report) == "2026-12-22"


def test_header_keeps_cutoff_date_and_generation_date_separate_across_utc_midnight(
    monkeypatch, tmp_path, capsys
):
    result = make_result([make_row()])
    result["period"] = {
        "start": "2026-12-22",
        "end": "2026-12-22",
        "start_at": "2026-12-22T00:00:00+00:00",
        "end_at": None,
        "cutoff": "2026-12-22T23:59:59+00:00",
    }
    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-23")

    run_cli(monkeypatch, tmp_path, "--report", end_date=None)

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert header_after_title(html_report) == NOTICE_PL
    assert (
        "Period:</strong> 2026-12-22 00:00 to 2026-12-22 23:59:59 UTC "
        "(run-start cutoff)" in html_report
    )
    assert header_generated_date(html_report) == "2026-12-23"


def test_verified_empty_report_has_notice_and_generation_date_header(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([]))
    fixed_generation(monkeypatch, "2026-12-23")

    run_cli(monkeypatch, tmp_path, "--report", end_date="2026-12-22")

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert header_after_title(html_report) == NOTICE_PL
    assert "Period:</strong> 2026-12-22 to 2026-12-22 (UTC)" in html_report
    assert header_generated_date(html_report) == "2026-12-23"
    assert "No qualifying commits found within the verified scope." in html_report
    assert "Coverage status:</strong> complete" in html_report
    assert "<details" not in html_report


def test_available_diff_text_appears_only_inside_a_closed_disclosure(
    monkeypatch, tmp_path, capsys
):
    diff_text = "+available diff line from gitlab"
    install_stub(
        monkeypatch,
        make_result([make_row(diff=diff_text, detail="available")], detail="available"),
    )

    run_cli(monkeypatch, tmp_path, "--report")

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert html_report.count("<details") == 1
    assert "<details open" not in html_report
    assert html_report.count(diff_text) == 1
    start = html_report.index("<details")
    end = html_report.index("</details>")
    assert diff_text in html_report[start:end]
    assert html_report.count("Ship trustworthy reporting") == 1
    assert html_report.index("Ship trustworthy reporting") < start


def test_empty_reports_have_no_actionable_detail_controls(
    monkeypatch, tmp_path, capsys
):
    gap = {
        "stage": "push evidence",
        "scope": "team/repo@main event 3",
        "reason": "unverified push range",
        "description": "No merge request resolved it.",
    }
    cases = [
        (make_result([]), None),
        (make_result([], status="incomplete", gaps=[gap]), 1),
    ]
    for result, expected_code in cases:
        for report in html_reports(tmp_path):
            report.unlink()
        install_stub(monkeypatch, result)
        if expected_code is None:
            run_cli(monkeypatch, tmp_path, "--report")
        else:
            with pytest.raises(SystemExit) as exc:
                run_cli(monkeypatch, tmp_path, "--report")
            assert exc.value.code == expected_code
        capsys.readouterr()
        html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
        assert "<button" not in html_report
        assert 'class="controls"' not in html_report
        assert "<details" not in html_report
        assert "if (expandAll && collapseAll)" in html_report


def test_unavailable_and_omitted_details_stay_distinct_and_closed(
    monkeypatch, tmp_path, capsys
):
    for row_detail, expected_text, unexpected_text in [
        (
            "unavailable",
            "Optional diff unavailable for this commit.",
            "Diff omitted (report not requested).",
        ),
        (
            "not_requested",
            "Diff omitted (report not requested).",
            "Optional diff unavailable for this commit.",
        ),
    ]:
        for report in html_reports(tmp_path):
            report.unlink()
        install_stub(
            monkeypatch,
            make_result(
                [make_row(diff="", detail=row_detail)],
                detail=row_detail,
            ),
        )
        run_cli(monkeypatch, tmp_path, "--report")
        capsys.readouterr()
        html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
        assert expected_text in html_report
        assert unexpected_text not in html_report
        assert "Ship trustworthy reporting" in html_report
        assert "Coverage status:</strong> complete" in html_report
        assert "<details open" not in html_report


def test_optional_diff_failure_keeps_commit_coverage_and_unavailable_details(
    monkeypatch, tmp_path, capsys
):
    today = datetime.datetime.now(datetime.timezone.utc).date()
    today_text = today.isoformat()
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    commit = make_commit(
        sha("1"),
        message="Diff failure commit",
        web_url="https://gitlab.example/team/repo/-/commit/" + sha("1"),
    )
    gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), f"{today_text}T09:15:00Z", event_id=1)
    )
    gitlab.add_range(1, A, sha("1"), [commit])
    gitlab.diffs[("1", sha("1"))] = FakeResponse({"message": "boom"}, status_code=500)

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

    kuper_cli.main()

    out = capsys.readouterr().out
    assert "Coverage status: complete" in out
    assert SECRET not in out
    assert any(path.endswith("/diff") for path in gitlab.paths())
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Diff failure commit" in html_report
    assert "Optional diff unavailable for this commit." in html_report
    assert "Coverage status:</strong> complete" in html_report
    assert "optional diffs unavailable" in html_report
    assert "<details open" not in html_report


def test_full_pipeline_direct_range_not_merge_base_and_no_diffs_when_off():
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    direct = make_commit(sha("1"))
    leaked_by_merge_base = make_commit(sha("8"))
    gitlab.events.append(
        make_push_event(1, "main", A, sha("2"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, sha("2"), [direct])
    service = KuperService(
        http_client=gitlab,
        clock=clock.monotonic,
        sleeper=clock.sleep,
        wall_clock=clock.wall,
    )
    transport = service.create_transport("https://gitlab.example", "tok-t033")
    result = service.get_gitlab_commits(
        "https://gitlab.example",
        "tok-t033",
        datetime.date(2026, 12, 22),
        "dev@example.com",
        fetch_diffs=False,
        end_date=datetime.date(2026, 12, 22),
        transport=transport,
        run_started_at=datetime.datetime(
            2026, 12, 23, 0, 0, tzinfo=datetime.timezone.utc
        ),
    )

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert leaked_by_merge_base["id"] not in str(result["commits"])
    assert result["detail"] == "not_requested"
    paths = gitlab.paths()
    assert not any("/repository/compare" in path for path in paths)
    assert not any(path.endswith("/diff") for path in paths)
    range_requests = [
        call["ref_name"]
        for call in gitlab.range_calls
        if call["ref_name"].partition("..")[0] != call["ref_name"].partition("..")[2]
    ]
    assert range_requests == [f"{A}..{sha('2')}"]


def test_full_pipeline_mr_only_fallback_cannot_credit_unverified_push():
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    original = sha("1")
    gitlab.events.append(
        make_push_event(1, "feature/x", A, sha("2"), "2026-12-22T09:00:00Z", event_id=4)
    )
    gitlab.ranges[("1", A, sha("2"))] = (404, {"message": "not found"})
    gitlab.add_mr(
        1,
        5,
        source_branch="feature/x",
        target_branch="main",
        sha=sha("2"),
        commits=[make_commit(original)],
    )
    service = KuperService(
        http_client=gitlab,
        clock=clock.monotonic,
        sleeper=clock.sleep,
        wall_clock=clock.wall,
    )
    transport = service.create_transport("https://gitlab.example", "tok-t033")
    result = service.get_gitlab_commits(
        "https://gitlab.example",
        "tok-t033",
        datetime.date(2026, 12, 22),
        "dev@example.com",
        fetch_diffs=True,
        end_date=datetime.date(2026, 12, 22),
        transport=transport,
        run_started_at=datetime.datetime(
            2026, 12, 23, 0, 0, tzinfo=datetime.timezone.utc
        ),
    )

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(gap["reason"] == "unverified push range" for gap in result["gaps"])
    paths = gitlab.paths()
    assert "/api/v4/projects/1/merge_requests" not in paths
    assert not any("/merge_requests/5/commits" in path for path in paths)
    assert not any(path.endswith("/diff") for path in paths)


def test_full_pipeline_terminal_throttle_stops_requests_and_preserves_known_rows():
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, sha("2"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(
            1, "feature/y", sha("3"), sha("4"), "2026-12-22T10:00:00Z", event_id=2
        )
    )
    gitlab.add_range(1, A, sha("2"), [make_commit(sha("1"))])
    gitlab.ranges[("1", sha("3"), sha("4"))] = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )
    service = KuperService(
        http_client=gitlab,
        clock=clock.monotonic,
        sleeper=clock.sleep,
        wall_clock=clock.wall,
    )
    transport = service.create_transport("https://gitlab.example", "tok-t033")
    result = service.get_gitlab_commits(
        "https://gitlab.example",
        "tok-t033",
        datetime.date(2026, 12, 22),
        "dev@example.com",
        fetch_diffs=True,
        end_date=datetime.date(2026, 12, 22),
        transport=transport,
        run_started_at=datetime.datetime(
            2026, 12, 23, 0, 0, tzinfo=datetime.timezone.utc
        ),
    )

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert result["commits"][0]["detail"] == "unavailable"
    assert any(
        gap["stage"] == "request limit" and gap["reason"] == "terminal throttling stop"
        for gap in result["gaps"]
    )
    paths = gitlab.paths()
    assert len(paths) == 6
    assert paths[-1] == "/api/v4/projects/1/repository/commits"
    assert not any(path.endswith("/diff") for path in paths)


# --- Phase 7 convergence regressions (T018, T019) ---------------------------


def test_fractional_utc_cutoff_is_preserved_in_terminal_and_html(
    monkeypatch, tmp_path, capsys
):
    result = make_result([make_row()])
    result["period"] = {
        "start": "2026-12-22",
        "end": "2026-12-22",
        "start_at": "2026-12-22T00:00:00+00:00",
        "end_at": None,
        "cutoff": "2026-12-22T11:15:30.123456+00:00",
    }
    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")

    run_cli(monkeypatch, tmp_path, "--report", end_date=None)

    expected_period = (
        "2026-12-22 00:00 to 2026-12-22 11:15:30.123456 UTC (run-start cutoff)"
    )
    out = capsys.readouterr().out
    period_line = next(
        line for line in out.splitlines() if line.startswith("Report period: ")
    )
    assert period_line.split("Report period: ", 1)[1] == expected_period
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert f"Period:</strong> {expected_period}" in html_report
    assert header_generated_date(html_report) == "2026-12-22"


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

    kuper_cli.main()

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
    assert "Second redacted row" in html_report
    assert "Optional diff unavailable for this commit." in html_report
    assert "Coverage status:</strong> complete" in html_report
    assert "WARNING: Optional diff unavailable" in captured.err
    assert "***" in captured.err
    assert "Report generated:" in captured.out


def test_configured_credential_in_terminal_diagnostics_is_redacted_without_report(
    monkeypatch, tmp_path, capsys
):
    today = datetime.datetime.now(datetime.timezone.utc).date()
    today_text = today.isoformat()
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    excluded_path = f"skip/{SECRET}"
    gitlab.add_project(1, excluded_path)
    gitlab.add_project(2, "team/repo")
    gitlab.events.append(
        make_push_event(
            1, f"skip-{SECRET}", A, sha("1"), f"{today_text}T08:00:00Z", event_id=1
        )
    )
    commit = make_commit(
        sha("2"),
        message=f"Terminal {SECRET} row",
        web_url=(
            f"https://gitlab.example/team/repo/-/commit/{sha('2')}?token={SECRET}"
        ),
    )
    gitlab.events.append(
        make_push_event(
            2, f"main-{SECRET}", A, sha("2"), f"{today_text}T09:00:00Z", event_id=2
        )
    )
    gitlab.add_range(2, A, sha("2"), [commit])

    def fake_config(self, path=None):
        return {"token": SECRET, "excludes": [excluded_path], "author_emails": []}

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
        ],
    )

    kuper_cli.main()

    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err
    assert "skip/***" in captured.out
    assert "Terminal *** row" in captured.out
    assert "token=***" in captured.out
    assert "Report generated:" not in captured.out
    assert html_reports(tmp_path) == []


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


# --- Phase 8 convergence regressions (T020, T021) ---------------------------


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


def test_credential_overlapping_incomplete_status_preserves_coverage_decisions(
    monkeypatch, tmp_path, capsys
):
    token = "incomplete"
    gap = {
        "stage": "push evidence",
        "scope": "team/repo@main event 5",
        "reason": "unverified push range",
        "description": "Direct range lookup returned nothing.",
    }
    install_stub_with_token(
        monkeypatch, make_result([], status="incomplete", gaps=[gap]), token
    )

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    captured = capsys.readouterr()
    out = captured.out
    assert token not in out + captured.err
    assert "No qualifying commits found within the verified scope." not in out
    assert "GAP [push evidence] team/repo@main event 5: unverified push range" in out
    assert "Report generated:" in out
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert token not in html_report
    assert "No qualifying commits found within the verified scope." not in html_report
    assert "GAP [push evidence] team/repo@main event 5: unverified push range" in (
        html_report
    )
    assert "unverified push range" in html_report


def test_credential_overlapping_detail_states_preserves_detail_controls(
    monkeypatch, tmp_path, capsys
):
    token = "available"
    available_row = make_row(
        sha="1" * 40,
        short_sha="11111111",
        message="First detail row",
        diff="diff body line",
        detail="available",
    )
    unavailable_row = make_row(
        sha="2" * 40,
        short_sha="22222222",
        message="Second detail row",
        diff="",
        detail="unavailable",
    )
    install_stub_with_token(
        monkeypatch,
        make_result(
            [available_row, unavailable_row],
            status="complete",
            detail="unavailable",
        ),
        token,
    )

    run_cli(monkeypatch, tmp_path, "--report")

    captured = capsys.readouterr()
    assert token not in captured.out + captured.err
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert token not in html_report
    assert "Coverage status:</strong> complete" in html_report
    assert "Optional diff *** in details." in html_report
    assert "Optional diff un*** for this commit." in html_report
    assert "optional diffs un***" in html_report
    assert "First detail row" in html_report
    assert "Second detail row" in html_report
    assert "<details open" not in html_report
    assert html_report.count("diff body line") == 1
    start = html_report.index("<details")
    end = html_report.index("</details>")
    assert "diff body line" in html_report[start:end]


def test_unexpected_exception_after_config_redacts_interpreter_diagnostics(tmp_path):
    src = Path(__file__).resolve().parents[2] / "src"
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    script = f"""
import os, sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

TOKEN = os.environ["KUPER_TEST_TOKEN"]

class BoomService:
    def get_config(self, path=None):
        return {{"token": TOKEN, "excludes": [], "author_emails": []}}

    def create_transport(self, instance, token):
        raise RuntimeError("unexpected transport setup failure for " + token)

kuper_cli.KuperService = BoomService
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    "{today}",
    "--end-date",
    "{today}",
    "--report",
]
kuper_cli.main()
"""
    env = os.environ.copy()
    env["KUPER_TEST_TOKEN"] = SECRET
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode != 0
    assert SECRET not in combined
    assert "RuntimeError" in combined
    assert "unexpected transport setup failure for ***" in combined
    assert html_reports(tmp_path) == []


# --- Phase 9 convergence regressions (T022, T023) ---------------------------


def test_non_integer_system_exit_after_config_redacts_credential_message(tmp_path):
    src = Path(__file__).resolve().parents[2] / "src"
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    script = f"""
import os, sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

TOKEN = os.environ["KUPER_TEST_TOKEN"]

class StopService:
    def get_config(self, path=None):
        return {{"token": TOKEN, "excludes": [], "author_emails": []}}

    def create_transport(self, instance, token):
        raise SystemExit("Error: transport setup stopped with " + token)

kuper_cli.KuperService = StopService
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    "{today}",
    "--end-date",
    "{today}",
    "--report",
]
kuper_cli.main()
"""
    env = os.environ.copy()
    env["KUPER_TEST_TOKEN"] = SECRET
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert SECRET not in combined
    assert "Error: transport setup stopped with ***" in combined
    assert "Traceback" not in proc.stderr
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


def test_credential_overlapping_markup_or_notice_fails_without_writing_report(
    monkeypatch, tmp_path, capsys
):
    markup_tokens = ["div", "details", "class", "button"]
    notice_tokens = ["raport", "Niniejszy"]
    for token in markup_tokens + notice_tokens:
        install_stub_with_token(
            monkeypatch,
            make_result([make_row(message="Plain row", detail="not_requested")]),
            token,
        )
        with pytest.raises(SystemExit) as exc:
            run_cli(monkeypatch, tmp_path, "--report")
        assert exc.value.code != 0
        assert token not in str(exc.value)
        captured = capsys.readouterr()
        assert token not in captured.out + captured.err
        assert "Report generated:" not in captured.out
        assert html_reports(tmp_path) == []
        assert "conflicts with mandatory report content" in str(exc.value)


def test_nonconflicting_credential_preserves_html_markup_controls_and_notice(
    monkeypatch, tmp_path, capsys
):
    token = "token-not-in-static-report-content-987"
    row = make_row(
        message=f"Redacted subject {token}",
        diff=f"+redacted diff {token}",
        detail="available",
    )
    install_stub_with_token(
        monkeypatch,
        make_result([row], status="complete", detail="available"),
        token,
    )

    run_cli(monkeypatch, tmp_path, "--report")

    captured = capsys.readouterr()
    assert token not in captured.out + captured.err
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert token not in html_report
    assert header_after_title(html_report) == NOTICE_PL
    assert html_report.count("<details>") == 1
    assert html_report.count("</details>") == 1
    assert '<button id="expand-all"' in html_report
    assert '<button id="collapse-all"' in html_report
    assert "Redacted subject ***" in html_report
    assert "+redacted diff ***" in html_report
    assert html_report.count("Redacted subject ***") == 1
    assert html_report.count("<div") == html_report.count("</div>")


# --- Phase 10 convergence regression (T024) --------------------------------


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


# --- Local YAML configuration contract (real loader through the CLI) ---------

import json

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
    assert f"Scope:</strong> {expected_scope}" in html_report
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
    assert f"Scope:</strong> {expected_scope}" in html_report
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
    assert f"Scope:</strong> {scenario_scope(scope)}" in html_report
    assert "===> REPOSITORY: team/repo" in captured.out
    assert "Commit in team/repo" in html_report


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
    assert f"Scope:</strong> {expected_scope}" in html_report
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


def _assert_token_only_in_auth_header(gitlab, token):
    assert gitlab.calls
    for call in gitlab.calls:
        assert call["headers"] == {"PRIVATE-TOKEN": token}
        assert token not in call["url"]
        assert token not in str(call["params"])
        assert call["url"].startswith("https://gitlab.example/")
        assert call["timeout"] is not None
        assert call["allow_redirects"] is False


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


# --- Phase 7 convergence: credential collisions in startup and diagnostics ---


def _run_cli_script(script, cwd):
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize("token", ["YAML", "Error", "invalid"])
@pytest.mark.parametrize("bad_value", ["9" * 5000, "9999-99-99"])
def test_yaml_construction_failure_is_safe_in_real_cli(tmp_path, token, bad_value):
    (tmp_path / "config.yaml").write_text(
        f'token: "{token}"\nother: {bad_value}\n', encoding="utf-8"
    )
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli

def forbidden(*args, **kwargs):
    raise AssertionError('network must not be used')

cli.KuperService.create_transport = forbidden
sys.argv = ['kuper', '--instance', 'https://gitlab.example', '--start-date',
            {today!r}, '--end-date', {today!r}, '--report']
cli.main()
"""
    proc = _run_cli_script(script, tmp_path)
    output = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in output
    assert bad_value not in output
    assert "Traceback" not in output
    assert "network must not be used" not in output
    assert "Report generated:" not in output
    assert "config" in output or "document" in output or "file" in output
    assert {p.name for p in tmp_path.iterdir()} == {"config.yaml"}


def test_startup_banner_redacts_colliding_credential_in_subprocess(tmp_path):
    token = "KUPer"
    write_config_file(tmp_path / "config.yaml", token)
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)
kuper_cli.KuperService.get_gitlab_commits = lambda self, *args, **kwargs: {{
    "status": "complete",
    "commits": [],
    "gaps": [],
    "detail": "not_requested",
    "period": {{}},
    "scope": {{
        "instance": "https://gitlab.example",
        "account": "dev@example.com",
        "authors": ["dev@example.com"],
        "excludes": [],
        "projects": [],
        "pairs": [],
    }},
}}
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

    proc = _run_cli_script(script, tmp_path)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "*** :: run for your commmits :: (c) 2026" in proc.stdout
    assert "No qualifying commits found within the verified scope." in proc.stdout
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
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli


def _forbidden_transport(self, instance, token):
    raise AssertionError("transport must not be created before config validation")


kuper_cli.KuperService.create_transport = _forbidden_transport
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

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


# --- Phase 8 convergence: representation coverage and actionable collisions ---


@pytest.mark.parametrize(
    ("name", "token", "config_text", "fragments"),
    [
        (
            "flow_mapping_yaml_word",
            "YAML",
            '{token: "YAML", excludes: [repo\n',
            ("invalid", "config file"),
        ),
        (
            "quoted_key_invalid_word",
            "invalid",
            '"token": "invalid"\n: :\n',
            ("config file", "parsed"),
        ),
        (
            "flow_unterminated_config_word",
            "config",
            '{"token": "config\n',
            ("invalid", "document"),
        ),
        (
            "explicit_key_quoted",
            "YAML",
            '? token\n: "YAML"\nexcludes: [repo\n',
            ("invalid",),
        ),
    ],
)
def test_malformed_config_representations_redact_colliding_token_in_subprocess(
    tmp_path, name, token, config_text, fragments
):
    workdir = tmp_path / name
    workdir.mkdir()
    (workdir / "config.yaml").write_text(config_text, encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli


def _forbidden_transport(self, instance, token):
    raise AssertionError("transport must not be created before config validation")


kuper_cli.KuperService.create_transport = _forbidden_transport
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    for fragment in fragments:
        assert fragment in combined
    assert "Traceback" not in combined
    assert "AssertionError" not in combined
    assert "commmits" not in combined
    assert "Fetching commits" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize("token", ["list", "strings", "excludes", "Error"])
def test_invalid_excludes_colliding_token_keeps_actionable_diagnostic(tmp_path, token):
    workdir = tmp_path / f"collision-{token}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(
        f'token: "{token}"\nexcludes: repo-a\n', encoding="utf-8"
    )
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli


def _forbidden_transport(self, instance, token):
    raise AssertionError("transport must not be created before config validation")


kuper_cli.KuperService.create_transport = _forbidden_transport
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    assert "excludes" in combined or "exclusions" in combined
    assert "must be" in combined
    assert any(word in combined for word in ("list", "sequence", "array"))
    assert any(word in combined for word in ("strings", "text", "paths"))
    assert "Traceback" not in combined
    assert "AssertionError" not in combined
    assert "Fetching commits" not in combined
    assert html_reports(workdir) == []


# --- Phase 9 convergence: unextractable credentials and short collisions ---


@pytest.mark.parametrize(
    ("name", "token", "config_text", "fragments"),
    [
        (
            "scan_stops_before_escaped_key_config_word",
            "config",
            '@bad\n"tok\\u0065n": "config"\n',
            ("invalid", "document"),
        ),
        (
            "scan_stops_before_escaped_key_yaml_word",
            "YAML",
            '@bad\n"tok\\u0065n": "YAML"\n',
            ("invalid", "config file"),
        ),
        (
            "folded_escaped_key_unextractable_config_word",
            "config",
            '@bad\n"tok\\\n  en": "config"\n',
            ("invalid",),
        ),
        (
            "malformed_escaped_value_after_scan_stop",
            "config",
            'token: "conf\\u0069g"\n: :\n',
            ("invalid", "document"),
        ),
    ],
)
def test_malformed_config_unextractable_escaped_credential_redacts_token(
    tmp_path, name, token, config_text, fragments
):
    workdir = tmp_path / name
    workdir.mkdir()
    (workdir / "config.yaml").write_text(config_text, encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli


def _forbidden_transport(self, instance, token):
    raise AssertionError("transport must not be created before config validation")


kuper_cli.KuperService.create_transport = _forbidden_transport
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    for fragment in fragments:
        assert fragment in combined
    assert "Traceback" not in combined
    assert "AssertionError" not in combined
    assert "commmits" not in combined
    assert "Fetching commits" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize("token", ["e", "be"])
def test_short_colliding_token_keeps_actionable_excludes_diagnostic(tmp_path, token):
    workdir = tmp_path / f"short-collision-{len(token)}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(
        f'token: "{token}"\nexcludes: repo-a\n', encoding="utf-8"
    )
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli


def _forbidden_transport(self, instance, token):
    raise AssertionError("transport must not be created before config validation")


kuper_cli.KuperService.create_transport = _forbidden_transport
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    # Non-colliding wording keeps the field and type requirement without
    # starring the message or echoing the short credential.
    assert "***" not in combined
    assert "hold" in combined
    assert any(word in combined for word in ("list", "sequence", "array"))
    assert any(word in combined for word in ("strings", "text", "paths"))
    assert any(word in combined for word in ("excludes", "exclusions", "omit", "skip"))
    assert "repo-a" not in combined
    assert "Traceback" not in combined
    assert "AssertionError" not in combined
    assert "commmits" not in combined
    assert "Fetching commits" not in combined
    assert html_reports(workdir) == []


# --- Phase 10 convergence: protect every accepted nonblank credential ---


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


@pytest.mark.parametrize("token", ["ab", "e"])
def test_short_credential_redacted_from_startup_and_terminal_output(tmp_path, token):
    workdir = tmp_path / f"terminal-replay-{len(token)}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    result = _short_token_result(token, "https://gitlab.example")
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)
kuper_cli.KuperService.get_gitlab_commits = lambda self, *args, **kwargs: {result!r}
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

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "***" in combined
    assert "commmits" in combined
    assert "(c) 2026" in proc.stdout
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize("token", ["ab", "e"])
def test_short_credential_redacted_from_service_error_output(tmp_path, token):
    workdir = tmp_path / f"service-error-replay-{len(token)}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)


def _fail(self, *args, **kwargs):
    raise kuper_cli.KuperAPIError("service failure replay " + {token!r})


kuper_cli.KuperService.get_gitlab_commits = _fail
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    assert "Traceback" not in combined
    assert "Report generated:" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize(
    ("token", "fragments"),
    [
        ("e", ("artifact", "compulsory")),
        ("di", ("credential", "mandatory")),
    ],
)
def test_short_credential_report_conflict_fails_safely(tmp_path, token, fragments):
    workdir = tmp_path / f"report-conflict-{len(token)}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    result = _short_token_result(token, "https://gitlab.example")
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)
kuper_cli.KuperService.get_gitlab_commits = lambda self, *args, **kwargs: {result!r}
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    for fragment in fragments:
        assert fragment in combined
    assert "Traceback" not in combined
    assert "Report generated:" not in combined
    assert html_reports(workdir) == []


def test_short_token_report_written_safely_in_subprocess(tmp_path):
    token = "ab"
    workdir = tmp_path / "report-ok"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    result = _short_token_result(token, "https://gitlab.example")
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)
kuper_cli.KuperService.get_gitlab_commits = lambda self, *args, **kwargs: {result!r}
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "Report generated:" in combined
    assert "Traceback" not in combined
    reports = html_reports(workdir)
    assert len(reports) == 1
    report_text = reports[0].read_text(encoding="utf-8")
    assert token not in report_text
    assert "***" in report_text


def test_report_writer_protects_short_credentials_and_fails_on_conflict(
    tmp_path, monkeypatch
):
    output = KuperOutput()
    commit = {
        "repo_name": "team/ab-repo",
        "url": "https://gitlab.example/ab/commit/1",
        "message": "shipped ab marker",
        "diff": "+diff ab line",
        "short_sha": "abc12345",
        "branch": "ab-branch",
        "date": "2026-12-22 08:00",
        "detail": "available",
    }

    okdir = tmp_path / "ok"
    okdir.mkdir()
    monkeypatch.chdir(okdir)
    generated = output.generate_report(
        [commit], "Report ab title", "ok.html", secret="ab"
    )
    report_text = generated.read_text(encoding="utf-8")
    assert "ab" not in report_text
    assert "***" in report_text

    monkeypatch.chdir(tmp_path)
    with pytest.raises(KuperReportError) as exc:
        output.generate_report([commit], "Title", "conflict.html", secret="di")
    message = str(exc.value)
    assert "di" not in message
    assert "report" in message or "output" in message
    assert "credential" in message
    assert not (tmp_path / "conflict.html").exists()
    assert list(tmp_path.glob("*.tmp")) == []


# --- Phase 11 convergence: credentials overlapping the redaction marker ---


@pytest.mark.parametrize("token", ["*", "**", "***", "*a*"])
def test_marker_overlapping_token_config_diagnostic_avoids_token(tmp_path, token):
    workdir = tmp_path / f"marker-diag-{token.count('*')}-{len(token)}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(
        f'token: "{token}"\nexcludes: repo-a\n', encoding="utf-8"
    )
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli


def _forbidden_transport(self, instance, token):
    raise AssertionError("transport must not be created before config validation")


kuper_cli.KuperService.create_transport = _forbidden_transport
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    assert "*" not in combined
    assert "excludes" in combined or "exclusions" in combined
    assert "must be" in combined
    assert any(word in combined for word in ("list", "sequence", "array"))
    assert any(word in combined for word in ("strings", "text", "paths"))
    assert "repo-a" not in combined
    assert "Traceback" not in combined
    assert "AssertionError" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize("token", ["*", "**", "***", "****"])
def test_marker_overlapping_token_redacted_from_terminal_output(tmp_path, token):
    workdir = tmp_path / f"marker-terminal-{token.count('*')}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    result = _short_token_result(token, "https://gitlab.example")
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)
kuper_cli.KuperService.get_gitlab_commits = lambda self, *args, **kwargs: {result!r}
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

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "*" not in combined
    assert "[REDACTED]" in combined
    assert "commmits" in combined
    assert "(c) 2026" in proc.stdout
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize("token", ["*", "***", "*a*"])
def test_marker_overlapping_token_redacted_from_service_error(tmp_path, token):
    workdir = tmp_path / f"marker-service-{token.count('*')}-{len(token)}"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)


def _fail(self, *args, **kwargs):
    raise kuper_cli.KuperAPIError("service failure replay " + {token!r})


kuper_cli.KuperService.get_gitlab_commits = _fail
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    assert "*" not in combined
    assert "Report generated:" not in combined
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


def test_marker_overlapping_token_report_written_safely_in_subprocess(tmp_path):
    token = "***"
    workdir = tmp_path / "marker-report-ok"
    workdir.mkdir()
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    result = _short_token_result(token, "https://gitlab.example")
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

kuper_cli.KuperService.create_transport = lambda self, instance, token: object()
kuper_cli.KuperService.get_current_user = (
    lambda self, instance, token, transport=None: {{
        "email": "dev@example.com",
        "username": "devuser",
    }}
)
kuper_cli.KuperService.get_gitlab_commits = lambda self, *args, **kwargs: {result!r}
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "*" not in combined
    assert "[REDACTED]" in combined
    assert "Report generated:" in combined
    assert "Traceback" not in combined
    reports = html_reports(workdir)
    assert len(reports) == 1
    report_text = reports[0].read_text(encoding="utf-8")
    assert token not in report_text
    assert "*" not in report_text
    assert "[REDACTED]" in report_text


@pytest.mark.parametrize("secret", ["*", "**", "***", "*a*"])
def test_report_writer_protects_marker_overlapping_credentials(
    tmp_path, monkeypatch, secret
):
    output = KuperOutput()
    commit = {
        "repo_name": f"team/{secret}-repo",
        "url": f"https://gitlab.example/{secret}/commit/1",
        "message": f"shipped {secret} marker",
        "diff": f"+diff {secret} line",
        "short_sha": "abc12345",
        "branch": f"{secret}-branch",
        "date": "2026-12-22 08:00",
        "detail": "available",
    }
    okdir = tmp_path / "ok"
    okdir.mkdir()
    monkeypatch.chdir(okdir)
    generated = output.generate_report(
        [commit], f"Report {secret} title", "ok.html", secret=secret
    )
    report_text = generated.read_text(encoding="utf-8")
    assert secret not in report_text
    assert "*" not in report_text
    assert "[REDACTED]" in report_text


@pytest.mark.parametrize("secret", ["*", "***", "*a*"])
def test_report_writer_marker_overlap_conflict_fails_safely(
    tmp_path, monkeypatch, secret
):
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "template.html").write_text(
        "<html><body><p>"
        + secret
        + "</p>{{ report_title }}{{ commits }}</body></html>",
        encoding="utf-8",
    )
    (templates / "commit_template.html").write_text(
        "<article>{{ sha }}</article>", encoding="utf-8"
    )
    output = KuperOutput(template_dir=templates)
    monkeypatch.chdir(tmp_path)
    filename = f"conflict-{len(secret)}.html"
    with pytest.raises(KuperReportError) as exc:
        output.generate_report([], "Title", filename, secret=secret)
    message = str(exc.value)
    assert secret not in message
    assert "*" not in message
    assert "credential" in message
    assert not (tmp_path / filename).exists()
    assert list(tmp_path.glob("*.tmp")) == []


# --- Phase 12 convergence: split credentials across adjacent stream writes ---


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


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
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


def test_split_credential_redacted_across_stdout_then_stderr_writes(tmp_path):
    workdir = tmp_path / "split-out-err"
    workdir.mkdir()
    token = "split-credential-9002"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stdout.write("out-before " + {token[:7]!r})',
        "sys.stdout.flush()",
        f'sys.stderr.write({token[7:]!r} + " err-after\\n")',
        "sys.stderr.flush()",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in proc.stdout
    assert token not in proc.stderr
    assert token not in combined
    assert "out-before " in proc.stdout
    assert "err-after" in proc.stderr
    assert "***" in combined
    assert "commmits" in proc.stdout
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


def test_split_credential_redacted_across_stderr_then_stdout_writes(tmp_path):
    workdir = tmp_path / "split-err-out"
    workdir.mkdir()
    token = "split-credential-9003"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stderr.write("err-before " + {token[:7]!r})',
        "sys.stderr.flush()",
        f'sys.stdout.write({token[7:]!r} + " out-after\\n")',
        "sys.stdout.flush()",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in proc.stdout
    assert token not in proc.stderr
    assert token not in combined
    assert "err-before " in proc.stderr
    assert "out-after" in proc.stdout
    assert "***" in combined
    assert "commmits" in proc.stdout
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


def test_split_credential_redacted_across_service_error_exception(tmp_path):
    workdir = tmp_path / "split-error"
    workdir.mkdir()
    token = "split-credential-9004"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stdout.write("before-exc " + {token[:7]!r})',
        "sys.stdout.flush()",
        f'raise kuper_cli.KuperAPIError("failure " + {token[7:]!r})',
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in proc.stdout
    assert token not in proc.stderr
    assert token not in combined
    assert "before-exc " in proc.stdout
    assert token[:7] in proc.stdout
    assert "failure" in proc.stderr
    assert token[7:] in proc.stderr
    assert "***" not in combined
    assert "Traceback" not in combined
    assert "Report generated:" not in combined
    assert html_reports(workdir) == []


def test_split_credential_redacted_across_unexpected_exception_traceback(
    tmp_path,
):
    workdir = tmp_path / "split-traceback"
    workdir.mkdir()
    token = "split-credential-9005"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stderr.write("before-tb " + {token[:7]!r})',
        "sys.stderr.flush()",
        f'raise RuntimeError({token[7:]!r} + " boom")',
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in proc.stdout
    assert token not in proc.stderr
    assert token not in combined
    assert "before-tb " in proc.stderr
    assert "Traceback (most recent call last)" in proc.stderr
    assert "boom" in proc.stderr
    assert "Report generated:" not in combined
    assert html_reports(workdir) == []


def test_split_credential_redacted_across_stream_shutdown(tmp_path):
    workdir = tmp_path / "split-shutdown"
    workdir.mkdir()
    token = "split-credential-9006"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stdout.write("before-shutdown " + {token[:7]!r})',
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
    assert "before-shutdown " in proc.stdout
    assert token[:7] in proc.stdout
    assert "***" not in combined
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


# --- Phase 13 convergence: routing and unmatched suffix finalization ---


def test_unmatched_prefix_stays_on_stdout_when_stderr_writes(tmp_path):
    workdir = tmp_path / "route-stdout-prefix"
    workdir.mkdir()
    token = "route-credential-9011"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stdout.write("stdout-before " + {token[:7]!r})',
        "sys.stdout.flush()",
        'sys.stderr.write("stderr-safe\\n")',
        "sys.stderr.flush()",
        "raise SystemExit(0)",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "stdout-before " + token[:7] in proc.stdout
    assert "stderr-safe" in proc.stderr
    assert "stderr-safe" not in proc.stdout
    assert token[:7] not in proc.stderr
    assert "***" not in combined
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


def test_unmatched_prefix_stays_on_stderr_when_stdout_writes(tmp_path):
    workdir = tmp_path / "route-stderr-prefix"
    workdir.mkdir()
    token = "route-credential-9012"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stderr.write("stderr-before " + {token[:7]!r})',
        "sys.stderr.flush()",
        'sys.stdout.write("stdout-safe\\n")',
        "sys.stdout.flush()",
        "raise SystemExit(0)",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "stderr-before " + token[:7] in proc.stderr
    assert "stdout-safe" in proc.stdout
    assert "stdout-safe" not in proc.stderr
    assert token[:7] not in proc.stdout
    assert "***" not in combined
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_unmatched_credential_suffix_finalizes_on_original_stream(tmp_path, stream):
    workdir = tmp_path / f"unmatched-final-{stream}"
    workdir.mkdir()
    token = "unmatched-credential-9013"
    (workdir / "config.yaml").write_text(f'token: "{token}"\n', encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.{stream}.write("unmatched-before " + {token[:9]!r})',
        f"sys.{stream}.flush()",
        "raise SystemExit(0)",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    captured = proc.stdout if stream == "stdout" else proc.stderr
    other = proc.stderr if stream == "stdout" else proc.stdout
    assert proc.returncode == 0
    assert token not in proc.stdout
    assert token not in proc.stderr
    assert token not in proc.stdout + proc.stderr
    assert "unmatched-before " + token[:9] in captured
    assert token[:9] not in other
    assert "***" not in proc.stdout + proc.stderr
    assert "Traceback" not in proc.stdout + proc.stderr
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


# --- 004 regression coverage: CLI boundary R6 continuation and scope --------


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


# --- 004 regression coverage: E1/E6 CLI read-stage routing and output -------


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


def test_cli_optional_nonterminal_decode_failure_allows_later_verified_details(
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
            make_commit(first_sha, message="Optional failure commit"),
            make_commit(second_sha, message="Optional success commit"),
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

    invoke_config_cli(monkeypatch, "--report")

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "Coverage status: complete" in combined
    assert "GAP [" not in combined
    assert "WARNING: Optional diff unavailable" in captured.err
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
    assert "Coverage status:</strong> complete" in html_report
    assert "GAP [" not in html_report
    assert "Optional failure commit" in html_report
    assert "Optional success commit" in html_report
    assert "Optional diff unavailable for this commit." in html_report
    assert "+second-detail" in html_report
    assert "optional diffs unavailable" in html_report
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


# --- 004 regression coverage: T3/T4 terminal throttling through the CLI -----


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


# --- 004 convergence T030: malformed-field CLI output omits untrusted iid ---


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


# --- 004 convergence T034: overflowing Activity timestamp CLI output --------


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


# --- 005 redaction contract: subprocess stream, exit and writelines boundaries ---


def test_redaction_contract_subprocess_text_system_exit_redacted_once(tmp_path):
    workdir = tmp_path / "contract-text-exit"
    workdir.mkdir()
    token = "exit-contract-1101"
    write_config_file(workdir / "config.yaml", token)
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli as kuper_cli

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
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""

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


def test_redaction_contract_subprocess_alternating_multichunk_split(tmp_path):
    workdir = tmp_path / "contract-multichunk"
    workdir.mkdir()
    token = "contract-multi-1102"
    write_config_file(workdir / "config.yaml", token)
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stdout.write("out-first " + {token[:4]!r})',
        "sys.stdout.flush()",
        f"sys.stderr.write({token[4:8]!r})",
        "sys.stderr.flush()",
        f'sys.stdout.write({token[8:]!r} + " out-last\\n")',
        "sys.stdout.flush()",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in proc.stdout
    assert token not in proc.stderr
    assert token not in combined
    assert "out-first " in proc.stdout
    assert "***" in proc.stdout
    assert "out-last" in proc.stdout
    assert token[4:8] in proc.stderr
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


def test_redaction_contract_subprocess_prefix_other_channel_and_completion(tmp_path):
    workdir = tmp_path / "contract-prefix-route"
    workdir.mkdir()
    token = "route-contract-1103"
    write_config_file(workdir / "config.yaml", token)
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stdout.write("out-before " + {token[:6]!r})',
        "sys.stdout.flush()",
        'sys.stderr.write("stderr-safe\\n")',
        "sys.stderr.flush()",
        f'sys.stdout.write({token[6:]!r} + " out-after\\n")',
        "sys.stdout.flush()",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "out-before route-" in proc.stdout
    assert "***" in proc.stdout
    assert "out-after" in proc.stdout
    assert "stderr-safe" in proc.stderr
    assert "stderr-safe" not in proc.stdout
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


def test_redaction_contract_subprocess_writelines_and_flush_split(tmp_path):
    workdir = tmp_path / "contract-writelines"
    workdir.mkdir()
    token = "lines-contract-1104"
    write_config_file(workdir / "config.yaml", token)
    src = Path(__file__).resolve().parents[2] / "src"
    lines = [
        f'sys.stdout.write("pre " + {token[:5]!r})',
        "sys.stdout.flush()",
        f"sys.stdout.writelines([{token[5:10]!r}, '', {token[10:]!r} + ' post\\n'])",
        "sys.stdout.flush()",
    ]
    script = _split_write_script(src, _today_text(), lines, _complete_empty_result())

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "pre " + token[:5] in proc.stdout
    assert "post" in proc.stdout
    assert "***" in proc.stdout
    assert "Traceback" not in combined
    assert html_reports(workdir) == []


# --- 005 redaction contract: rejected configuration diagnostics ---------------


def _rejected_config_script(src, today, extra=""):
    return f"""
import sys
sys.path.insert(0, {str(src)!r})
{extra}
from kuper import cli as kuper_cli


def _forbidden_transport(self, instance, token):
    raise AssertionError("transport must not be created before config validation")


kuper_cli.KuperService.create_transport = _forbidden_transport
sys.argv = [
    "kuper",
    "--instance",
    "https://gitlab.example",
    "--start-date",
    {today!r},
    "--end-date",
    {today!r},
    "--report",
]
kuper_cli.main()
"""


@pytest.mark.parametrize(
    ("name", "contents", "absent", "fragments"),
    [
        (
            "plain_malformed_after",
            'token: "literal-secret-1901"\n@bad\n',
            ("literal-secret-1901", "@bad"),
            ("invalid", "YAML"),
        ),
        (
            "single_quoted_doubled",
            "'token': 's3cr''et-1902'\nexcludes: [repo\n",
            ("s3cr''et-1902", "s3cr'et-1902", "repo"),
            ("invalid", "config"),
        ),
        (
            "escaped_double_key_value",
            '"tok\\u0065n": "escaped\\u002dsecret-1903"\n: :\n',
            ("escaped\\u002dsecret-1903", "escaped-secret-1903"),
            ("invalid",),
        ),
        (
            "literal_block",
            "token: |\n  block line one 1904\n  block line two 1904\n: :\n",
            ("block line one 1904", "block line two 1904"),
            ("invalid",),
        ),
        (
            "folded_block",
            "token: >\n  folded part one 1905\n  folded part two 1905\n@bad\n",
            ("folded part one 1905", "folded part two 1905"),
            ("invalid",),
        ),
        (
            "explicit_anchor_flow",
            '? token\n: &a "explicit-secret-1906"\nflow: {token: *a, bad: [}\n',
            ("explicit-secret-1906",),
            ("YAML",),
        ),
        (
            "duplicate_keys",
            'token: "dup-secret-1907"\ntoken: "dup-secret-1907"\n: :\n',
            ("dup-secret-1907",),
            ("invalid",),
        ),
        (
            "missing_token",
            "excludes: []\n",
            (),
            ("token", "not found"),
        ),
        (
            "blank_token",
            'token: "   "\n',
            (),
            ("non-empty string",),
        ),
        (
            "non_text_token",
            "token: 12345\n",
            ("12345",),
            ("non-empty string",),
        ),
        (
            "valid_token_invalid_excludes",
            'token: "valid-token-1908"\nexcludes: repo-a\n',
            ("valid-token-1908", "repo-a"),
            ("excludes", "must be"),
        ),
        (
            "valid_token_invalid_alias",
            'token: "valid-token-1909"\nauthor_emails: dev@example.com\n',
            ("valid-token-1909", "dev@example.com"),
            ("author_emails", "must be"),
        ),
        (
            "wording_collision",
            'token: "Error"\nexcludes: repo-a\n',
            ("Error", "repo-a"),
            ("must be", "list"),
        ),
    ],
)
def test_redaction_contract_subprocess_rejected_config_is_safe(
    tmp_path, name, contents, absent, fragments
):
    workdir = tmp_path / name
    workdir.mkdir()
    (workdir / "config.yaml").write_text(contents, encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"

    proc = _run_cli_script(_rejected_config_script(src, _today_text()), workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    for value in absent:
        assert value not in combined
    for fragment in fragments:
        assert fragment in combined
    assert "Traceback" not in combined
    assert "AssertionError" not in combined
    assert "Fetching commits" not in combined
    assert "commmits" not in combined
    assert "Report generated:" not in combined
    assert html_reports(workdir) == []
    assert list(workdir.glob("*.tmp")) == []


def test_redaction_contract_subprocess_config_suppression_keeps_exit_one(tmp_path):
    workdir = tmp_path / "config-suppressed"
    workdir.mkdir()
    token = "suppressed-config-1910"
    (workdir / "config.yaml").write_text(
        f'token: "{token}"\nexcludes: repo-a\n', encoding="utf-8"
    )
    src = Path(__file__).resolve().parents[2] / "src"
    extra = (
        "from kuper import gitlab_activity\n"
        "gitlab_activity._safe_config_message = "
        "lambda *args, **kwargs: None\n"
    )
    script = _rejected_config_script(src, _today_text(), extra=extra)

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    assert "repo-a" not in combined
    assert "Traceback" not in combined
    assert "AssertionError" not in combined
    assert "Report generated:" not in combined
    assert html_reports(workdir) == []
    assert list(workdir.glob("*.tmp")) == []


# --- 005 redaction contract: report notice and refusal boundaries -------------


@pytest.mark.parametrize(
    ("name", "result", "expected_rc", "expected_status"),
    [
        (
            "verified_match",
            make_result([make_row(message="Verified report row")]),
            0,
            "complete",
        ),
        ("verified_zero", make_result([]), 0, "complete"),
        (
            "incomplete",
            make_result(
                [],
                status="incomplete",
                gaps=[
                    {
                        "stage": "push evidence",
                        "scope": "team/repo@main event 1",
                        "reason": "unverified push range",
                        "description": "Direct range lookup returned nothing.",
                    }
                ],
            ),
            1,
            "incomplete",
        ),
    ],
)
def test_redaction_contract_subprocess_report_notice_and_outcome(
    tmp_path, name, result, expected_rc, expected_status
):
    workdir = tmp_path / name
    workdir.mkdir()
    token = "report-token-2501"
    write_config_file(workdir / "config.yaml", token)
    src = Path(__file__).resolve().parents[2] / "src"
    script = _split_write_script(src, _today_text(), ["pass"], result)
    script = script.replace(
        "kuper_cli.main()", 'sys.argv.append("--report")\nkuper_cli.main()'
    )

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == expected_rc
    assert token not in combined
    reports = html_reports(workdir)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert token not in html_report
    assert header_after_title(html_report) == NOTICE_PL
    assert html_report.count(NOTICE_PL) == 1
    summary_marker = html_report.index('class="report-summary')
    assert html_report.index(NOTICE_PL) < summary_marker
    assert "<details open" not in html_report
    assert "<details>" not in html_report[:summary_marker]
    assert html_report.count("praca twórcza") == NOTICE_PL.count("praca twórcza")
    assert "creative work" not in html_report.lower()
    assert f"Coverage status:</strong> {expected_status}" in html_report
    if expected_status == "incomplete":
        assert "GAP [push evidence] team/repo@main event 1" in html_report
    else:
        assert "GAP [" not in html_report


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


def test_redaction_contract_subprocess_rendered_refusal_preserves_destination(
    tmp_path,
):
    workdir = tmp_path / "rendered-refusal"
    workdir.mkdir()
    templates = workdir / "templates"
    templates.mkdir()
    (templates / "template.html").write_text(
        "<html><body><h1>{{ report_title }}</h1>" "<p>&#115;ecret</p></body></html>",
        encoding="utf-8",
    )
    (templates / "commit_template.html").write_text(
        "<article>{{ sha }}</article>", encoding="utf-8"
    )
    destination = workdir / "report.html"
    destination.write_text("PRE-EXISTING", encoding="utf-8")
    template_before = (templates / "template.html").read_text(encoding="utf-8")
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(src)!r})
from kuper.gitlab_activity import KuperOutput, KuperReportError

output = KuperOutput(template_dir=Path({str(templates)!r}))
try:
    output.generate_report([], "Title", {str(destination)!r}, secret="secret")
except KuperReportError as error:
    print("REFUSED:" + str(error))
    sys.exit(3)
print("WROTE")
"""

    proc = _run_cli_script(script, workdir)

    combined = proc.stdout + proc.stderr
    assert proc.returncode == 3
    assert "secret" not in combined
    assert "REFUSED:" in proc.stdout
    assert "WROTE" not in combined
    assert destination.read_text(encoding="utf-8") == "PRE-EXISTING"
    assert (templates / "template.html").read_text(encoding="utf-8") == template_before
    assert list(workdir.glob("*.tmp")) == []
    assert list(workdir.glob(".*.tmp")) == []


@pytest.mark.parametrize("scenario", ["network", "json", "pagination"])
def test_t033_transport_traceback_suppresses_raw_cause(tmp_path, scenario):
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
import requests
from kuper.gitlab_transport import GitLabTransport
TOKEN = 'synthetic-t033-secret'
class Response:
    status_code = 200
    headers = {{}}
    links = {{'next': {{'url': 'http://[' + TOKEN}}}}
    def json(self):
        if {scenario!r} == 'json':
            raise ValueError(TOKEN)
        return []
class Client:
    def get(self, *args, **kwargs):
        if {scenario!r} == 'network':
            raise requests.exceptions.ConnectionError(TOKEN)
        return Response()
t = GitLabTransport('https://gitlab.example', TOKEN, http_client=Client())
if {scenario!r} == 'pagination':
    t.get_paginated('/items', context='items')
else:
    t.get_json('/items', context='items')
"""
    proc = _run_cli_script(script, tmp_path)
    assert proc.returncode != 0
    assert "synthetic-t033-secret" not in proc.stdout + proc.stderr
    assert "GitLab" in proc.stderr


@pytest.mark.parametrize("token", ["project", "GitLabTransportError", "Traceback", "e"])
def test_t034_guarded_transport_traceback_is_safe_for_complete_stderr(tmp_path, token):
    src = Path(__file__).resolve().parents[2] / "src"
    script = tmp_path / "caller.py"
    script.write_text(
        "import os, sys\n"
        f"sys.path.insert(0, {str(src)!r})\n"
        "from kuper.gitlab_transport import GitLabTransport\n"
        "class Client:\n"
        "    def get(self, *args, **kwargs):\n"
        "        import requests\n"
        "        raise requests.ConnectionError(os.environ['DUMMY_SECRET'])\n"
        "t = GitLabTransport('https://gitlab.example', os.environ['DUMMY_SECRET'], http_client=Client())\n"
        "with t.protected_tracebacks():\n"
        "    t.get_json('/items', context='project')\n",
        encoding="utf-8",
    )
    env = dict(os.environ, DUMMY_SECRET=token)
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 1
    assert token not in proc.stdout + proc.stderr
    assert "Traceback (most recent call last)" not in proc.stderr
    assert len(proc.stderr.splitlines()) == 1
    assert proc.stderr


@pytest.mark.parametrize(
    "token", ["RecursionError", "maximum recursion depth exceeded", "Error"]
)
def test_t036_yaml_recursion_failure_is_safe_in_real_cli(tmp_path, token):
    nested = "[" * 5000 + "]" * 5000
    (tmp_path / "config.yaml").write_text(
        f'token: "{token}"\ndeep: {nested}\n', encoding="utf-8"
    )
    today = _today_text()
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli

def forbidden(*args, **kwargs):
    raise AssertionError('network must not be used')

cli.KuperService.create_transport = forbidden
sys.argv = ['kuper', '--instance', 'https://gitlab.example', '--start-date',
            {today!r}, '--end-date', {today!r}, '--report']
cli.main()
"""
    proc = _run_cli_script(script, tmp_path)
    output = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in output
    assert "RecursionError" not in output
    assert "maximum recursion depth" not in output
    assert "Traceback" not in output
    assert "network must not be used" not in output
    assert "Report generated:" not in output
    assert "config" in output or "document" in output or "file" in output
    assert {p.name for p in tmp_path.iterdir()} == {"config.yaml"}


@pytest.mark.parametrize(
    "token",
    [")\n", "http)\n", "upstream failed (failure kind: http)\n"],
)
def test_t037_guard_rejects_boundary_token_in_stderr_payload(tmp_path, token):
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import os, sys
sys.path.insert(0, {str(src)!r})
import requests
from kuper.gitlab_transport import GitLabTransport

TOKEN = os.environ['DUMMY_SECRET']

class Client:
    def get(self, *args, **kwargs):
        raise requests.ConnectionError('upstream failed')

t = GitLabTransport('https://gitlab.example', TOKEN, http_client=Client())
with t.protected_tracebacks():
    t.get_json('/items', context='project')
"""
    env = dict(os.environ, DUMMY_SECRET=token)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1
    assert token not in combined
    assert "Traceback (most recent call last)" not in proc.stderr
    assert proc.stderr
    assert "Connection failed" in proc.stderr


def test_t037_guard_rejects_boundary_token_across_emissions(tmp_path):
    token = "http)\nGitLabTransportError"
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import os, sys
sys.path.insert(0, {str(src)!r})
import requests
from kuper.gitlab_transport import GitLabTransport

TOKEN = os.environ['DUMMY_SECRET']

class Client:
    def get(self, *args, **kwargs):
        raise requests.ConnectionError('upstream failed')

t = GitLabTransport('https://gitlab.example', TOKEN, http_client=Client())
for _ in range(2):
    try:
        with t.protected_tracebacks():
            t.get_json('/items', context='project')
    except SystemExit:
        pass
"""
    env = dict(os.environ, DUMMY_SECRET=token)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "http)\nGitLabTransportError" not in proc.stderr
    assert "Could not fetch" in proc.stderr
    assert "Connection failed" in proc.stderr


def test_t037_guard_withholds_when_no_safe_payload_remains(tmp_path):
    token = ")\n"
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import os, sys
sys.path.insert(0, {str(src)!r})
import requests
from kuper import gitlab_transport
from kuper.gitlab_transport import GitLabTransport

gitlab_transport._KIND_FALLBACK_WORDINGS = {{}}
TOKEN = os.environ['DUMMY_SECRET']

class Client:
    def get(self, *args, **kwargs):
        raise requests.ConnectionError('upstream failed')

t = GitLabTransport('https://gitlab.example', TOKEN, http_client=Client())
with t.protected_tracebacks():
    t.get_json('/items', context='project')
"""
    env = dict(os.environ, DUMMY_SECRET=token)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 1
    assert token not in proc.stdout + proc.stderr
    assert proc.stderr == ""


def test_t038_marker_boundary_split_keeps_trailing_text_on_its_channel(tmp_path):
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import sys
sys.path.insert(0, {str(src)!r})
from kuper import cli

with cli._redacted_streams("*["):
    sys.stdout.write("*")
    sys.stdout.flush()
    sys.stdout.write("*[x")
    sys.stderr.write("*")
    sys.stderr.flush()
    sys.stderr.write("*[y")
"""
    proc = _run_cli_script(script, tmp_path)

    assert proc.returncode == 0
    assert proc.stdout == "*REDACTEDx"
    assert proc.stderr == "*REDACTEDy"
    assert "*[" not in proc.stdout
    assert "*[" not in proc.stderr


@pytest.mark.parametrize("scenario", ["client", "decoder"])
@pytest.mark.parametrize("token", ["synthetic-t040-secret", "RuntimeError", "e"])
def test_t040_guard_reports_unexpected_exceptions_safely(tmp_path, scenario, token):
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import os, sys
sys.path.insert(0, {str(src)!r})
from kuper.gitlab_transport import GitLabTransport

TOKEN = os.environ['DUMMY_SECRET']

class Response:
    status_code = 200
    headers = {{}}
    links = {{}}
    def json(self):
        raise RuntimeError('unexpected decoder failure ' + TOKEN)

class Client:
    def get(self, *args, **kwargs):
        if {scenario!r} == 'client':
            raise RuntimeError('unexpected client failure ' + TOKEN)
        return Response()

t = GitLabTransport('https://gitlab.example', TOKEN, http_client=Client())
with t.protected_tracebacks():
    t.get_json('/items', context='project')
"""
    env = dict(os.environ, DUMMY_SECRET=token)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 1
    assert token not in proc.stdout + proc.stderr
    assert "Traceback (most recent call last)" not in proc.stderr
    assert proc.stderr


def test_t041_guard_shares_emission_context_across_transports(tmp_path):
    token = "http)\nGitLabTransportError"
    src = Path(__file__).resolve().parents[2] / "src"
    script = f"""
import os, sys
sys.path.insert(0, {str(src)!r})
import requests
from kuper.gitlab_transport import GitLabTransport

TOKEN = os.environ['DUMMY_SECRET']

class Client:
    def get(self, *args, **kwargs):
        raise requests.ConnectionError('upstream failed')

t1 = GitLabTransport('https://gitlab.example', TOKEN, http_client=Client())
t2 = GitLabTransport('https://gitlab.example', TOKEN, http_client=Client())
for transport in (t1, t2):
    try:
        with transport.protected_tracebacks():
            transport.get_json('/items', context='project')
    except SystemExit:
        pass
"""
    env = dict(os.environ, DUMMY_SECRET=token)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert token not in combined
    assert "http)\nGitLabTransportError" not in proc.stderr
    assert "Could not fetch" in proc.stderr
    assert "Connection failed" in proc.stderr
