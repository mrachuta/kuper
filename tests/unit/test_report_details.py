import datetime

from support import (
    DecodeErrorResponse,
    FakeClock,
    FakeGitLab,
    FakeResponse,
    RecordingClient,
    make_commit,
    make_push_event,
    run_collect,
)

from kuper import gitlab_activity as kuper


def make_fixture(clock, diff_handler=None):
    commit = {
        "id": "c" * 40,
        "short_id": "cccccccc",
        "author_email": "dev@example.com",
        "created_at": "2026-11-01T08:00:00Z",
        "web_url": "https://gitlab.example/team/repo/-/commit/" + "c" * 40,
        "message": "Optional detail commit",
        "parent_ids": ["b" * 40],
    }
    event = {
        "id": 4,
        "action_name": "pushed to",
        "project_id": 21,
        "created_at": "2026-12-22T09:30:00Z",
        "push_data": {
            "action": "pushed",
            "ref": "refs/heads/main",
            "ref_type": "branch",
            "commit_from": "b" * 40,
            "commit_to": "c" * 40,
            "commit_count": 1,
        },
    }

    def handler(url, params, calls):
        path = url.split("gitlab.example", 1)[1].split("?", 1)[0]
        if path == "/api/v4/events":
            return FakeResponse([event])
        if path == "/api/v4/projects/21":
            return FakeResponse(
                {"id": 21, "path_with_namespace": "team/repo", "default_branch": "main"}
            )
        if path == "/api/v4/projects/21/merge_requests":
            return FakeResponse([])
        if path == "/api/v4/projects/21/repository/commits":
            ref = (params or {}).get("ref_name", "")
            before, _, after = ref.partition("..")
            if before == after:
                return FakeResponse([])
            return FakeResponse([commit])
        if (
            path
            == "/api/v4/projects/21/repository/commits/" + "c" * 40 + "/merge_requests"
        ):
            return FakeResponse([])
        if "/repository/commits/" in path and path.endswith("/diff"):
            if diff_handler:
                return diff_handler(url)
            return FakeResponse(
                [
                    {
                        "old_path": "x.py",
                        "new_path": "x.py",
                        "diff": "+x",
                        "new_file": False,
                    }
                ]
            )
        raise AssertionError(f"Unexpected URL: {url}")

    client = RecordingClient(handler, clock)
    service = kuper.KuperService(
        http_client=client, clock=clock.monotonic, sleeper=clock.sleep
    )
    transport = service.create_transport("https://gitlab.example", "tok-1")
    kwargs = {
        "transport": transport,
        "run_started_at": datetime.datetime(
            2026, 12, 22, 12, 0, tzinfo=datetime.timezone.utc
        ),
    }
    return service, client, kwargs


def test_no_diff_requests_when_optional_details_are_disabled():
    clock = FakeClock()
    service, client, kwargs = make_fixture(clock)

    result = service.get_gitlab_commits(
        "https://gitlab.example",
        "tok-1",
        datetime.datetime(2026, 12, 22),
        "dev@example.com",
        fetch_diffs=False,
        **kwargs,
    )

    assert result["status"] == "complete"
    assert result["detail"] == "not_requested"
    assert [row["detail"] for row in result["commits"]] == ["not_requested"]
    assert not any("/diff" in call["url"] for call in client.calls)


def test_collection_finishes_before_any_optional_diff_request():
    clock = FakeClock()
    service, client, kwargs = make_fixture(clock)

    result = service.get_gitlab_commits(
        "https://gitlab.example",
        "tok-1",
        datetime.datetime(2026, 12, 22),
        "dev@example.com",
        fetch_diffs=True,
        **kwargs,
    )

    paths = [call["url"] for call in client.calls]
    diff_indexes = [index for index, path in enumerate(paths) if path.endswith("/diff")]
    assert diff_indexes, "expected one diff request"
    assert diff_indexes == [len(paths) - 1]
    assert result["detail"] == "available"
    assert result["commits"][0]["diff"] == "--- [MODIFIED] x.py ---\n+x"


