"""Offline E2E reporting, CLI/HTML output and full-pipeline contracts."""

import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import (
    NOTICE_PL,
    ROW_URL,
    SECRET,
    A,
    fixed_generation,
    header_after_title,
    header_generated_date,
    html_reports,
    install_stub,
    make_result,
    make_row,
    run_cli,
    sha,
)
from support import (
    DecodeErrorResponse,
    FakeClock,
    FakeGitLab,
    FakeResponse,
    make_commit,
    make_push_event,
    run_collect,
)

from kuper import cli as kuper_cli
from kuper.gitlab_activity import (
    KuperAPIError,
    KuperOutput,
    KuperReportError,
    KuperService,
)
from kuper.gitlab_transport import GitLabTransport, GitLabTransportError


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


# --- 007 verify branch-creation pushes: CLI/HTML disclosure parity ----------


def test_cli_and_html_disclose_failed_creation_scope_without_verified_zero(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            sha("1"),
            "2026-12-22T08:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "push evidence"
        and gap["scope"] == "team/repo@feature/new event 5"
        and gap["reason"] == "unverified branch creation"
        for gap in result["gaps"]
    )

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    gap_line = (
        "GAP [push evidence] team/repo@feature/new event 5: "
        "unverified branch creation"
    )
    assert "Coverage status: incomplete" in out
    assert gap_line in out
    assert "No qualifying commits found within the verified scope." not in out
    assert "team/repo" in out and "feature/new" in out
    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert gap_line in html_report
    assert "No qualifying commits found within the verified scope." not in html_report
    assert "team/repo@feature/new event 5" in html_report


def test_cli_and_html_preserve_verified_rows_alongside_failed_creation_gap(
    monkeypatch, tmp_path, capsys
):
    verified_tip = sha("3")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            sha("2"),
            "2026-12-22T08:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )
    gitlab.events.append(
        make_push_event(1, "main", A, verified_tip, "2026-12-22T10:00:00Z", event_id=6)
    )
    gitlab.add_range(1, A, verified_tip, [make_commit(sha("e"))])
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [sha("e")]
    assert result["commits"][0]["date"] == "2026-12-22 10:00"

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    gap_line = (
        "GAP [push evidence] team/repo@feature/new event 5: "
        "unverified branch creation"
    )
    assert "Coverage status: incomplete" in out
    assert gap_line in out
    assert "eeeeeeee" in out
    assert "No qualifying commits found within the verified scope." not in out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert gap_line in html_report
    assert "eeeeeeee" in html_report
    assert "2026-12-22 10:00" in html_report
    assert "No qualifying commits found within the verified scope." not in html_report


def test_failed_creation_candidate_verified_by_another_push_keeps_verified_date(
    monkeypatch, tmp_path, capsys
):
    candidate = sha("e")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_commit(1, candidate, (500, {"message": "boom"}))
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            candidate,
            "2026-12-22T08:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )
    gitlab.events.append(
        make_push_event(1, "main", A, candidate, "2026-12-22T10:00:00Z", event_id=6)
    )
    gitlab.add_range(1, A, candidate, [make_commit(candidate)])
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [candidate]
    assert result["commits"][0]["date"] == "2026-12-22 10:00"
    assert any(
        gap["reason"] == "unverified branch creation"
        and gap["scope"] == "team/repo@feature/new event 5"
        for gap in result["gaps"]
    )

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert "Coverage status: incomplete" in out
    assert "eeeeeeee" in out
    assert "2026-12-22 08:00" not in out
    assert "unverified branch creation" in out
    assert "No qualifying commits found within the verified scope." not in out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert "eeeeeeee" in html_report
    assert "2026-12-22 10:00" in html_report
    assert "2026-12-22 08:00" not in html_report
    assert "unverified branch creation" in html_report
    assert "No qualifying commits found within the verified scope." not in html_report


def test_failed_creation_object_payload_credentials_and_markup_are_omitted(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_commit(
        1,
        sha("1"),
        DecodeErrorResponse(detail=f"parser excerpt {SECRET} <b>markup</b>"),
    )
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            sha("1"),
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    gaps_text = json.dumps(result["gaps"])
    assert SECRET not in gaps_text
    assert "<b>markup</b>" not in gaps_text
    assert "parser excerpt" not in gaps_text

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    for surface in (out, html_report):
        assert "unverified branch creation" in surface
        assert SECRET not in surface
        assert "<b>markup</b>" not in surface
        assert "parser excerpt" not in surface


def test_creation_gap_scope_markup_renders_literally_in_html(
    monkeypatch, tmp_path, capsys
):
    path = "team/a&b<b>"
    gitlab = FakeGitLab()
    gitlab.add_project(1, path)
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            sha("1"),
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert any(
        gap["scope"] == f"{path}@feature/new event 5"
        and gap["reason"] == "unverified branch creation"
        for gap in result["gaps"]
    )

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert f"{path}@feature/new event 5" in out
    assert "unverified branch creation" in out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert "Coverage status:</strong> incomplete" in html_report
    assert f"{path}@feature/new event 5" not in html_report
    escaped_scope = "team/a&amp;b&lt;b&gt;@feature/new event 5"
    assert escaped_scope in html_report
    assert "team/a&amp;b&lt;b&gt;" in html_report
    assert "feature/new" in html_report
    assert "No qualifying commits found within the verified scope." not in html_report
    assert "No qualifying commits found within the verified scope." not in out
