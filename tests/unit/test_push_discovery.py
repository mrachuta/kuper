import pytest
from support import (
    DecodeErrorResponse,
    FakeGitLab,
    FakeResponse,
    NullJsonResponse,
    make_commit,
    make_push_event,
    run_collect,
)

A = "a" * 40


def sha(char):
    return char * 40


def range_refs(gitlab):
    refs = []
    for call in gitlab.range_calls:
        before, _, after = call["ref_name"].partition("..")
        if before != after and str(call.get("params", {}).get("per_page")) != "1":
            refs.append(call["ref_name"])
    return refs


def reverse_refs(gitlab):
    return [call["ref_name"] for call in gitlab.reverse_range_calls]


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
    assert reverse_refs(gitlab) == [f"{sha('2')}..{A}", f"{sha('3')}..{A}"]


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
    assert reverse_refs(gitlab) == [f"{sha('1')}..{A}", f"{sha('2')}..{sha('1')}"]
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
    assert reverse_refs(gitlab) == [f"{sha('1')}..{A}"]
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


# --- 004 regression coverage: FR-006 discovery reference validation ---------


_MISSING = object()


def _event_with_ref(project_id, ref, event_id=5, at="2026-12-22T09:00:00Z"):
    event = make_push_event(
        project_id if isinstance(project_id, int) else 1,
        "main",
        A,
        sha("1"),
        at,
        event_id=event_id if isinstance(event_id, int) else 5,
    )
    event["project_id"] = project_id
    if event_id is not None:
        event["id"] = event_id
    if ref is _MISSING:
        del event["push_data"]["ref"]
    else:
        event["push_data"]["ref"] = ref
    return event


@pytest.mark.parametrize(
    "ref_value",
    [_MISSING, None, "", "   ", 123, ["feature/a"]],
)
def test_missing_branch_reference_is_discovery_gap_without_lookups(ref_value):
    gitlab = FakeGitLab()
    gitlab.add_project(9, "team/unours")
    gitlab.events.append(_event_with_ref(9, ref_value))

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "missing branch reference"
    )
    assert gap["stage"] == "discovery"
    assert gap["scope"] == "project 9 event 5"
    assert gitlab.paths() == ["/api/v4/events"]
    assert gitlab.range_calls == []


@pytest.mark.parametrize(
    "ref_value",
    [
        "refs/heads/",
        "refs/merge-requests/1/head",
        "refs/heads/a..b",
        "refs/heads/refs/heads/x",
        "refs/heads/refs/x",
        "refs/heads/refs",
        "refs/",
        "a..b",
        "-dash",
        "a//b",
        "@{-1}",
        "feature/a.lock/x",
        "bad name",
        "bad~name",
    ],
)
def test_invalid_branch_reference_is_discovery_gap_without_lookups(ref_value):
    gitlab = FakeGitLab()
    gitlab.events.append(_event_with_ref(9, ref_value))

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "invalid branch reference"
    )
    assert gap["stage"] == "discovery"
    assert gap["scope"] == "project 9 event 5"
    assert gitlab.paths() == ["/api/v4/events"]
    assert gitlab.range_calls == []