def test_optional_diff_failure_retains_row_and_coverage():
    clock = FakeClock()
    service, client, kwargs = make_fixture(
        clock,
        diff_handler=lambda url: FakeResponse({"message": "boom"}, status_code=500),
    )

    result = service.get_gitlab_commits(
        "https://gitlab.example",
        "tok-1",
        datetime.datetime(2026, 12, 22),
        "dev@example.com",
        fetch_diffs=True,
        **kwargs,
    )

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["detail"] == "unavailable"
    assert len(result["commits"]) == 1
    row = result["commits"][0]
    assert row["sha"] == "c" * 40
    assert row["detail"] == "unavailable"
    assert row["diff"] == ""


# --- 004 regression coverage: T4 collector optional detail isolation --------


def _one_commit_gitlab():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    only_sha = "1" * 40
    gitlab.events.append(
        make_push_event(
            1,
            "main",
            "a" * 40,
            "3" * 40,
            "2026-12-22T09:30:00Z",
            event_id=1,
        )
    )
    gitlab.add_range(
        1,
        "a" * 40,
        "3" * 40,
        [make_commit(only_sha, message="Single optional commit")],
    )
    return gitlab, only_sha


def _two_commit_gitlab():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    first_sha = "1" * 40
    second_sha = "2" * 40
    gitlab.events.append(
        make_push_event(
            1,
            "main",
            "a" * 40,
            "3" * 40,
            "2026-12-22T09:30:00Z",
            event_id=1,
        )
    )
    gitlab.add_range(
        1,
        "a" * 40,
        "3" * 40,
        [
            make_commit(first_sha, message="First optional commit"),
            make_commit(second_sha, message="Second optional commit"),
        ],
    )
    return gitlab, first_sha, second_sha


def _terminal_detail_response():
    return FakeResponse({"message": "too many requests"}, status_code=429, headers={})


def test_terminal_throttle_in_single_commit_optional_diff_marks_detail_unavailable():
    gitlab, only_sha = _one_commit_gitlab()
    gitlab.diffs[("1", only_sha)] = _terminal_detail_response()

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [only_sha]
    assert all(row["detail"] == "unavailable" for row in result["commits"])
    assert all(row["diff"] == "" for row in result["commits"])
    assert result["detail"] == "unavailable"
    diff_paths = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_paths == [f"/api/v4/projects/1/repository/commits/{only_sha}/diff"]
    assert not any(
        gap["reason"] == "terminal throttling stop" for gap in result["gaps"]
    )


def test_multi_commit_terminal_throttle_during_dedup_fails_closed_and_omits_rows():
    gitlab, first_sha, second_sha = _two_commit_gitlab()
    gitlab.diffs[("1", first_sha)] = _terminal_detail_response()

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert result["detail"] == "available"
    assert (
        sum(
            1
            for gap in result["gaps"]
            if gap["stage"] == "content deduplication"
            and gap["reason"] == "unverified commit diff"
        )
        == 2
    )
    assert (
        sum(
            1
            for gap in result["gaps"]
            if gap["stage"] == "request limit"
            and gap["reason"] == "terminal throttling stop"
        )
        == 1
    )
    diff_paths = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_paths == [f"/api/v4/projects/1/repository/commits/{first_sha}/diff"]


def test_optional_diff_terminal_throttle_leaves_existing_incomplete_single_commit_result_unchanged():
    gitlab, only_sha = _one_commit_gitlab()
    invalid_branch = make_push_event(
        2,
        "main",
        "a" * 40,
        "9" * 40,
        "2026-12-22T09:40:00Z",
        event_id=9,
    )
    invalid_branch["push_data"]["ref"] = "refs/heads/a..b"
    gitlab.events.append(invalid_branch)
    gitlab.diffs[("1", only_sha)] = _terminal_detail_response()

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "incomplete"
    assert {gap["reason"] for gap in result["gaps"]} == {"invalid branch reference"}
    assert any(gap["scope"] == "project 2 event 9" for gap in result["gaps"])
    assert [row["sha"] for row in result["commits"]] == [only_sha]
    assert all(row["detail"] == "unavailable" for row in result["commits"])
    assert result["detail"] == "unavailable"
    diff_paths = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_paths == [f"/api/v4/projects/1/repository/commits/{only_sha}/diff"]
    assert not any(
        gap["reason"] == "terminal throttling stop" for gap in result["gaps"]
    )


