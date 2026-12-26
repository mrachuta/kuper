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
    header_generated_timestamp,
    header_region,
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


def content_diff_entry(
    diff,
    old_path="a.py",
    new_path="a.py",
    new_file=False,
    deleted_file=False,
    renamed_file=False,
    a_mode="100644",
    b_mode="100644",
):
    return {
        "old_path": old_path,
        "new_path": new_path,
        "new_file": new_file,
        "deleted_file": deleted_file,
        "renamed_file": renamed_file,
        "a_mode": a_mode,
        "b_mode": b_mode,
        "diff": diff,
    }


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
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in html_report
    assert "https://gitlab.example" in html_report
    assert "Scope:" not in html_report
    assert "team/repo@main" not in html_report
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
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in html_report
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
    # the second direct range, and one bounded reverse-range read per pair.
    # Project 2 has one direct range and one reverse-range read.
    assert paths.count("/api/v4/projects/1/repository/commits") == 6
    assert paths.count("/api/v4/projects/2/repository/commits") == 2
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
    assert "Scope:" not in html_report
    assert "team/repo@main" not in html_report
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
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in html_report
    assert "Scope:" not in html_report
    assert scope_value not in html_report
    assert "alias@work.example" not in html_report
    assert "<strong>Account:</strong> dev@example.com" in html_report
    assert "<strong>Instance:</strong> https://gitlab.example" in html_report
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
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in html_report
    assert "Scope:" not in html_report
    assert scope_value not in html_report
    assert "team/one@main" not in html_report and "team/two@main" not in html_report
    assert "Coverage status:</strong> complete" in html_report
    assert SECRET not in html_report


def test_technical_footer_shows_exact_utc_period_instance_account_and_details(
    monkeypatch, tmp_path, capsys
):
    install_stub(
        monkeypatch,
        make_result([make_row()], detail="not_requested"),
    )

    run_cli(monkeypatch, tmp_path, "--report")

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    footer_start = html_report.index('<footer class="tech-footer">')
    assert html_report.index("</header>") < footer_start
    assert html_report.index("</main>") < footer_start
    footer = html_report[footer_start:].split("</footer>", 1)[0]
    assert (
        "<strong>Period (UTC):</strong> "
        "2026-12-22 00:00:00 – 2026-12-23 00:00:00 UTC" in footer
    )
    assert "<strong>Instance:</strong> https://gitlab.example" in footer
    assert "<strong>Account:</strong> dev@example.com" in footer
    assert "<strong>Optional details:</strong> optional diffs not requested" in footer
    assert "cut-off" not in html_report.lower()
    assert "cutoff" not in html_report.lower()
    assert ".tech-footer" in html_report
    assert "font-size: .78rem" in html_report
    assert "color: #57606a" in html_report


@pytest.mark.parametrize(
    "cutoff, expected_boundary",
    [
        ("2026-12-22T11:15:30+00:00", "2026-12-22 11:15:30 UTC (run start)"),
        (
            "2026-12-22T11:15:30.123456+00:00",
            "2026-12-22 11:15:30.123456 UTC (run start)",
        ),
    ],
)
def test_technical_footer_omitted_end_shows_run_start_without_cutoff_tokens(
    monkeypatch, tmp_path, capsys, cutoff, expected_boundary
):
    result = make_result([make_row()])
    result["period"] = {
        "start": "2026-12-22",
        "end": "2026-12-22",
        "start_at": "2026-12-22T00:00:00+00:00",
        "end_at": None,
        "cutoff": cutoff,
    }
    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-23 00:05 UTC")

    run_cli(monkeypatch, tmp_path, "--report", end_date=None)

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in header
    assert header_generated_timestamp(html_report) == "2026-12-23 00:05 UTC"
    footer = html_report.split('<footer class="tech-footer">', 1)[1].split(
        "</footer>", 1
    )[0]
    assert (
        "<strong>Period (UTC):</strong> "
        f"2026-12-22 00:00:00 – {expected_boundary}" in footer
    )
    assert "cut-off" not in html_report.lower()
    assert "cutoff" not in html_report.lower()


def test_report_omits_scope_listings_with_configured_excludes(
    monkeypatch, tmp_path, capsys
):
    result = make_result([make_row()])
    result["scope"].update(
        {
            "excludes": ["archive/old"],
            "projects": ["team/repo", "archive/old"],
            "pairs": ["team/repo@main", "archive/old@main"],
            "aliases": ["alias@work.example"],
            "authors": ["dev@example.com", "alias@work.example"],
        }
    )
    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22 12:00 UTC")

    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    assert "Report scope:" in out
    assert "excludes archive/old" in out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert "Scope:" not in html_report
    assert "excludes" not in html_report.lower()
    assert "archive/old" not in html_report
    assert "alias@work.example" not in html_report
    assert "team/repo@main" not in html_report
    assert "archive/old@main" not in html_report
    assert "authors dev@example.com" not in html_report
    assert "<h2>team/repo</h2>" in html_report
    assert "cut-off" not in html_report.lower()
    assert "cutoff" not in html_report.lower()