def test_raw_and_refs_heads_branch_aliases_resolve_to_the_same_branch():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "feature/a", A, sha("1"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(
            1,
            "main",
            sha("1"),
            sha("2"),
            "2026-12-22T10:00:00Z",
            event_id=2,
            ref="refs/heads/feature/a",
        )
    )
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])
    gitlab.add_range(1, sha("1"), sha("2"), [make_commit(sha("2"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [sha("1"), sha("2")]
    assert [row["branch"] for row in result["commits"]] == ["feature/a", "feature/a"]
    assert result["scope"]["pairs"] == ["team/repo@feature/a"]
    assert sorted(
        call["ref_name"]
        for call in gitlab.range_calls
        if call["ref_name"].partition("..")[0] != call["ref_name"].partition("..")[2]
        and str(call.get("params", {}).get("per_page")) != "1"
    ) == sorted([f"{A}..{sha('1')}", f"{sha('1')}..{sha('2')}"])
    assert sorted(reverse_refs(gitlab)) == sorted(
        [f"{sha('1')}..{A}", f"{sha('2')}..{sha('1')}"]
    )
    assert all(call["pid"] == "1" for call in gitlab.range_calls)


def test_tags_and_out_of_period_events_are_ignored_before_reference_checks():
    gitlab = FakeGitLab()
    tag_event = make_push_event(
        1,
        None,
        A,
        sha("1"),
        "not-a-timestamp",
        event_id=1,
        ref_type="tag",
        ref="refs/tags/v1",
    )
    tag_event["project_id"] = None
    padded_tag = make_push_event(
        2,
        None,
        A,
        sha("1"),
        "2026-12-22T09:00:00Z",
        event_id=2,
        ref="refs/tags/v2",
    )
    padded_tag["project_id"] = None
    padded_tag["push_data"]["ref"] = "  refs/tags/v2  "
    outside = make_push_event(
        3,
        None,
        A,
        sha("1"),
        "2026-12-21T23:59:59Z",
        event_id=3,
        ref="refs/merge-requests/1/head",
    )
    outside["project_id"] = None
    gitlab.events.extend([tag_event, padded_tag, outside])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []
    assert gitlab.paths() == ["/api/v4/events"]
    assert gitlab.range_calls == []


def test_reference_gap_precedence_follows_project_timestamp_metadata_branch_order():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    invalid_project = _event_with_ref(None, "refs/heads/a..b", event_id=5)
    invalid_project["created_at"] = "not-a-timestamp"
    invalid_timestamp = _event_with_ref(9, "refs/heads/a..b", event_id=6)
    invalid_timestamp["created_at"] = "not-a-timestamp"
    missing_metadata = make_push_event(
        1, "main", A, sha("1"), "2026-12-22T09:00:00Z", event_id=7
    )
    del missing_metadata["push_data"]
    missing_metadata["push_data"] = None
    gitlab.events.extend([invalid_project, invalid_timestamp, missing_metadata])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {(gap["stage"], gap["reason"]) for gap in result["gaps"]}
    assert ("discovery", "missing project reference") in reasons
    assert ("discovery", "missing event timestamp") in reasons
    assert ("discovery", "missing push metadata") in reasons
    assert not any(reason == "invalid branch reference" for _, reason in reasons)
    project_gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "missing project reference"
    )
    assert project_gap["scope"] == "event 5"
    timestamp_gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "missing event timestamp"
    )
    assert timestamp_gap["scope"] == "project 9 event 6"
    assert gitlab.paths() == ["/api/v4/events"]


@pytest.mark.parametrize(
    "project_id",
    [None, True, False, 0, -3, 1.5, "1.5", "abc", "+1", "١", "  ", "0"],
)
def test_invalid_project_ids_report_event_scoped_gap_without_lookup(project_id):
    gitlab = FakeGitLab()
    gitlab.events.append(_event_with_ref(project_id, "main", event_id=5))

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "missing project reference"
    )
    assert gap["stage"] == "discovery"
    assert gap["scope"] == "event 5"
    assert gitlab.paths() == ["/api/v4/events"]
    assert gitlab.range_calls == []


@pytest.mark.parametrize("event_id", [None, True, False, "abc", "0", -2, 1.5])
def test_unusable_event_ids_fall_back_to_activity_entry_ordinal(event_id):
    gitlab = FakeGitLab()
    event = _event_with_ref(None, "main", event_id=5)
    event["id"] = event_id

    gitlab.events.append(event)

    result = run_collect(gitlab)

    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "missing project reference"
    )
    assert gap["scope"] == "activity entry 1"
    assert gitlab.paths() == ["/api/v4/events"]