def test_nonterminal_diff_decode_failure_during_dedup_omits_commit_and_keeps_verified_row():
    gitlab, first_sha, second_sha = _two_commit_gitlab()
    gitlab.diffs[("1", first_sha)] = DecodeErrorResponse()
    gitlab.diffs[("1", second_sha)] = FakeResponse(
        [
            {
                "old_path": "b.py",
                "new_path": "b.py",
                "diff": "+later-detail",
                "new_file": False,
            }
        ]
    )

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [second_sha]
    assert any(
        gap["stage"] == "content deduplication"
        and gap["scope"] == f"team/repo@main commit {first_sha[:8]}"
        and gap["reason"] == "unverified commit diff"
        for gap in result["gaps"]
    )
    row = result["commits"][0]
    assert row["detail"] == "available"
    assert "+later-detail" in row["diff"]
    assert result["detail"] == "available"
    diff_paths = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_paths == [
        f"/api/v4/projects/1/repository/commits/{first_sha}/diff",
        f"/api/v4/projects/1/repository/commits/{second_sha}/diff",
    ]


def test_reporting_omitted_skips_optional_details_but_still_deduplicates_multiple_commits():
    gitlab, first_sha, second_sha = _two_commit_gitlab()

    result = run_collect(gitlab, fetch_diffs=False)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["detail"] == "not_requested"
    assert [row["sha"] for row in result["commits"]] == [first_sha, second_sha]
    assert all(row["detail"] == "not_requested" for row in result["commits"])
    assert [call["sha"] for call in gitlab.diff_calls] == [first_sha, second_sha]
    assert all(call["params"] == {"per_page": 100} for call in gitlab.diff_calls)


def test_rendered_report_preserves_optional_detail_states_grouping_and_controls(
    tmp_path,
):
    rows = [
        {
            "repo_name": "team/one",
            "branch": "main",
            "date": "2026-12-22 09:00",
            "short_sha": "aaaa1111",
            "message": "First subject",
            "url": "https://gitlab.example/team/one/-/commit/1",
            "diff": "",
            "detail": "not_requested",
        },
        {
            "repo_name": "team/one",
            "branch": "main",
            "date": "2026-12-22 09:30",
            "short_sha": "bbbb2222",
            "message": "Second subject",
            "url": "https://gitlab.example/team/one/-/commit/2",
            "diff": "+available line",
            "detail": "available",
        },
        {
            "repo_name": "team/two",
            "branch": "feature/x",
            "date": "2026-12-22 10:00",
            "short_sha": "cccc3333",
            "message": "Third subject",
            "url": "https://gitlab.example/team/two/-/commit/3",
            "diff": "",
            "detail": "unavailable",
        },
    ]

    report_path = kuper.KuperOutput().generate_report(
        rows,
        "Detail states",
        str(tmp_path / "details.html"),
        secret="detail-token-2803",
    )
    source = report_path.read_text(encoding="utf-8")

    assert source.count("<h2>team/one</h2>") == 1
    assert source.count("<h2>team/two</h2>") == 1
    assert source.count('<details class="commit-details">') == 3
    assert "<details open" not in source
    assert source.count("<summary>Details and Diff</summary>") == 3
    assert "Diff omitted (report not requested)." in source
    assert "Optional diff available in details." in source
    assert "Optional diff unavailable for this commit." in source
    assert 'type="button">Expand all<' in source
    assert 'type="button">Collapse all<' in source

    blocks = source.split('<article class="commit">')
    assert len(blocks) == 4
    assert "Diff omitted (report not requested)." in blocks[1]
    assert "+available line" in blocks[2]
    assert "+available line" not in blocks[1]
    assert "Optional diff unavailable for this commit." in blocks[3]