def test_commit_entries_preserve_grouping_labels_collapsed_details_and_offline_controls(
    monkeypatch, tmp_path, capsys
):
    result = make_result(
        [
            make_row(
                sha="1" * 40,
                short_sha="same1234",
                repo_name="team/one",
                branch="main",
                date="2026-12-22 09:00",
                message="First <b>subject</b>",
                url="https://gitlab.example/team/one/-/commit/1111",
                diff="+available diff line",
                detail="available",
            ),
            make_row(
                sha="2" * 40,
                short_sha="same1234",
                repo_name="team/two",
                branch="feature/x",
                date="2026-12-22 10:00",
                message="Second subject",
                url="https://gitlab.example/team/two/-/commit/2222",
                detail="unavailable",
            ),
        ],
        detail="available",
    )
    install_stub(monkeypatch, result)

    run_cli(monkeypatch, tmp_path, "--report")

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert html_report.count("<h2>team/one</h2>") == 1
    assert html_report.count("<h2>team/two</h2>") == 1
    assert (
        html_report.count('href="https://gitlab.example/team/one/-/commit/1111"') == 1
    )
    assert (
        html_report.count('href="https://gitlab.example/team/two/-/commit/2222"') == 1
    )
    assert "First &lt;b&gt;subject&lt;/b&gt;" in html_report
    assert "<b>subject</b>" not in html_report
    assert html_report.count("same1234") == 2
    assert "2026-12-22 09:00" in html_report
    assert "2026-12-22 10:00" in html_report
    assert "<strong>Branch:</strong> main" in html_report
    assert "<strong>Branch:</strong> feature/x" in html_report
    assert (
        "Optional detail:</strong> Optional diff available in details." in html_report
    )
    assert (
        "Optional detail:</strong> Optional diff unavailable for this commit."
        in html_report
    )
    assert html_report.count('<details class="commit-details">') == 2
    assert "<details open" not in html_report
    assert html_report.count("<summary>Details and Diff</summary>") == 2
    assert 'type="button">Expand all<' in html_report
    assert 'type="button">Collapse all<' in html_report
    assert "if (expandAll && collapseAll)" in html_report
    assert "+available diff line" in html_report
    assert "<link" not in html_report
    assert "<script src" not in html_report
    assert "@import" not in html_report
    assert "url(http" not in html_report


def test_complete_report_has_no_gaps_markup_anywhere(monkeypatch, tmp_path, capsys):
    install_stub(monkeypatch, make_result([make_row()]))

    run_cli(monkeypatch, tmp_path, "--report")

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert "Coverage status:</strong> complete" in header
    assert 'class="coverage-alert"' not in html_report
    assert "Coverage gaps" not in html_report
    assert "GAP [" not in html_report
    assert "No qualifying commits found within the verified scope." not in html_report


def test_verified_zero_report_has_no_gaps_alert_or_detail_controls(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([]))

    run_cli(monkeypatch, tmp_path, "--report")

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert "Coverage status:</strong> complete" in header
    assert "No qualifying commits found within the verified scope." in html_report
    assert 'class="coverage-alert"' not in html_report
    assert "Coverage gaps" not in html_report
    assert "<button" not in html_report
    assert "<details" not in html_report
    assert "Coverage status:</strong> incomplete" not in html_report


@pytest.mark.parametrize("with_rows", [True, False])
def test_incomplete_report_shows_prominent_gaps_alert_near_header_and_exits_one(
    monkeypatch, tmp_path, capsys, with_rows
):
    gap = {
        "stage": "push evidence",
        "scope": "team/repo@main event 9",
        "reason": "unverified push range",
        "description": "Compare timed out and no targeted merge request resolved it.",
    }
    commits = [make_row()] if with_rows else []
    install_stub(monkeypatch, make_result(commits, status="incomplete", gaps=[gap]))

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert "Coverage status:</strong> incomplete" in header
    alert_start = html_report.index('class="coverage-alert"')
    assert html_report.index("</header>") < alert_start
    assert alert_start < html_report.index("<footer")
    alert_end = html_report.index("</section>", alert_start)
    alert = html_report[alert_start:alert_end]
    assert "Coverage gaps:" in alert
    assert "GAP [push evidence] team/repo@main event 9: unverified push range" in alert
    assert "Compare timed out" in alert
    assert "No qualifying commits found within the verified scope." not in html_report
    if with_rows:
        assert "Ship trustworthy reporting" in html_report
    else:
        assert "<details" not in html_report
        assert "<button" not in html_report


def test_gap_alert_escapes_markup_and_redacts_configured_credential(
    monkeypatch, tmp_path, capsys
):
    gap = {
        "stage": "push evidence",
        "scope": "team/repo@main event 9",
        "reason": "unverified push range",
        "description": f"excerpt {SECRET} <script>alert(1)</script>",
    }
    install_stub(monkeypatch, make_result([], status="incomplete", gaps=[gap]))

    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert "Coverage status:</strong> incomplete" in header
    assert SECRET not in html_report
    assert "<script>alert(1)</script>" not in html_report
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_report
    assert "***" in html_report


def test_header_notice_and_generation_timestamp_for_explicit_end(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([make_row()]))
    fixed_generation(monkeypatch, "2026-12-23 18:45 UTC")

    run_cli(monkeypatch, tmp_path, "--report", end_date="2026-12-22")

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert header_after_title(html_report) == NOTICE_PL
    assert html_report.index("</h1>") < html_report.index("<details")
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in header
    assert "Generated (UTC):</strong> 2026-12-23 18:45 UTC" in header
    assert "<strong>Account:</strong> dev@example.com" in header
    assert "Coverage status:</strong> complete" in header
    assert header_generated_timestamp(html_report) == "2026-12-23 18:45 UTC"


