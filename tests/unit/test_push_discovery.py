import datetime

from support import FakeGitLab, FakeResponse, make_commit, make_push_event, run_collect

A = "a" * 40


def sha(char):
    return char * 40


def range_refs(gitlab):
    refs = []
    for call in gitlab.range_calls:
        before, _, after = call["ref_name"].partition("..")
        if before != after:
            refs.append(call["ref_name"])
    return refs


def test_events_use_padded_window_but_exact_utc_period_filtering():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for index, (suffix, at) in enumerate(
        [
            ("1", "2026-12-21T23:59:59Z"),
            ("2", "2026-12-22T00:00:00Z"),
            ("3", "2026-12-22T23:59:59Z"),
            ("4", "2026-12-23T00:00:00Z"),
        ]
    ):
        gitlab.events.append(
            make_push_event(1, "main", A, sha(suffix), at, event_id=index + 1)
        )
        if suffix in {"2", "3"}:
            gitlab.add_range(1, A, sha(suffix), [make_commit(sha(suffix))])

    result = run_collect(gitlab, start="2026-12-22", end="2026-12-22")

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("2"), sha("3")]
    assert [row["date"] for row in result["commits"]] == [
        "2026-12-22 00:00",
        "2026-12-22 23:59",
    ]
    events_call = next(
        call for call in gitlab.calls if call["url"].endswith("/api/v4/events")
    )
    assert events_call["params"]["after"] == "2026-12-21"
    assert events_call["params"]["before"] == "2026-12-23"
    assert range_refs(gitlab) == [f"{A}..{sha('2')}", f"{A}..{sha('3')}"]


def test_empty_page_with_next_link_is_followed():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.sequences["/api/v4/events"] = [
        FakeResponse([], links={"next": {"url": "/api/v4/events?page=2"}}),
        FakeResponse([make_push_event(1, "main", A, sha("1"), "2026-12-22T09:00:00Z")]),
    ]
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    event_calls = [
        call
        for call in gitlab.calls
        if call["url"].split("?", 1)[0].endswith("/api/v4/events")
    ]
    assert len(event_calls) == 2
    assert event_calls[1]["params"] is None


def test_repeated_events_cache_exact_range_and_preserve_distinct_ranges():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), "2026-12-22T10:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), "2026-12-22T11:00:00Z", event_id=2)
    )
    gitlab.events.append(
        make_push_event(
            1, "main", sha("1"), sha("2"), "2026-12-22T09:00:00Z", event_id=3
        )
    )
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])
    gitlab.add_range(1, sha("1"), sha("2"), [make_commit(sha("2"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    rows = {row["sha"]: row for row in result["commits"]}
    assert set(rows) == {sha("1"), sha("2")}
    assert rows[sha("1")]["date"] == "2026-12-22 10:00"
    assert len(range_refs(gitlab)) == 2
    assert result["scope"]["pairs"] == ["team/repo@main"]


def test_non_default_branch_discovery_ignores_unrelated_projects_and_default_scans():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo", default_branch="main")
    gitlab.add_project(2, "team/tagged")
    gitlab.add_project(99, "team/unrelated")
    gitlab.events.extend(
        [
            make_push_event(
                1, "feature/x", A, sha("1"), "2026-12-22T09:00:00Z", event_id=1
            ),
            make_push_event(
                2,
                None,
                A,
                sha("2"),
                "2026-12-22T09:00:00Z",
                event_id=2,
                ref_type="tag",
                ref="refs/tags/v1",
            ),
            {
                "id": 3,
                "action_name": "joined",
                "project_id": 1,
                "created_at": "2026-12-22T09:00:00Z",
            },
        ]
    )
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert [row["branch"] for row in result["commits"]] == ["feature/x"]
    assert result["scope"]["pairs"] == ["team/repo@feature/x"]
    assert result["scope"]["projects"] == ["team/repo"]
    paths = gitlab.paths()
    assert "/api/v4/projects/99" not in paths
    assert "/api/v4/projects/2" not in paths
    assert range_refs(gitlab) == [f"{A}..{sha('1')}"]
    assert not any("/repository/compare" in path for path in paths)


def test_exclusions_match_whole_paths_and_namespace_boundaries():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "group/excluded/repo")
    gitlab.add_project(2, "group/excluded-sibling/repo")
    gitlab.add_project(3, "group/excluded")
    for pid, char in [(1, "1"), (2, "2"), (3, "3")]:
        gitlab.events.append(
            make_push_event(
                pid, "main", A, sha(char), "2026-12-22T09:00:00Z", event_id=pid
            )
        )
    gitlab.add_range(2, A, sha("2"), [make_commit(sha("2"))])

    result = run_collect(gitlab, excludes=["group/excluded/"])

    assert result["status"] == "complete"
    assert [row["repo_name"] for row in result["commits"]] == [
        "group/excluded-sibling/repo"
    ]
    paths = gitlab.paths()
    assert "/api/v4/projects/1/merge_requests" not in paths
    assert "/api/v4/projects/3/merge_requests" not in paths
    assert not any(path.startswith("/api/v4/projects/1/repository") for path in paths)
    assert not any(path.startswith("/api/v4/projects/3/repository") for path in paths)
    assert "/api/v4/projects/2/repository/commits" in paths


def test_missing_branch_reference_reports_incomplete_without_compare():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1, "main", A, sha("1"), "2026-12-22T09:00:00Z", event_id=7, ref=""
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "discovery" and gap["reason"] == "missing branch reference"
        for gap in result["gaps"]
    )
    assert gitlab.range_calls == []
    for gap in result["gaps"]:
        assert gap["description"].strip()


def test_missing_or_failed_project_path_is_a_coverage_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(5, "team/no-path")
    gitlab.projects["5"].pop("path_with_namespace")
    gitlab.events.append(
        make_push_event(5, "main", A, sha("1"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(6, "main", A, sha("2"), "2026-12-22T09:00:00Z", event_id=2)
    )
    # Project 6 is unknown to the fake (404) and project 5 lacks a path.

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {(gap["stage"], gap["reason"]) for gap in result["gaps"]}
    assert ("project metadata", "missing project path") in reasons
    assert ("project metadata", "metadata unavailable") in reasons
    paths = gitlab.paths()
    assert not any(path.startswith("/api/v4/projects/5/repository") for path in paths)
    assert not any(path.startswith("/api/v4/projects/6/repository") for path in paths)
    assert "/api/v4/projects/5/merge_requests" not in paths


def test_missing_push_metadata_and_timestamp_are_gaps():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        {
            "id": 11,
            "action_name": "pushed to",
            "project_id": 1,
            "created_at": "2026-12-22T09:00:00Z",
        }
    )
    gitlab.events.append(make_push_event(1, "main", A, sha("1"), "", event_id=12))

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "missing push metadata" in reasons
    assert "missing event timestamp" in reasons
    assert result["commits"] == []


def test_non_object_activity_entry_is_a_discovery_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(None)
    gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["stage"] == "discovery" and gap["reason"] == "malformed activity entry"
    )
    assert gap["scope"] == "activity entry 1"
    assert gap["description"].strip()