def test_equivalent_numeric_id_spellings_normalize_and_share_project_metadata():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        _event_with_ref(" 1 ", "main", event_id="007", at="2026-12-22T09:00:00Z")
    )
    gitlab.events[-1]["push_data"]["commit_to"] = sha("1")
    gitlab.events.append(
        _event_with_ref(1, "main", event_id=8, at="2026-12-22T10:00:00Z")
    )
    gitlab.events[-1]["push_data"]["commit_from"] = sha("1")
    gitlab.events[-1]["push_data"]["commit_to"] = sha("2")
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])
    gitlab.add_range(1, sha("1"), sha("2"), [make_commit(sha("2"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["project_id"] for row in result["commits"]] == ["1", "1"]
    assert [row["sha"] for row in result["commits"]] == [sha("1"), sha("2")]
    metadata_paths = [path for path in gitlab.paths() if path == "/api/v4/projects/1"]
    project_paths = [
        path for path in gitlab.paths() if path.startswith("/api/v4/projects")
    ]
    assert len(metadata_paths) == 1
    assert all(path.startswith("/api/v4/projects/1") for path in project_paths)


def test_normalized_event_ids_are_used_in_gap_scopes():
    gitlab = FakeGitLab()
    event = _event_with_ref(" 02 ", "refs/heads/a..b", event_id="007")
    gitlab.events.append(event)

    result = run_collect(gitlab)

    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "invalid branch reference"
    )
    assert gap["scope"] == "project 2 event 7"


def test_metadata_unavailable_and_missing_project_path_prevent_downstream_reads():
    gitlab = FakeGitLab()
    gitlab.add_project(7, "team/blank-path")
    gitlab.projects["7"]["path_with_namespace"] = "   "
    gitlab.add_project(8, "team/unavailable")
    gitlab.overrides["/api/v4/projects/8"] = DecodeErrorResponse()
    gitlab.add_project(9, "team/empty")
    gitlab.projects["9"].pop("path_with_namespace")
    for pid, char in [(7, "7"), (8, "8"), (9, "9")]:
        gitlab.events.append(
            make_push_event(
                pid,
                "main",
                A,
                sha(char),
                "2026-12-22T09:00:00Z",
                event_id=pid,
            )
        )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    reasons = {(gap["stage"], gap["reason"]) for gap in result["gaps"]}
    assert ("project metadata", "metadata unavailable") in reasons
    assert ("project metadata", "missing project path") in reasons
    paths = gitlab.paths()
    for pid in (7, 8, 9):
        assert not any(
            path.startswith(f"/api/v4/projects/{pid}/repository") for path in paths
        )
    availability_gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "metadata unavailable"
    )
    assert "parser excerpt" not in availability_gap["description"]


def test_invalid_branch_event_does_not_hide_independently_verified_sibling():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, sha("1"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(_event_with_ref(9, "refs/heads/a..b", event_id=2))
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert any(
        gap["reason"] == "invalid branch reference" and "event 2" in gap["scope"]
        for gap in result["gaps"]
    )
    assert not any(path.startswith("/api/v4/projects/9") for path in gitlab.paths())


# --- 004 convergence T029: malformed explicit next entries mean incomplete --


@pytest.mark.parametrize(
    "links, fragment",
    [
        ({"next": None}, "malformed"),
        ({"next": {"url": "/api/v4/events?page=" + "9" * 5000}}, "page position"),
    ],
)
def test_malformed_or_oversized_events_continuation_is_incomplete(links, fragment):
    gitlab = FakeGitLab()
    gitlab.sequences["/api/v4/events"] = [FakeResponse([], links=links)]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "push activity unavailable"
    )
    assert gap["stage"] == "activity"
    assert gap["scope"] == "https://gitlab.example events"
    assert fragment in gap["description"]
    assert len(gitlab.calls) == 1
    assert gitlab.paths() == ["/api/v4/events"]


# --- 004 convergence T031: interior refs branch components stay valid -------


def test_interior_refs_branch_component_is_valid_and_aliases_normalize():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1, "feature/refs/x", A, sha("1"), "2026-12-22T09:00:00Z", event_id=1
        )
    )
    gitlab.events.append(
        make_push_event(
            1,
            "feature/refs/x",
            sha("1"),
            sha("2"),
            "2026-12-22T10:00:00Z",
            event_id=2,
            ref="refs/heads/feature/refs/x",
        )
    )
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])
    gitlab.add_range(1, sha("1"), sha("2"), [make_commit(sha("2"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["branch"] for row in result["commits"]] == [
        "feature/refs/x",
        "feature/refs/x",
    ]
    assert result["scope"]["pairs"] == ["team/repo@feature/refs/x"]
    assert all(call["pid"] == "1" for call in gitlab.range_calls)


# --- 004 convergence T032: arbitrarily long ASCII decimal project IDs -------


def test_arbitrarily_long_ascii_decimal_project_id_normalizes_without_error():
    huge = "9" * 5000
    project_id = "000" + huge
    gitlab = FakeGitLab()
    gitlab.add_project(huge, "team/huge")
    gitlab.events.append(_event_with_ref(project_id, "main", event_id=5))
    gitlab.add_range(huge, A, sha("1"), [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert result["commits"][0]["project_id"] == huge
    assert f"/api/v4/projects/{huge}" in gitlab.paths()
    assert any(call["pid"] == huge for call in gitlab.range_calls)


def test_all_zero_long_decimal_project_id_is_missing_project_reference():
    gitlab = FakeGitLab()
    gitlab.events.append(_event_with_ref("0" * 5000, "main", event_id=5))

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "missing project reference"
    )
    assert gap["scope"] == "event 5"
    assert gitlab.paths() == ["/api/v4/events"]


# --- 004 convergence T034: overflowing UTC timestamp conversion -------------

_OVERFLOWING_TIMESTAMPS = [
    "0001-01-01T00:00:00+14:00",
    "0001-01-01T00:00:00+23:59",
    "9999-12-31T23:59:59-14:00",
    "9999-12-31T23:59:59-23:59",
]


@pytest.mark.parametrize("at", _OVERFLOWING_TIMESTAMPS)
def test_overflowing_timestamp_is_missing_timestamp_gap_without_traceback(at):
    gitlab = FakeGitLab()
    gitlab.add_project(9, "team/unours")
    gitlab.events.append(_event_with_ref(9, "main", event_id=5, at=at))

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "missing event timestamp"
    )
    assert gap["stage"] == "discovery"
    assert gap["scope"] == "project 9 event 5"
    assert "usable timestamp" in gap["description"]
    assert gitlab.paths() == ["/api/v4/events"]
    assert gitlab.range_calls == []


def test_overflowing_timestamp_preserves_independently_verified_sibling():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    overflowing = _event_with_ref(
        1,
        "main",
        event_id=6,
        at="9999-12-31T23:59:59-14:00",
    )
    verified = _event_with_ref(
        1,
        "main",
        event_id=7,
        at="2026-12-22T09:00:00Z",
    )
    gitlab.events.extend([overflowing, verified])
    gitlab.add_range(1, A, sha("1"), [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert [gap["reason"] for gap in result["gaps"]] == ["missing event timestamp"]
    gap = result["gaps"][0]
    assert gap["scope"] == "project 1 event 6"
    assert "/api/v4/projects/1" in gitlab.paths()
    assert len(range_refs(gitlab)) == 1
    assert range_refs(gitlab)[0] == f"{A}..{sha('1')}"
    assert reverse_refs(gitlab) == [f"{sha('1')}..{A}"]