def test_redesigned_header_shows_notice_account_iso_period_generation_and_english_chrome(
    monkeypatch, tmp_path, capsys
):
    today = datetime.datetime.now(datetime.timezone.utc).date()
    start = (today - datetime.timedelta(days=2)).isoformat()
    end = (today - datetime.timedelta(days=1)).isoformat()
    end_at = (datetime.date.fromisoformat(end) + datetime.timedelta(days=1)).isoformat()
    result = make_result([make_row(date=f"{start} 09:00")])
    result["period"] = {
        "start": start,
        "end": end,
        "start_at": f"{start}T00:00:00+00:00",
        "end_at": f"{end_at}T00:00:00+00:00",
        "cutoff": f"{end_at}T00:00:00+00:00",
    }
    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-23 04:05 UTC")

    run_cli(monkeypatch, tmp_path, "--report", start_date=start, end_date=end)

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)

    assert header_after_title(html_report) == NOTICE_PL
    assert html_report.count(NOTICE_PL) == 1
    assert "<strong>Account:</strong> dev@example.com" in header
    assert f"<strong>Period:</strong> {start} – {end}" in header
    assert "<strong>Generated (UTC):</strong> 2026-12-23 04:05 UTC" in header
    assert "<strong>Coverage status:</strong> complete" in header
    assert header_generated_timestamp(html_report) == "2026-12-23 04:05 UTC"
    for english_label in (
        "Coverage status:",
        "Generated (UTC):",
        "Period:",
        "Account:",
    ):
        assert english_label in header
    for polish_label in (
        "Status pokrycia",
        "Wygenerowano",
        "Okres",
        "Konto",
        "Rozwiń",
        "Zwiń",
    ):
        assert polish_label not in html_report
    without_notice = html_report.replace(NOTICE_PL, "")
    assert not re.search(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", without_notice)


def test_header_notice_and_omitted_end_for_omitted_end(monkeypatch, tmp_path, capsys):
    result = make_result([make_row()])
    result["period"] = {
        "start": "2026-12-22",
        "end": "2026-12-22",
        "start_at": "2026-12-22T00:00:00+00:00",
        "end_at": None,
        "cutoff": "2026-12-22T11:15:30+00:00",
    }
    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22 12:30 UTC")

    run_cli(monkeypatch, tmp_path, "--report", end_date=None)

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert header_after_title(html_report) == NOTICE_PL
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in header
    assert header_generated_timestamp(html_report) == "2026-12-22 12:30 UTC"


def test_header_keeps_effective_end_date_and_generation_date_separate_across_utc_midnight(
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
    fixed_generation(monkeypatch, "2026-12-23 00:05 UTC")

    run_cli(monkeypatch, tmp_path, "--report", end_date=None)

    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert header_after_title(html_report) == NOTICE_PL
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in header
    assert header_generated_timestamp(html_report) == "2026-12-23 00:05 UTC"
    assert "Generated (UTC):</strong> 2026-12-23 00:05 UTC" in header


def test_verified_empty_report_has_notice_and_generation_date_header(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([]))
    fixed_generation(monkeypatch, "2026-12-23 09:15 UTC")

    run_cli(monkeypatch, tmp_path, "--report", end_date="2026-12-22")

    reports = html_reports(tmp_path)
    assert len(reports) == 1
    html_report = reports[0].read_text(encoding="utf-8")
    header = header_region(html_report)
    assert header_after_title(html_report) == NOTICE_PL
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in header
    assert header_generated_timestamp(html_report) == "2026-12-23 09:15 UTC"
    assert "No qualifying commits found within the verified scope." in html_report
    assert "Coverage status:</strong> complete" in header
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
        and str(call.get("params", {}).get("per_page")) != "1"
    ]
    assert range_requests == [f"{A}..{sha('2')}"]
    assert [call["ref_name"] for call in gitlab.reverse_range_calls] == [
        f"{sha('2')}..{A}"
    ]
    assert all(call["params"]["per_page"] == 1 for call in gitlab.reverse_range_calls)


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
    assert len(paths) == 7
    assert len(gitlab.reverse_range_calls) == 1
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
    assert "Period:</strong> 2026-12-22 – 2026-12-22" in html_report
    assert header_generated_timestamp(html_report) == "2026-12-22 00:00 UTC"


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


def test_cli_and_html_preserve_verified_rows_alongside_failed_fallback_gap(
    monkeypatch, tmp_path, capsys
):
    verified_tip = sha("e")
    failed_sha = sha("1")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, verified_tip, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(
        1,
        A,
        "f" * 40,
        [make_commit(failed_sha, message="See merge request team/repo!42")],
    )
    gitlab.add_range(1, A, verified_tip, [make_commit(verified_tip)])
    gitlab.add_merge_request_detail("team/repo", 42, (404, {"message": "not found"}))
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [verified_tip]
    assert any(
        gap["stage"] == "commit classification"
        and gap["scope"] == "team/repo@main event 1"
        and gap["reason"] == "commit classification unavailable"
        and failed_sha[:8] in gap["description"]
        for gap in result["gaps"]
    )

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    gap_line = (
        "GAP [commit classification] team/repo@main event 1: "
        "commit classification unavailable"
    )
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    for surface in (out, html_report):
        assert gap_line in surface
        assert "eeeeeeee" in surface
        assert failed_sha[:8] in surface
        assert "No qualifying commits found within the verified scope." not in surface
    assert "Coverage status: incomplete" in out
    assert "Coverage status:</strong> incomplete" in html_report
    assert "2026-12-22 10:00" in html_report


def test_failed_fallback_without_verified_rows_stays_incomplete_and_redacts(
    monkeypatch, tmp_path, capsys
):
    path = "team/a&b<b>"
    gitlab = FakeGitLab()
    gitlab.add_project(1, path)
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(
        1,
        A,
        "f" * 40,
        [make_commit(sha("1"), message=f"Subject\n\nSee merge request {path}!42")],
    )
    gitlab.add_merge_request_detail(
        path, 42, DecodeErrorResponse(detail=f"parser excerpt {SECRET} <b>markup</b>")
    )
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gaps_text = json.dumps(result["gaps"])
    assert SECRET not in gaps_text
    assert "parser excerpt" not in gaps_text
    assert "<b>markup</b>" not in gaps_text
    assert any(
        gap["scope"] == f"{path}@main event 1"
        and gap["reason"] == "commit classification unavailable"
        for gap in result["gaps"]
    )

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    for surface in (out, html_report):
        assert "Coverage status" in surface and "incomplete" in surface
        assert SECRET not in surface
        assert "parser excerpt" not in surface
        assert "<b>markup</b>" not in surface
        assert "No qualifying commits found within the verified scope." not in surface
    assert f"{path}@main event 1" in out
    escaped_scope = "team/a&amp;b&lt;b&gt;@main event 1"
    assert escaped_scope in html_report
    assert f"{path}@main event 1" not in html_report


@pytest.mark.parametrize(
    "mutation,marker",
    [
        ("missing", None),
        ("null", None),
        ("number", "77731"),
        ("list", "secret-message-value-913"),
    ],
)
def test_cli_and_html_fail_closed_on_invalid_message_and_preserve_rows(
    monkeypatch, tmp_path, capsys, mutation, marker
):
    failed_sha = sha("1")
    verified_tip = sha("e")
    invalid_entry = make_commit(failed_sha, message="See merge request team/repo!42")
    if mutation == "missing":
        del invalid_entry["message"]
    elif mutation == "null":
        invalid_entry["message"] = None
    elif mutation == "number":
        invalid_entry["message"] = 77731
    else:
        invalid_entry["message"] = ["secret-message-value-913"]
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, verified_tip, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, "f" * 40, [invalid_entry])
    gitlab.add_range(1, A, verified_tip, [make_commit(verified_tip)])
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [verified_tip]
    assert any(
        gap["stage"] == "commit classification"
        and gap["reason"] == "malformed classification response"
        and gap["scope"] == "team/repo@main event 1"
        and "message" in gap["description"]
        for gap in result["gaps"]
    )
    assert gitlab.merge_request_detail_reads == []

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    gap_line = (
        "GAP [commit classification] team/repo@main event 1: "
        "malformed classification response"
    )
    for surface in (out, html_report):
        assert gap_line in surface
        assert "eeeeeeee" in surface
        assert "message" in surface
        assert "No qualifying commits found within the verified scope." not in surface
        if marker:
            assert marker not in surface
    assert "Coverage status: incomplete" in out
    assert "Coverage status:</strong> incomplete" in html_report


def test_cli_and_html_excluded_referenced_project_never_creates_rows(
    monkeypatch, tmp_path, capsys
):
    excluded_reference_sha = sha("1")
    verified_tip = sha("e")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, verified_tip, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(
        1,
        A,
        "f" * 40,
        [
            make_commit(
                excluded_reference_sha,
                message="See merge request excluded/other!42",
            )
        ],
    )
    gitlab.add_range(
        1, A, verified_tip, [make_commit(verified_tip, message="ordinary commit")]
    )
    gitlab.add_merge_request_detail(
        "excluded/other",
        42,
        {
            "merge_commit_sha": None,
            "squash_commit_sha": excluded_reference_sha,
        },
    )
    result = run_collect(gitlab, excludes=["excluded"])
    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [verified_tip]
    assert all(row["repo_name"] == "team/repo" for row in result["commits"])
    assert len(gitlab.merge_request_detail_reads) == 1
    assert gitlab.merge_request_detail_reads[0]["raw_project"] == "excluded%2Fother"

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    for surface in (out, html_report):
        assert "eeeeeeee" in surface
        assert excluded_reference_sha[:8] not in surface
        assert "No qualifying commits found within the verified scope." not in surface
    assert "excluded/other" not in out
    assert "excluded/other" not in html_report
    assert "Coverage status: complete" in out
    assert "Coverage status:</strong> complete" in html_report


def test_cli_and_html_excluded_referenced_project_redirect_fails_closed(
    monkeypatch, tmp_path, capsys
):
    excluded_reference_sha = sha("1")
    verified_tip = sha("e")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, verified_tip, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(
        1,
        A,
        "f" * 40,
        [
            make_commit(
                excluded_reference_sha,
                message="See merge request excluded/other!42",
            )
        ],
    )
    gitlab.add_range(
        1, A, verified_tip, [make_commit(verified_tip, message="ordinary commit")]
    )
    gitlab.add_merge_request_detail(
        "excluded/other",
        42,
        FakeResponse(
            {"message": "moved"},
            status_code=302,
            headers={"Location": "https://evil.example/leak"},
        ),
    )
    result = run_collect(gitlab, excludes=["excluded"])
    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [verified_tip]
    assert any(
        gap["stage"] == "commit classification"
        and gap["reason"] == "commit classification unavailable"
        and gap["scope"] == "team/repo@main event 1"
        and "redirect" in gap["description"].lower()
        for gap in result["gaps"]
    )
    assert all(
        call["url"].startswith("https://gitlab.example/") for call in gitlab.calls
    )
    assert all(call["allow_redirects"] is False for call in gitlab.calls)
    assert not any("evil.example" in call["url"] for call in gitlab.calls)

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")

    assert exc.value.code == 1
    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    gap_line = (
        "GAP [commit classification] team/repo@main event 1: "
        "commit classification unavailable"
    )
    for surface in (out, html_report):
        assert gap_line in surface
        assert "eeeeeeee" in surface
        assert "evil.example" not in surface
        assert f"/-/commit/{excluded_reference_sha}" not in surface
        assert excluded_reference_sha not in surface
        assert "No qualifying commits found within the verified scope." not in surface
    assert "Coverage status: incomplete" in out
    assert "Coverage status:</strong> incomplete" in html_report


def test_advisories_match_between_terminal_and_html_and_remain_complete(
    monkeypatch, tmp_path, capsys
):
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
    install_stub(
        monkeypatch,
        make_result([make_row()], advisories=advisories),
    )

    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert "Coverage status: complete" in out
    assert "Coverage status:</strong> complete" in html_report
    assert "Advisories:" in out
    first = "ADVISORY [history_rewrite] team/alpha @ main: 2"
    second = "ADVISORY [rewritten_third_party_commits] team/zeta @ main: 3"
    assert first in out and second in out
    assert out.index(first) < out.index(second)
    assert html_report.count('class="advisory-section"') == 1
    assert "<h2>Advisories</h2>" in html_report
    assert html_report.index(first) < html_report.index(second)
    assert 'class="coverage-alert"' not in html_report
    assert "aaaaaaaa" in out and "aaaaaaaa" in html_report


def test_content_duplicate_collapse_matches_terminal_and_html_without_changing_status(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    base = "a" * 40
    first = "1" * 40
    second = "2" * 40
    gitlab.events.append(
        make_push_event(1, "main", base, first, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", first, second, "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_range(1, base, first, [make_commit(first, message="Original content")])
    gitlab.add_range(1, first, second, [make_commit(second, message="Rebased copy")])
    gitlab.add_diff(
        1,
        first,
        [
            {
                "old_path": "a.py",
                "new_path": "a.py",
                "a_mode": "100644",
                "b_mode": "100644",
                "diff": "@@ -1 +1 @@\n-old\n+new\n",
                "new_file": False,
                "deleted_file": False,
                "renamed_file": False,
            }
        ],
    )
    gitlab.add_diff(
        1,
        second,
        [
            {
                "old_path": "a.py",
                "new_path": "a.py",
                "a_mode": "100644",
                "b_mode": "100644",
                "diff": "@@ -20 +30 @@\r\n-old\r\n+new\r\n",
                "new_file": False,
                "deleted_file": False,
                "renamed_file": False,
            }
        ],
    )
    result = run_collect(gitlab)
    assert result["status"] == "complete"
    assert len(result["commits"]) == 1

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    line = "ADVISORY [duplicate_content_merged] team/repo @ main: 1"
    assert "Coverage status: complete" in out
    assert "Coverage status:</strong> complete" in html_report
    assert line in out and line in html_report
    assert html_report.count('<article class="commit">') == 1
    assert "Original content" in html_report
    assert "11111111" in out and "11111111" in html_report
    assert "Rebased copy" not in html_report
    assert "https://gitlab.example/team/repo/-/commit/" + second not in out
    assert "https://gitlab.example/team/repo/-/commit/" + second not in html_report


def test_verified_zero_with_advisory_is_complete_and_shows_advisory_section(
    monkeypatch, tmp_path, capsys
):
    advisories = [
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 2,
        }
    ]
    install_stub(monkeypatch, make_result([], advisories=advisories))

    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    line = "ADVISORY [history_rewrite] team/repo @ main: 2"
    assert "Coverage status: complete" in out
    assert "Coverage status:</strong> complete" in html_report
    assert "No qualifying commits found within the verified scope." in out
    assert "No qualifying commits found within the verified scope." in html_report
    assert line in out and line in html_report
    assert 'class="advisory-section"' in html_report
    assert "<button" not in html_report
    assert 'class="coverage-alert"' not in html_report


def test_zero_advisory_section_is_omitted_from_both_outputs(
    monkeypatch, tmp_path, capsys
):
    install_stub(monkeypatch, make_result([make_row()]))

    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    for surface in (out, html_report):
        assert "Advisories:" not in surface
        assert "ADVISORY [" not in surface
        assert 'class="advisory-section"' not in surface


def test_force_push_rewrite_complete_exit_zero_matches_terminal_and_html(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    b_tip = sha("b")
    gitlab.events.append(
        make_push_event(1, "main", A, b_tip, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, b_tip, [make_commit(commit_one)])
    gitlab.add_reverse_range(1, after=b_tip, before=A, commits=[make_commit(sha("2"))])
    result = run_collect(gitlab)
    assert result["status"] == "complete"
    assert result["advisories"][0]["advisory_type"] == "history_rewrite"
    assert len(gitlab.reverse_range_calls) == 1

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    line = "ADVISORY [history_rewrite] team/repo @ main: 1"
    for surface in (out, html_report):
        assert line in surface
        assert "Coverage status: complete" in surface or "complete" in surface
    assert "Coverage status: complete" in out
    assert "Coverage status:</strong> complete" in html_report
    assert 'class="advisory-section"' in html_report
    assert 'class="coverage-alert"' not in html_report


def test_fast_forward_reverse_check_adds_no_advisory_to_cli_html(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    b_tip = sha("b")
    gitlab.events.append(
        make_push_event(1, "main", A, b_tip, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, b_tip, [make_commit(commit_one)])
    result = run_collect(gitlab)
    assert result["status"] == "complete"
    assert result["advisories"] == []
    assert len(gitlab.reverse_range_calls) == 1

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    for surface in (out, html_report):
        assert "Advisor" not in surface
        assert "ADVISORY [" not in surface
    assert "Coverage status: complete" in out


def test_reverse_range_failure_cli_html_incomplete_exit_one_no_verified_zero(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    b_tip = sha("b")
    gitlab.events.append(
        make_push_event(1, "main", A, b_tip, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, b_tip, [make_commit(commit_one)])
    gitlab.add_reverse_range(
        1, after=b_tip, before=A, failure=(500, {"message": "not found"})
    )
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")
    assert exc.value.code == 1

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    gap_line = "GAP [push evidence] team/repo@main event 1: unverified push range"
    for surface in (out, html_report):
        assert gap_line in surface
        assert "ADVISORY [" not in surface
        assert "No qualifying commits found within the verified scope." not in surface
    assert "Coverage status: incomplete" in out
    assert "Coverage status:</strong> incomplete" in html_report
    assert 'class="advisory-section"' not in html_report


def test_advisory_scope_visibility_with_zero_rows_never_reintroduces_scope_lists(
    monkeypatch, tmp_path, capsys
):
    advisories = [
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/advisory-only",
            "branch": "main",
            "occurrence_count": 3,
        }
    ]
    result = make_result([], advisories=advisories)
    result["scope"].update(
        {
            "excludes": ["archive/old"],
            "projects": ["team/advisory-only", "other/hidden-project"],
            "pairs": ["team/advisory-only@main", "other/hidden-project@secret"],
            "aliases": ["alias@work.example"],
            "authors": ["dev@example.com", "alias@work.example"],
        }
    )
    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")

    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    line = "ADVISORY [rewritten_third_party_commits] " "team/advisory-only @ main: 3"
    assert line in out and line in html_report
    assert 'class="advisory-section"' in html_report
    assert "Coverage status:</strong> complete" in html_report
    assert "No qualifying commits found within the verified scope." in html_report
    assert "<button" not in html_report
    assert "Scope:" not in html_report
    assert "excludes" not in html_report.lower()
    assert "archive/old" not in html_report
    assert "other/hidden-project" not in html_report
    assert "other/hidden-project@secret" not in html_report
    assert "alias@work.example" not in html_report
    assert "authors dev@example.com" not in html_report


def test_advisory_markup_polish_text_and_credential_are_redacted_and_literal(
    monkeypatch, tmp_path, capsys
):
    advisories = [
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": f"team/{SECRET}<b>",
            "branch": "gałąź",
            "occurrence_count": 2,
        }
    ]
    install_stub(monkeypatch, make_result([], advisories=advisories))
    fixed_generation(monkeypatch, "2026-12-22")

    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert SECRET not in out
    assert SECRET not in html_report
    assert "ADVISORY [history_rewrite] team/***<b> @ gałąź: 2" in out
    assert "ADVISORY [history_rewrite] team/***&lt;b&gt; @ gałąź: 2" in html_report
    assert "<b>" not in html_report
    assert "gałąź" in out and "gałąź" in html_report
    assert "No qualifying commits found within the verified scope." in out
    assert "No qualifying commits found within the verified scope." in html_report


def test_advisory_without_report_flag_creates_no_artifact_and_no_diff_requests(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    b_tip = sha("b")
    gitlab.events.append(
        make_push_event(1, "main", A, b_tip, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, b_tip, [make_commit(commit_one)])
    gitlab.add_reverse_range(1, after=b_tip, before=A, commits=[make_commit(sha("2"))])
    result = run_collect(gitlab, fetch_diffs=False)
    assert result["advisories"][0]["advisory_type"] == "history_rewrite"
    assert not any(path.endswith("/diff") for path in gitlab.paths())

    install_stub(monkeypatch, result)
    run_cli(monkeypatch, tmp_path)

    out = capsys.readouterr().out
    assert "ADVISORY [history_rewrite] team/repo @ main: 1" in out
    assert html_reports(tmp_path) == []


def test_non_comparable_diff_advisory_matches_terminal_and_html_and_stays_complete(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    base = "a" * 40
    first = "1" * 40
    second = "2" * 40
    gitlab.events.append(
        make_push_event(1, "main", base, first, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", first, second, "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_range(1, base, first, [make_commit(first)])
    gitlab.add_range(1, first, second, [make_commit(second)])
    gitlab.add_diff(
        1,
        first,
        [
            {
                "old_path": "image.png",
                "new_path": "image.png",
                "diff": "Binary files a/image.png and b/image.png differ\n",
                "new_file": False,
                "deleted_file": False,
                "renamed_file": False,
            }
        ],
    )
    gitlab.add_diff(
        1,
        second,
        [
            {
                "old_path": "large.bin",
                "new_path": "large.bin",
                "diff": "",
                "too_large": True,
                "new_file": False,
                "deleted_file": False,
                "renamed_file": False,
            }
        ],
    )
    result = run_collect(gitlab)
    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert len(result["commits"]) == 2

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    line = "ADVISORY [non_comparable_diff] team/repo @ main: 2"
    assert "Coverage status: complete" in out
    assert "Coverage status:</strong> complete" in html_report
    assert line in out and line in html_report
    assert 'class="coverage-alert"' not in html_report
    assert "GAP [" not in out and "GAP [" not in html_report


def test_empty_diff_list_commits_emit_no_advisory_section(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    base = "a" * 40
    first = "1" * 40
    second = "2" * 40
    gitlab.events.append(
        make_push_event(1, "main", base, first, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", first, second, "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_range(1, base, first, [make_commit(first)])
    gitlab.add_range(1, first, second, [make_commit(second)])
    result = run_collect(gitlab)
    assert result["status"] == "complete"
    assert len(result["commits"]) == 2
    assert result["advisories"] == []

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")
    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    for surface in (out, html_report):
        assert "Advisories:" not in surface
        assert "ADVISORY [" not in surface
        assert 'class="advisory-section"' not in surface


def test_dedup_diff_failure_exits_incomplete_with_scoped_gap_and_no_verified_zero(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    base = "a" * 40
    first = "1" * 40
    second = "2" * 40
    gitlab.events.append(
        make_push_event(1, "main", base, first, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", first, second, "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_range(1, base, first, [make_commit(first)])
    gitlab.add_range(1, first, second, [make_commit(second)])
    gitlab.add_diff(1, first, FakeResponse({"message": "boom"}, status_code=500))
    gitlab.add_diff(
        1,
        second,
        [
            {
                "old_path": "a.py",
                "new_path": "a.py",
                "diff": "@@ -1 +1 @@\n+kept\n",
                "new_file": False,
            }
        ],
    )
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [second]

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, tmp_path, "--report")
    assert exc.value.code == 1

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    gap_line = (
        "GAP [content deduplication] team/repo@main commit 11111111: "
        "unverified commit diff"
    )
    for surface in (out, html_report):
        assert "Coverage status: incomplete" in surface or "incomplete" in surface
        assert gap_line in surface
        assert "No qualifying commits found within the verified scope." not in surface
        assert "https://gitlab.example/team/repo/-/commit/" + first not in surface
    assert "Coverage status: incomplete" in out
    assert "Coverage status:</strong> incomplete" in html_report
    assert html_report.count('<article class="commit">') == 1
    assert "22222222" in out and "22222222" in html_report
    assert 'class="coverage-alert"' in html_report


def test_report_merged_row_detail_reuses_cached_dedup_payload_without_extra_requests(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    base = "a" * 40
    first = "1" * 40
    second = "2" * 40
    gitlab.events.append(
        make_push_event(1, "main", base, first, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", first, second, "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_range(1, base, first, [make_commit(first, message="First copy")])
    gitlab.add_range(1, first, second, [make_commit(second, message="Second copy")])
    gitlab.add_diff(
        1,
        first,
        [dict(content_diff_entry("@@ -1 +1 @@\n+same\n"), old_path="a.py")],
    )
    gitlab.add_diff(
        1,
        second,
        [dict(content_diff_entry("@@ -10 +20 @@\n+same\n"), old_path="a.py")],
    )
    result = run_collect(gitlab, fetch_diffs=True)
    assert len(result["commits"]) == 1
    assert [call["sha"] for call in gitlab.diff_calls] == [first, second]

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")

    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert "Coverage status: complete" in out
    assert "ADVISORY [duplicate_content_merged] team/repo @ main: 1" in html_report
    assert "&lt;diff&gt;" not in html_report
    assert "@@ -1 +1 @@" in html_report
    assert "@@ -10 +20 @@" not in html_report
    assert [call["sha"] for call in gitlab.diff_calls] == [first, second]


def test_single_commit_report_run_skips_dedup_diff_and_fetches_optional_detail_once(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    base = "a" * 40
    only = "1" * 40
    gitlab.events.append(
        make_push_event(1, "main", base, only, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.add_range(1, base, only, [make_commit(only, message="Only commit")])
    gitlab.add_diff(
        1,
        only,
        [dict(content_diff_entry("@@ -1 +1 @@\n+detail line\n"), old_path="a.py")],
    )
    result = run_collect(gitlab, fetch_diffs=True)
    assert result["status"] == "complete"
    assert [call["sha"] for call in gitlab.diff_calls] == [only]

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")
    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    assert "Coverage status: complete" in out
    assert "detail line" in html_report
    assert [call["sha"] for call in gitlab.diff_calls] == [only]


def test_excluded_project_makes_zero_diffs_and_emits_no_advisory_in_cli_output(
    monkeypatch, tmp_path, capsys
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/excluded")
    gitlab.add_project(2, "team/included")
    excluded = "1" * 40
    first = "2" * 40
    second = "3" * 40
    gitlab.events.append(
        make_push_event(
            1, "main", "a" * 40, excluded, "2026-12-22T07:00:00Z", event_id=1
        )
    )
    gitlab.events.append(
        make_push_event(2, "main", "a" * 40, first, "2026-12-22T08:00:00Z", event_id=2)
    )
    gitlab.events.append(
        make_push_event(2, "main", first, second, "2026-12-22T09:00:00Z", event_id=3)
    )
    gitlab.add_range(1, "a" * 40, excluded, [make_commit(excluded)])
    gitlab.add_range(2, "a" * 40, first, [make_commit(first)])
    gitlab.add_range(2, first, second, [make_commit(second)])
    payload = [dict(content_diff_entry("@@ -1 +1 @@\n+same\n"), old_path="a.py")]
    for commit in (excluded, first, second):
        gitlab.add_diff(1 if commit == excluded else 2, commit, payload)
    result = run_collect(gitlab, excludes=["team/excluded"])
    assert result["status"] == "complete"
    assert all(call["pid"] == "2" for call in gitlab.diff_calls)
    assert not any("/projects/1/" in path for path in gitlab.paths())

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")
    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    for surface in (out, html_report):
        assert "ADVISORY [duplicate_content_merged] team/excluded" not in surface
    assert "team/excluded" not in html_report
    assert "team/excluded" not in out or "Skipping repository 'team/excluded'" in out
    assert "ADVISORY [duplicate_content_merged] team/included @ main: 1" in out


def test_dedup_advisories_parity_privacy_scope_silence_and_readonly_request_boundary(
    monkeypatch, tmp_path, capsys
):
    clock = FakeClock()
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/excluded")
    gitlab.add_project(2, "team/alpha")
    gitlab.add_project(3, "team/zeta")
    excluded = "a" * 38 + "01"
    dup_a = "b" * 38 + "01"
    dup_b = "b" * 38 + "02"
    noncomp = "c" * 38 + "01"
    gitlab.events.append(
        make_push_event(1, "main", A, excluded, "2026-12-22T07:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(2, "main", A, dup_a, "2026-12-22T08:00:00Z", event_id=2)
    )
    gitlab.events.append(
        make_push_event(2, "main", dup_a, dup_b, "2026-12-22T09:00:00Z", event_id=3)
    )
    gitlab.events.append(
        make_push_event(3, "main", A, noncomp, "2026-12-22T10:00:00Z", event_id=4)
    )
    gitlab.add_range(1, A, excluded, [make_commit(excluded, message="excluded row")])
    gitlab.add_range(
        2,
        A,
        dup_a,
        [make_commit(dup_a, short_id="dup00001", message="Kept duplicate row")],
    )
    gitlab.add_range(
        2,
        dup_a,
        dup_b,
        [make_commit(dup_b, short_id="dup00002", message="Suppressed duplicate row")],
    )
    gitlab.add_range(
        3,
        A,
        noncomp,
        [make_commit(noncomp, short_id="non00001", message="Binary row")],
    )
    same_payload = [dict(content_diff_entry("@@ -1 +1 @@\n+same\n"), old_path="x.py")]
    gitlab.add_diff(1, excluded, same_payload)
    gitlab.add_diff(2, dup_a, same_payload)
    gitlab.add_diff(
        2,
        dup_b,
        [dict(content_diff_entry("@@ -5 +9 @@\n+same\n"), old_path="x.py")],
    )
    gitlab.add_diff(
        3,
        noncomp,
        [
            dict(
                content_diff_entry("Binary files a/a.bin and b/a.bin differ\n"),
                old_path="a.bin",
            )
        ],
    )

    result = run_collect(
        gitlab, excludes=["team/excluded"], aliases=["alias@example.com"]
    )

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert len(result["commits"]) == 2
    assert [
        (
            a["path_with_namespace"],
            a["branch"],
            a["advisory_type"],
            a["occurrence_count"],
        )
        for a in result["advisories"]
    ] == [
        ("team/alpha", "main", "duplicate_content_merged", 1),
        ("team/zeta", "main", "non_comparable_diff", 1),
    ]
    assert all("/projects/1/" not in path for path in gitlab.paths())
    assert all(call["allow_redirects"] is False for call in gitlab.calls)
    assert all(
        call["headers"] == {"PRIVATE-TOKEN": "tok-test"} for call in gitlab.calls
    )
    allowed_prefixes = (
        "/api/v4/user",
        "/api/v4/events",
        "/api/v4/projects/2",
        "/api/v4/projects/3",
    )
    assert all(
        path == "/api/v4/projects/1" or path.startswith(allowed_prefixes)
        for path in gitlab.paths()
    )
    assert not any(path.startswith("/api/v4/projects/1/") for path in gitlab.paths())
    assert not any("/repository/compare" in path for path in gitlab.paths())

    install_stub(monkeypatch, result)
    fixed_generation(monkeypatch, "2026-12-22")
    run_cli(monkeypatch, tmp_path, "--report")
    out = capsys.readouterr().out
    html_report = html_reports(tmp_path)[0].read_text(encoding="utf-8")
    first_line = "ADVISORY [duplicate_content_merged] team/alpha @ main: 1"
    second_line = "ADVISORY [non_comparable_diff] team/zeta @ main: 1"
    for surface in (out, html_report):
        assert first_line in surface and second_line in surface
        assert surface.index(first_line) < surface.index(second_line)
        assert "dup00002" not in surface
        assert "Suppressed duplicate row" not in surface
    assert "dup00001" in html_report
    assert "non00001" in html_report
    assert "team/excluded" not in html_report
    assert "alias@example.com" not in html_report
    assert "excludes" not in html_report.lower()
    assert "namespace" not in html_report.lower()
    assert "Binary files a/a.bin" not in html_report
