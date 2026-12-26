import pytest
from support import (
    DecodeErrorResponse,
    FakeClock,
    FakeGitLab,
    FakeResponse,
    NullJsonResponse,
    make_commit,
    make_push_event,
    make_real_response,
    run_collect,
)

A = "a" * 40
B = "b" * 40
C = "c" * 40
D = "d" * 40
ZERO = "0" * 40


def sha(char):
    return char * 40


def range_calls(gitlab):
    return [
        call
        for call in gitlab.range_calls
        if call["ref_name"].partition("..")[0] != call["ref_name"].partition("..")[2]
        and str(call.get("params", {}).get("per_page")) != "1"
    ]


def reverse_calls(gitlab):
    return list(gitlab.reverse_range_calls)


def test_multi_commit_ordinary_update_reports_only_eligible_authors():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z"))
    gitlab.add_range(
        1,
        A,
        B,
        [
            make_commit(sha("1")),
            make_commit(sha("2"), email="colleague@example.com"),
            make_commit(sha("3")),
        ],
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [sha("1"), sha("3")]
    assert all(row["branch"] == "main" for row in result["commits"])
    assert all(row["repo_name"] == "team/repo" for row in result["commits"])
    assert all(row["date"] == "2026-12-22 09:00" for row in result["commits"])


def test_old_authored_commit_uses_observed_push_date_and_other_period_has_zero():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(make_push_event(1, "main", A, B, "2026-12-22T12:00:00Z"))
    gitlab.events.append(make_push_event(1, "main", C, D, "2026-12-23T00:00:01Z"))
    gitlab.add_range(
        1,
        A,
        B,
        [make_commit(sha("1"), created_at="2026-11-30T08:00:00Z")],
    )

    december = run_collect(
        gitlab, start="2026-12-22", end="2026-12-22", now="2026-12-23T01:00:00Z"
    )
    november = run_collect(
        gitlab, start="2026-11-30", end="2026-11-30", now="2026-12-23T01:00:00Z"
    )

    assert december["status"] == "complete"
    assert [row["sha"] for row in december["commits"]] == [sha("1")]
    assert december["commits"][0]["date"] == "2026-12-22 12:00"
    assert november["status"] == "complete"
    assert november["commits"] == []
    assert november["gaps"] == []


def test_repeated_and_distinct_ranges_preserve_earliest_timestamps_and_cache_lookups():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.extend(
        [
            make_push_event(1, "main", A, B, "2026-12-22T08:00:00Z", event_id=1),
            make_push_event(1, "main", A, B, "2026-12-22T10:00:00Z", event_id=2),
            make_push_event(1, "main", B, C, "2026-12-22T09:00:00Z", event_id=3),
        ]
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1")), make_commit(sha("2"))])
    gitlab.add_range(1, B, C, [make_commit(sha("3"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    rows = {row["sha"]: row for row in result["commits"]}
    assert set(rows) == {sha("1"), sha("2"), sha("3")}
    assert rows[sha("1")]["date"] == "2026-12-22 08:00"
    assert rows[sha("2")]["date"] == "2026-12-22 08:00"
    assert rows[sha("3")]["date"] == "2026-12-22 09:00"
    assert len(range_calls(gitlab)) == 2
    assert [call["ref_name"] for call in reverse_calls(gitlab)] == [
        f"{B}..{A}",
        f"{C}..{B}",
    ]
    assert all(call["params"]["per_page"] == 1 for call in reverse_calls(gitlab))


def test_bulk_push_with_missing_ref_is_unresolved_not_broad_scan():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1, None, A, B, "2026-12-22T09:00:00Z", ref="", commit_count=5, event_id=8
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "discovery"
        and gap["reason"] == "missing branch reference"
        and "event 8" in gap["scope"]
        for gap in result["gaps"]
    )
    assert gitlab.range_calls == []


def test_creation_with_missing_commit_object_is_gap_and_does_not_scan_ancestry():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            ZERO,
            B,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "push evidence"
        and gap["reason"] == "unverified branch creation"
        for gap in result["gaps"]
    )
    assert gitlab.range_calls == []
    assert probe_calls(gitlab) == []
    assert gitlab.commit_reads == [{"pid": "1", "sha": B, "params": {"stats": "false"}}]
    assert gitlab.paths() == [
        "/api/v4/events",
        "/api/v4/projects/1",
        f"/api/v4/projects/1/repository/commits/{B}",
    ]


@pytest.mark.parametrize("after", [ZERO, None])
def test_confirmed_branch_deletion_adds_no_commits_and_no_gap(after):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/old",
            A,
            after,
            "2026-12-22T09:00:00Z",
            action="removed",
            event_id=6,
            commit_count=0,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []
    assert result["scope"]["pairs"] == ["team/repo@feature/old"]
    assert gitlab.range_calls == []


def test_rewrite_and_contradictory_range_metadata_are_gaps():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", D, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.ranges[("1", D, B)] = (404, {"message": "not found"})
    gitlab.events.append(
        make_push_event(1, "main", A, ZERO, "2026-12-22T09:30:00Z", event_id=2)
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "unverified push range" in reasons
    assert "missing after commit" in reasons


def test_range_server_failures_are_unresolved_gaps_without_broad_scan():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", B, C, "2026-12-22T09:05:00Z", event_id=2)
    )
    gitlab.ranges[("1", A, B)] = (500, {"message": "boom"})
    gitlab.ranges[("1", B, C)] = (404, {"message": "not found"})

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    scopes = {gap["scope"] for gap in result["gaps"]}
    assert "team/repo@main event 1" in scopes
    assert "team/repo@main event 2" in scopes
    descriptions = " ".join(gap["description"] for gap in result["gaps"])
    assert "HTTP 500" in descriptions
    assert "HTTP 404" in descriptions


def test_late_page_failure_never_reports_partial_results_as_complete():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.sequences["/api/v4/events"] = [
        FakeResponse(
            [make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z")],
            links={"next": {"url": "/api/v4/events?page=2"}},
        ),
        FakeResponse({"message": "boom"}, status_code=500),
    ]
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(gap["stage"] == "activity" for gap in result["gaps"])
    assert gitlab.range_calls == []


def test_separately_verified_empty_result_is_complete_zero():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []


# --- Convergence regressions T026/T027/T030/T031 (range semantics) ---------


def test_unverified_creation_with_mr_evidence_keeps_gap_and_no_rows():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            ZERO,
            B,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
        )
    )
    original = sha("1")
    gitlab.add_mr(
        1,
        7,
        source_branch="feature/new",
        target_branch="main",
        sha=B,
        commits=[make_commit(original)],
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(gap["reason"] == "unverified branch creation" for gap in result["gaps"])
    assert not any("/merge_requests/7/commits" in path for path in gitlab.paths())
    assert gitlab.range_calls == []


def test_failed_range_with_mr_evidence_keeps_gap_instead_of_mr_fallback():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "feature/x", A, B, "2026-12-22T09:00:00Z", event_id=4)
    )
    gitlab.ranges[("1", A, B)] = (404, {"message": "not found"})
    original = sha("1")
    gitlab.add_mr(
        1,
        5,
        source_branch="feature/x",
        target_branch="main",
        sha=B,
        commits=[make_commit(original)],
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(gap["reason"] == "unverified push range" for gap in result["gaps"])
    assert not any("/merge_requests/5/commits" in path for path in gitlab.paths())
    assert not any(
        path == "/api/v4/projects/1/merge_requests" for path in gitlab.paths()
    )


def test_push_range_uses_direct_revision_range_and_no_compare_or_diff_when_off():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    direct_commit = make_commit(sha("1"))
    leaked_by_merge_base = make_commit(sha("8"))
    gitlab.add_range(1, A, B, [direct_commit])

    result = run_collect(gitlab, fetch_diffs=False)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert leaked_by_merge_base["id"] not in str(result["commits"])
    assert [call["ref_name"] for call in range_calls(gitlab)] == [f"{A}..{B}"]
    assert [call["ref_name"] for call in reverse_calls(gitlab)] == [f"{B}..{A}"]
    paths = gitlab.paths()
    assert not any("/repository/compare" in path for path in paths)
    assert not any(path.endswith("/diff") for path in paths)
    assert result["detail"] == "not_requested"


def test_divergent_rewritten_history_reports_only_direct_range_commits():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    old_tip = sha("f")
    rewritten_tip = sha("e")
    gitlab.events.append(
        make_push_event(
            1, "main", old_tip, rewritten_tip, "2026-12-22T09:00:00Z", event_id=2
        )
    )
    rewritten_commit = make_commit(sha("7"))
    dropped_commit = make_commit(sha("8"))
    gitlab.add_range(1, old_tip, rewritten_tip, [rewritten_commit])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("7")]
    assert dropped_commit["id"] not in str(result["commits"])
    assert [call["ref_name"] for call in range_calls(gitlab)] == [
        f"{old_tip}..{rewritten_tip}"
    ]
    assert [call["ref_name"] for call in reverse_calls(gitlab)] == [
        f"{rewritten_tip}..{old_tip}"
    ]
    assert not any("/repository/compare" in path for path in gitlab.paths())


def test_unsupported_revision_range_api_reports_compatibility_gap_not_compare():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.unsupported_range = True
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(gap["reason"] == "push range API unsupported" for gap in result["gaps"])
    assert range_calls(gitlab) == []
    assert len(gitlab.range_calls) == 1  # only the capability probe
    assert not any("/repository/compare" in path for path in gitlab.paths())


def test_range_entry_validation_records_gaps_for_malformed_entries_and_identifiers():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=3)
    )
    valid = make_commit(sha("1"))
    missing_author = make_commit(sha("4"))
    missing_author["author_email"] = ""
    gitlab.add_range(
        1,
        A,
        B,
        [
            valid,
            "not-an-object",
            make_commit("short123"),
            missing_author,
            make_commit(sha("5"), email="colleague@example.com"),
        ],
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "malformed commit entry" in reasons
    assert "invalid full commit identifier" in reasons
    assert "missing author identity" in reasons
    assert all("team/repo@main event 3" == gap["scope"] for gap in result["gaps"])


def test_event_before_and_after_identifiers_must_be_full_or_zero():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, "short-after", "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", "bad-before", B, "2026-12-22T09:05:00Z", event_id=2)
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "invalid after commit identifier" in reasons
    assert "invalid before commit identifier" in reasons
    assert gitlab.range_calls == []


def test_malformed_commit_classification_response_is_incomplete_not_counted():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])
    gitlab.commit_mrs[("1", sha("1"))] = ["not-an-object"]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "commit classification"
        and gap["reason"] == "malformed classification response"
        for gap in result["gaps"]
    )


# --- Convergence regressions T028 (terminal throttling stops the run) -------


def test_terminal_throttle_preserves_prior_rows_and_stops_all_later_requests():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "team/other")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(2, "main", A, C, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])
    gitlab.ranges[("2", A, C)] = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert result["commits"][0]["detail"] == "unavailable"
    assert result["commits"][0]["diff"] == ""
    assert any(
        gap["stage"] == "request limit" and gap["reason"] == "terminal throttling stop"
        for gap in result["gaps"]
    )
    paths = gitlab.paths()
    assert not any(path.endswith("/diff") for path in paths)
    assert paths[-1] == "/api/v4/projects/2/repository/commits"


def test_terminal_throttle_during_single_commit_optional_diff_preserves_complete_coverage():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])
    gitlab.diffs[("1", sha("1"))] = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert all(row["detail"] == "unavailable" for row in result["commits"])
    assert result["detail"] == "unavailable"
    diff_urls = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_urls == [f"/api/v4/projects/1/repository/commits/{sha('1')}/diff"]
    assert not any(
        gap["reason"] == "terminal throttling stop" for gap in result["gaps"]
    )
    assert gitlab.paths()[-1].endswith(f"/commits/{sha('1')}/diff")


def test_multi_commit_terminal_throttle_during_dedup_stops_reads_and_fails_closed():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1")), make_commit(sha("2"))])
    gitlab.diffs[("1", sha("1"))] = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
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
    diff_urls = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_urls == [f"/api/v4/projects/1/repository/commits/{sha('1')}/diff"]


def test_optional_diff_terminal_throttle_does_not_mask_existing_required_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            ZERO,
            B,
            "2026-12-22T08:00:00Z",
            action="created",
            event_id=1,
        )
    )
    gitlab.events.append(
        make_push_event(1, "main", A, C, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, C, [make_commit(sha("1"))])
    gitlab.diffs[("1", sha("1"))] = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "incomplete"
    assert result["gaps"]
    assert {gap["reason"] for gap in result["gaps"]} == {"unverified branch creation"}
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert result["commits"][0]["detail"] == "unavailable"
    assert result["detail"] == "unavailable"


def test_non_mr_multi_parent_merge_commit_is_excluded_with_parent_evidence():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    merge_commit = make_commit(sha("1"), parent_ids=["a" * 40, "b" * 40])
    ordinary_commit = make_commit(sha("2"), parent_ids=["a" * 40])
    gitlab.add_range(1, A, B, [merge_commit, ordinary_commit])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [sha("2")]


@pytest.mark.parametrize(
    "parent_ids",
    ["missing", "not-a-list", ["a" * 40, "short"]],
)
def test_ambiguous_merge_parent_evidence_reports_incomplete_gap(parent_ids):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit = make_commit(sha("1"))
    if parent_ids == "missing":
        commit.pop("parent_ids", None)
    else:
        commit["parent_ids"] = parent_ids
    gitlab.add_range(1, A, B, [commit])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "commit classification"
        and gap["reason"] == "ambiguous merge parent evidence"
        for gap in result["gaps"]
    )
    assert not any("/merge_requests" in path for path in gitlab.paths())


def test_late_page_failure_in_commit_range_is_unresolved_not_partial():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    next_url = f"/api/v4/projects/1/repository/commits?page=2&ref_name={A}..{B}"
    gitlab.range_sequences[("1", A, B)] = [
        FakeResponse([make_commit(sha("1"))], links={"next": {"url": next_url}}),
        FakeResponse({"message": "boom"}, status_code=500),
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["reason"] == "unverified push range" and "HTTP 500" in gap["description"]
        for gap in result["gaps"]
    )
    assert len(range_calls(gitlab)) == 2


def test_invalid_author_email_entry_is_gap_not_silent_drop():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"), email="not-an-email")])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(gap["reason"] == "missing author identity" for gap in result["gaps"])


def test_collector_reports_effective_omitted_cutoff_and_all_accepted_authors():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", B, C, "2026-12-22T12:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"), email="alias@work.example")])

    result = run_collect(
        gitlab,
        start="2026-12-22",
        end=None,
        now="2026-12-22T11:15:30Z",
        aliases=["alias@work.example"],
    )

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("1")]
    assert result["period"]["end_at"] is None
    assert result["period"]["cutoff"] == "2026-12-22T11:15:30+00:00"
    assert result["period"]["end"] == "2026-12-22"
    assert result["scope"]["authors"] == [
        "dev@example.com",
        "alias@work.example",
    ]
    assert result["scope"]["aliases"] == ["alias@work.example"]


@pytest.mark.parametrize(
    "after,count,action_name",
    [
        (B, 0, None),
        (ZERO, 2, None),
        (ZERO, 0, "pushed to"),
    ],
)
def test_contradictory_deletion_evidence_is_scoped_gap(after, count, action_name):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    event = make_push_event(
        1,
        "feature/old",
        A,
        after,
        "2026-12-22T09:00:00Z",
        action="removed",
        event_id=8,
        commit_count=count,
    )
    if action_name is not None:
        event["action_name"] = action_name
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "push evidence"
        and gap["reason"] == "contradictory deletion evidence"
        and "event 8" in gap["scope"]
        for gap in result["gaps"]
    )
    assert gitlab.range_calls == []


@pytest.mark.parametrize(
    "before_value,remove_commit_count",
    [(None, False), ("0" * 40, False), ("not-a-full-sha", False), (A, True)],
)
def test_insufficient_deletion_metadata_is_scoped_gap(
    before_value, remove_commit_count
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    event = make_push_event(
        1,
        "feature/old",
        before_value,
        None,
        "2026-12-22T09:00:00Z",
        action="removed",
        event_id=11,
        commit_count=0,
    )
    if remove_commit_count:
        del event["push_data"]["commit_count"]
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "push evidence"
        and gap["reason"] == "insufficient deletion evidence"
        and "event 11" in gap["scope"]
        for gap in result["gaps"]
    )
    assert gitlab.range_calls == []


# --- 004 regression coverage: R1-R4/R6 range capability and caching ----------


def probe_calls(gitlab):
    return [
        call
        for call in gitlab.range_calls
        if call["ref_name"].partition("..")[0] == call["ref_name"].partition("..")[2]
    ]


def test_probe_runs_once_and_exact_ranges_are_direct_for_compatible_instance():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "team/other")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(2, "main", A, C, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])
    gitlab.add_range(2, A, C, [make_commit(sha("2"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert sorted(row["sha"] for row in result["commits"]) == [sha("1"), sha("2")]
    assert result["gaps"] == []
    assert len(probe_calls(gitlab)) == 1
    assert probe_calls(gitlab)[0] == {
        "pid": "1",
        "ref_name": f"{A}..{A}",
        "params": {"ref_name": f"{A}..{A}", "per_page": 1},
    }
    assert sorted(call["ref_name"] for call in range_calls(gitlab)) == sorted(
        [f"{A}..{B}", f"{A}..{C}"]
    )
    assert sorted(call["ref_name"] for call in reverse_calls(gitlab)) == sorted(
        [f"{B}..{A}", f"{C}..{A}"]
    )
    assert not any("/repository/compare" in path for path in gitlab.paths())
    assert sorted(call["sha"] for call in gitlab.diff_calls) == sorted(
        [sha("1"), sha("2")]
    )
    assert all(call["params"] == {"per_page": 100} for call in gitlab.diff_calls)


def test_multipage_nonempty_probe_is_unsupported_once_and_no_actual_range_reads():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "team/other")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(2, "main", A, C, "2026-12-22T10:00:00Z", event_id=2)
    )
    probe_path = "/api/v4/projects/1/repository/commits"
    gitlab.range_sequences[("1", A, A)] = [
        FakeResponse([], links={"next": {"url": f"{probe_path}?page=2"}}),
        FakeResponse([make_commit(sha("9"))]),
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    capability = [
        gap
        for gap in result["gaps"]
        if gap["stage"] == "push evidence"
        and gap["reason"] == "push range API unsupported"
    ]
    assert len(capability) == 1
    assert capability[0]["scope"] == "push range capability"
    unverifiable_scopes = {
        gap["scope"]
        for gap in result["gaps"]
        if gap["reason"] == "push range unverifiable"
    }
    assert unverifiable_scopes == {
        "team/repo@main event 1",
        "team/other@main event 2",
    }
    assert range_calls(gitlab) == []
    assert len(probe_calls(gitlab)) == 2
    assert all(call["pid"] == "1" for call in probe_calls(gitlab))
    assert not any(
        path.startswith("/api/v4/projects/2/repository") for path in gitlab.paths()
    )
    assert not any("/repository/compare" in path for path in gitlab.paths())


@pytest.mark.parametrize(
    "name,probe_responses,expected_probe_calls",
    [
        ("http", [FakeResponse({"message": "boom"}, status_code=500)], 1),
        ("decode", [DecodeErrorResponse()], 1),
        ("non_list_object", [FakeResponse({"unexpected": "object"})], 1),
        ("non_list_null", [NullJsonResponse()], 1),
        (
            "bad_continuation",
            [
                FakeResponse(
                    [],
                    links={"next": {"url": "https://evil.example/steal"}},
                )
            ],
            1,
        ),
        (
            "late_http",
            [
                FakeResponse([], links={"next": {"url": "?page=2"}}),
                FakeResponse({"message": "boom"}, status_code=500),
            ],
            2,
        ),
        (
            "late_decode",
            [
                FakeResponse([], links={"next": {"url": "?page=2"}}),
                DecodeErrorResponse(),
            ],
            2,
        ),
        (
            "late_non_list",
            [
                FakeResponse([], links={"next": {"url": "?page=2"}}),
                NullJsonResponse(),
            ],
            2,
        ),
        (
            "late_bad_continuation",
            [
                FakeResponse([], links={"next": {"url": "?page=2"}}),
                FakeResponse(
                    [],
                    links={"next": {"url": "/api/v4/other?page=3"}},
                ),
            ],
            2,
        ),
    ],
)
def test_failed_probe_maps_unavailable_on_first_or_later_page(
    name, probe_responses, expected_probe_calls
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])
    gitlab.range_sequences[("1", A, A)] = [response for response in probe_responses]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete", name
    assert result["commits"] == [], name
    reasons = [gap["reason"] for gap in result["gaps"]]
    assert "push range API unavailable" in reasons, name
    assert "push range API unsupported" not in reasons, name
    assert reasons.count("push range API unavailable") == 1, name
    assert {
        gap["scope"]
        for gap in result["gaps"]
        if gap["reason"] == "push range unverifiable"
    } == {"team/repo@main event 1"}
    assert len(probe_calls(gitlab)) == expected_probe_calls, name
    assert range_calls(gitlab) == [], name
    assert len(gitlab.calls) >= expected_probe_calls
    assert not any("/repository/compare" in path for path in gitlab.paths())
    assert not any(
        path == "/api/v4/projects/1/merge_requests" for path in gitlab.paths()
    )
    assert not any(
        "/merge_requests/" in path and path.endswith("/commits")
        for path in gitlab.paths()
    )
    assert all(
        call["url"].startswith("https://gitlab.example/") for call in gitlab.calls
    )


def test_divergent_and_verified_empty_direct_ranges_avoid_merge_base_rows():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    old_tip = sha("f")
    rewritten_tip = sha("e")
    gitlab.events.append(
        make_push_event(
            1, "main", old_tip, rewritten_tip, "2026-12-22T09:00:00Z", event_id=2
        )
    )
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T10:00:00Z", event_id=3)
    )
    gitlab.add_range(1, old_tip, rewritten_tip, [make_commit(sha("7"))])
    gitlab.add_range(1, A, B, [])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("7")]
    assert result["gaps"] == []
    assert sorted(call["ref_name"] for call in range_calls(gitlab)) == sorted(
        [f"{old_tip}..{rewritten_tip}", f"{A}..{B}"]
    )
    assert sorted(call["ref_name"] for call in reverse_calls(gitlab)) == sorted(
        [f"{rewritten_tip}..{old_tip}", f"{B}..{A}"]
    )


def test_late_range_failure_discards_partial_rows_and_cached_failure_is_reused():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T10:00:00Z", event_id=2)
    )
    range_path = "/api/v4/projects/1/repository/commits"
    gitlab.range_sequences[("1", A, B)] = [
        FakeResponse(
            [make_commit(sha("1"))],
            links={"next": {"url": f"{range_path}?page=2&ref_name={A}..{B}"}},
        ),
        FakeResponse({"message": "boom"}, status_code=500),
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert [call["ref_name"] for call in range_calls(gitlab)] == [
        f"{A}..{B}",
        f"{A}..{B}",
    ]
    assert len(gitlab.range_calls) == 3
    unverified = {
        gap["scope"]: gap["description"]
        for gap in result["gaps"]
        if gap["reason"] == "unverified push range"
    }
    assert set(unverified) == {
        "team/repo@main event 1",
        "team/repo@main event 2",
    }
    assert all("HTTP 500" in description for description in unverified.values())
    assert not any("/repository/compare" in path for path in gitlab.paths())


def test_probe_unavailable_with_mr_evidence_never_falls_back_to_mr_attribution():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    original = sha("1")
    gitlab.events.append(
        make_push_event(1, "feature/x", A, B, "2026-12-22T09:00:00Z", event_id=4)
    )
    gitlab.range_sequences[("1", A, A)] = [
        FakeResponse({"message": "boom"}, status_code=500)
    ]
    gitlab.add_mr(
        1,
        5,
        source_branch="feature/x",
        target_branch="main",
        sha=B,
        commits=[make_commit(original)],
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "push range API unavailable" in reasons
    assert "push range unverifiable" in reasons
    paths = gitlab.paths()
    assert "/api/v4/projects/1/merge_requests" not in paths
    assert not any("/merge_requests/5/commits" in path for path in paths)
    assert not any(path.endswith("/diff") for path in paths)
    assert not any("/repository/compare" in path for path in paths)


# --- 004 regression coverage: R5 equal-tip evidence --------------------------


@pytest.mark.parametrize("mode", ["absent", "zero", "case_only", "unsupported_only"])
def test_equal_valid_tips_with_absent_or_zero_count_verify_zero_without_reads(mode):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    if mode == "case_only":
        event = make_push_event(
            1,
            "main",
            "A" * 40,
            "a" * 40,
            "2026-12-22T09:00:00Z",
            event_id=1,
        )
        del event["push_data"]["commit_count"]
    else:
        count = 0 if mode in {"zero", "unsupported_only"} else 1
        event = make_push_event(
            1,
            "main",
            A,
            A,
            "2026-12-22T09:00:00Z",
            event_id=1,
            commit_count=count,
        )
        if mode in {"absent", "unsupported_only"}:
            del event["push_data"]["commit_count"]
    if mode == "unsupported_only":
        gitlab.unsupported_range = True
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []
    assert gitlab.paths() == ["/api/v4/events", "/api/v4/projects/1"]
    assert not any(
        path.startswith("/api/v4/projects/1/repository") for path in gitlab.paths()
    )


@pytest.mark.parametrize("count", [None, True, False, "0", 0.0, 1.5, 1, -1])
def test_equal_valid_tips_with_other_declared_count_is_contradictory_gap(count):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    event = make_push_event(
        1,
        "main",
        A,
        A,
        "2026-12-22T09:00:00Z",
        event_id=7,
        commit_count=count,
    )
    assert "commit_count" in event["push_data"]
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert result["gaps"]
    gap = next(
        item
        for item in result["gaps"]
        if item["reason"] == "contradictory equal-tip evidence"
    )
    assert gap["stage"] == "push evidence"
    assert gap["scope"] == "team/repo@main event 7"
    assert gap["description"].strip()
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []
    assert not any(
        path.startswith("/api/v4/projects/1/repository") for path in gitlab.paths()
    )


@pytest.mark.parametrize(
    "before,after,expected_reason",
    [
        (ZERO, ZERO, "missing after commit"),
        ("z" * 40, "z" * 40, "invalid after commit identifier"),
        (A, "z" * 40, "invalid after commit identifier"),
    ],
)
def test_malformed_or_zero_equal_tips_use_existing_tip_rules(
    before, after, expected_reason
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    event = make_push_event(
        1, "main", before, after, "2026-12-22T09:00:00Z", event_id=1
    )
    del event["push_data"]["commit_count"]
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert expected_reason in reasons
    assert "contradictory equal-tip evidence" not in reasons
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []


def test_deletion_precedence_beats_equal_tip_count_comparison():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    event = make_push_event(
        1,
        "feature/old",
        A,
        A,
        "2026-12-22T09:00:00Z",
        action="removed",
        event_id=8,
        commit_count=0,
    )
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "contradictory deletion evidence" in reasons
    assert "contradictory equal-tip evidence" not in reasons
    assert range_calls(gitlab) == []


def test_equal_tip_event_is_independent_of_a_prior_unsupported_probe():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.unsupported_range = True
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T08:00:00Z", event_id=1)
    )
    equal_event = make_push_event(1, "main", C, C, "2026-12-22T09:00:00Z", event_id=2)
    del equal_event["push_data"]["commit_count"]
    gitlab.events.append(equal_event)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "push range API unsupported" in reasons
    assert "push range unverifiable" in reasons
    assert "contradictory equal-tip evidence" not in reasons
    assert all("event 2" not in gap["scope"] for gap in result["gaps"])
    assert len(probe_calls(gitlab)) == 1
    assert range_calls(gitlab) == []
    assert not any(
        path.startswith("/api/v4/projects/1/repository/commits/")
        for path in gitlab.paths()
    )


# --- 004 convergence T029: malformed explicit next entries mean incomplete --


def test_malformed_explicit_probe_next_entry_is_unavailable_not_verified_empty():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])
    gitlab.range_sequences[("1", A, A)] = [FakeResponse([], links={"next": {}})]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "push range API unavailable" in reasons
    assert "push range API unsupported" not in reasons
    assert "push range unverifiable" in reasons
    assert len(probe_calls(gitlab)) == 1
    assert range_calls(gitlab) == []
    assert not any("/repository/compare" in path for path in gitlab.paths())


def test_malformed_explicit_range_next_entry_is_incomplete_not_verified_empty():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.range_sequences[("1", A, B)] = [
        FakeResponse([], links={"next": {"url": ""}})
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "unverified push range"
    )
    assert gap["scope"] == "team/repo@main event 1"
    assert "malformed" in gap["description"]
    assert len(range_calls(gitlab)) == 1
    assert len(probe_calls(gitlab)) == 1
    assert not any(
        gap["reason"] == "push range API unsupported" for gap in result["gaps"]
    )


# --- 004 convergence T033: oversized numeric pagination positions ------------


def test_oversized_probe_page_position_is_typed_incomplete_with_no_further_reads():
    huge_page = "9" * 5000
    probe_path = "/api/v4/projects/1/repository/commits"
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])
    gitlab.range_sequences[("1", A, A)] = [
        FakeResponse(
            [],
            links={"next": {"url": f"{probe_path}?page={huge_page}"}},
        )
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "push range API unavailable" in reasons
    assert "push range API unsupported" not in reasons
    assert "push range unverifiable" in reasons
    assert "page position" in next(
        gap["description"]
        for gap in result["gaps"]
        if gap["reason"] == "push range API unavailable"
    )
    assert len(probe_calls(gitlab)) == 1
    assert range_calls(gitlab) == []
    assert len(gitlab.calls) == 3


def test_oversized_range_page_position_is_unverified_not_verified_empty():
    huge_page = "9" * 5000
    range_path = "/api/v4/projects/1/repository/commits"
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.range_sequences[("1", A, B)] = [
        FakeResponse(
            [],
            links={"next": {"url": f"{range_path}?page={huge_page}"}},
        )
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap for gap in result["gaps"] if gap["reason"] == "unverified push range"
    )
    assert gap["scope"] == "team/repo@main event 1"
    assert "page position" in gap["description"]
    assert len(range_calls(gitlab)) == 1
    assert len(probe_calls(gitlab)) == 1
    assert len(gitlab.calls) == 4


# --- 004 convergence T035-T039: Link semantics across probe and range -------


@pytest.mark.parametrize("kind", ["probe", "range"])
def test_real_response_multivalued_link_follows_to_nonempty_later_page(kind):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    path = "/api/v4/projects/1/repository/commits"
    header = f'<{path}?page=2>; rel="next last"'
    if kind == "probe":
        gitlab.add_range(1, A, B, [make_commit(sha("1"))])
        gitlab.range_sequences[("1", A, A)] = [
            make_real_response([], link_header=header),
            make_real_response([make_commit(sha("9"))]),
        ]
    else:
        gitlab.range_sequences[("1", A, B)] = [
            make_real_response([], link_header=header),
            make_real_response([make_commit(sha("1"))]),
        ]

    result = run_collect(gitlab)

    if kind == "probe":
        assert result["status"] == "incomplete"
        assert result["commits"] == []
        capability = [
            gap
            for gap in result["gaps"]
            if gap["stage"] == "push evidence"
            and gap["reason"] == "push range API unsupported"
        ]
        assert len(capability) == 1
        assert capability[0]["scope"] == "push range capability"
        assert "push range unverifiable" in {gap["reason"] for gap in result["gaps"]}
        assert range_calls(gitlab) == []
        assert len(probe_calls(gitlab)) == 2
    else:
        assert result["status"] == "complete"
        assert result["gaps"] == []
        assert [row["sha"] for row in result["commits"]] == [sha("1")]
        assert len(range_calls(gitlab)) == 2
        assert len(reverse_calls(gitlab)) == 1
        assert len(probe_calls(gitlab)) == 1


@pytest.mark.parametrize("kind", ["probe", "range"])
def test_real_response_duplicate_next_relations_are_ambiguous(kind):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    path = "/api/v4/projects/1/repository/commits"
    header = f'<{path}?page=2>; rel="next", ' f'<{path}?page=3>; rel="next"'
    key = ("1", A, A) if kind == "probe" else ("1", A, B)
    page = make_real_response([], link_header=header)
    gitlab.range_sequences[key] = [
        page,
        make_real_response([make_commit(sha("9" if kind == "probe" else "1"))]),
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    if kind == "probe":
        reasons = {gap["reason"] for gap in result["gaps"]}
        assert "push range API unavailable" in reasons
        assert "push range API unsupported" not in reasons
        unavailable = next(
            gap
            for gap in result["gaps"]
            if gap["reason"] == "push range API unavailable"
        )
        assert "ambiguous" in unavailable["description"]
        assert range_calls(gitlab) == []
        assert len(probe_calls(gitlab)) == 1
        assert len(gitlab.calls) == 3
    else:
        gap = next(
            gap for gap in result["gaps"] if gap["reason"] == "unverified push range"
        )
        assert gap["scope"] == "team/repo@main event 1"
        assert "ambiguous" in gap["description"]
        assert len(range_calls(gitlab)) == 1
        assert len(probe_calls(gitlab)) == 1
        assert len(gitlab.calls) == 4


@pytest.mark.parametrize(
    "kind,header",
    [
        ("probe", None),
        ("range", None),
        ("range", "malformed"),
    ],
)
def test_real_response_quoted_semicolon_link_handling(kind, header):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    path = "/api/v4/projects/1/repository/commits"
    if kind == "probe":
        link_header = f'<{path}?page=2>; title="a;b"; rel="next last"'
    elif header == "malformed":
        link_header = f'<{path}?page=2>; title="unterminated; rel=next'
    else:
        link_header = f'<{path}?page=2>; title="a;b"; rel="next"'
    key = ("1", A, A) if kind == "probe" else ("1", A, B)
    gitlab.range_sequences[key] = [
        make_real_response([], link_header=link_header),
        make_real_response([make_commit(sha("9" if kind == "probe" else "1"))]),
    ]

    result = run_collect(gitlab)

    if kind == "probe":
        assert result["status"] == "incomplete"
        assert result["commits"] == []
        capability = [
            gap
            for gap in result["gaps"]
            if gap["stage"] == "push evidence"
            and gap["reason"] == "push range API unsupported"
        ]
        assert len(capability) == 1
        assert capability[0]["scope"] == "push range capability"
        assert range_calls(gitlab) == []
        assert len(probe_calls(gitlab)) == 2
    elif header == "malformed":
        assert result["status"] == "incomplete"
        assert result["commits"] == []
        gap = next(
            gap for gap in result["gaps"] if gap["reason"] == "unverified push range"
        )
        assert gap["scope"] == "team/repo@main event 1"
        assert "malformed" in gap["description"]
        assert len(range_calls(gitlab)) == 1
        assert len(probe_calls(gitlab)) == 1
        assert len(gitlab.calls) == 4
    else:
        assert result["status"] == "complete"
        assert result["gaps"] == []
        assert [row["sha"] for row in result["commits"]] == [sha("1")]
        assert len(range_calls(gitlab)) == 2
        assert len(reverse_calls(gitlab)) == 1
        assert len(probe_calls(gitlab)) == 1


@pytest.mark.parametrize("kind", ["probe", "range"])
def test_real_response_anchor_override_fails_evidence(kind):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    path = "/api/v4/projects/1/repository/commits"
    anchor = (
        "https://gitlab.example/unrelated/context"
        if kind == "probe"
        else "https://evil.example/api/v4/projects/1/repository/commits"
    )
    header = f'<{path}?page=2>; rel="next"; anchor="{anchor}"'
    key = ("1", A, A) if kind == "probe" else ("1", A, B)
    gitlab.range_sequences[key] = [
        make_real_response([], link_header=header),
        make_real_response([make_commit(sha("9" if kind == "probe" else "1"))]),
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    if kind == "probe":
        reasons = {gap["reason"] for gap in result["gaps"]}
        assert "push range API unavailable" in reasons
        assert "push range API unsupported" not in reasons
        unavailable = next(
            gap
            for gap in result["gaps"]
            if gap["reason"] == "push range API unavailable"
        )
        assert "anchor" in unavailable["description"]
        assert range_calls(gitlab) == []
        assert len(probe_calls(gitlab)) == 1
        assert len(gitlab.calls) == 3
    else:
        gap = next(
            gap for gap in result["gaps"] if gap["reason"] == "unverified push range"
        )
        assert gap["scope"] == "team/repo@main event 1"
        assert "anchor" in gap["description"]
        assert len(range_calls(gitlab)) == 1
        assert len(probe_calls(gitlab)) == 1
        assert len(gitlab.calls) == 4


@pytest.mark.parametrize("kind", ["probe", "range"])
def test_t039_anchor_without_query_cannot_verify(kind):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    path = "/api/v4/projects/1/repository/commits"
    key = ("1", A, A) if kind == "probe" else ("1", A, B)
    gitlab.range_sequences[key] = [
        make_real_response(
            [], link_header=f'<{path}?page=2>; rel="next"; anchor="{path}"'
        ),
        make_real_response([make_commit(sha("9" if kind == "probe" else "1"))]),
    ]
    result = run_collect(gitlab)
    assert result["status"] == "incomplete"
    assert result["commits"] == []
    expected = (
        "push range API unavailable" if kind == "probe" else "unverified push range"
    )
    assert expected in {gap["reason"] for gap in result["gaps"]}
    assert len(probe_calls(gitlab)) == 1
    assert len(range_calls(gitlab)) == (0 if kind == "probe" else 1)


# --- 007 verify branch-creation pushes: US1 eligibility and verified zero ---


@pytest.mark.parametrize("base", [None, ZERO])
def test_creation_with_null_or_zero_base_and_zero_count_verifies_empty_without_reads(
    base,
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            base,
            B,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=0,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []
    assert gitlab.commit_reads == []
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []
    assert gitlab.paths() == ["/api/v4/events", "/api/v4/projects/1"]


def test_null_base_rewrite_without_creation_signal_keeps_unverified_gap_without_reads():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "main",
            None,
            B,
            "2026-12-22T09:00:00Z",
            event_id=2,
            commit_count=1,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "push evidence"
        and gap["scope"] == "team/repo@main event 2"
        and gap["reason"] == "unverified branch creation"
        for gap in result["gaps"]
    )
    assert gitlab.commit_reads == []
    assert range_calls(gitlab) == []


@pytest.mark.parametrize("variant", ["equal_tips", "deletion"])
def test_non_creation_controls_keep_baseline_without_object_reads(variant):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    if variant == "equal_tips":
        event = make_push_event(
            1, "main", A, A, "2026-12-22T09:00:00Z", event_id=1, commit_count=0
        )
    else:
        event = make_push_event(
            1,
            "feature/old",
            A,
            ZERO,
            "2026-12-22T09:00:00Z",
            action="removed",
            event_id=1,
            commit_count=0,
        )
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []
    assert gitlab.commit_reads == []
    assert range_calls(gitlab) == []


@pytest.mark.parametrize(
    "kwargs,expected_reason",
    [
        (
            {"omit_commit_from": True},
            "unverified branch creation",
        ),
        ({"before": "not-a-sha"}, "invalid before commit identifier"),
        ({"after": ZERO}, "missing after commit"),
        ({"after": "not-a-sha"}, "invalid after commit identifier"),
    ],
)
def test_creation_with_omitted_or_malformed_base_or_invalid_tip_keeps_baseline_gap(
    kwargs, expected_reason
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    event = make_push_event(
        1,
        "feature/new",
        kwargs.pop("before", None),
        kwargs.pop("after", B),
        "2026-12-22T09:00:00Z",
        action="created",
        event_id=5,
        commit_count=1,
        **kwargs,
    )
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(gap["reason"] == expected_reason for gap in result["gaps"])
    assert gitlab.commit_reads == []
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []


def test_creation_in_excluded_project_skips_creation_verification():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/excluded")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            B,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )

    result = run_collect(gitlab, excludes=["team/excluded"])

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []
    assert gitlab.commit_reads == []


def test_out_of_period_creation_does_not_request_commit_evidence():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            B,
            "2026-12-25T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )

    result = run_collect(
        gitlab,
        start="2026-12-22",
        end="2026-12-22",
        now="2026-12-26T00:00:00Z",
    )

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert gitlab.commit_reads == []


def linear_commit_chain(length):
    """Return (ids, objects) for a linear chain with the root last."""
    ids = [f"{i:040x}" for i in range(1, length + 1)]
    objects = {}
    for index, commit_id in enumerate(ids):
        parents = [ids[index + 1]] if index + 1 < length else []
        objects[commit_id] = make_commit(commit_id, parent_ids=parents)
    return ids, objects


@pytest.mark.parametrize(
    "count,base",
    [(1, None), (1, ZERO), (3, None), (20, ZERO)],
)
def test_creation_span_verifies_exact_declared_objects_without_next_older_read(
    count, base
):
    ids, objects = linear_commit_chain(25)
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.unsupported_range = True
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            base,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=count,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == ids[:count]
    assert all(row["date"] == "2026-12-22 09:00" for row in result["commits"])
    assert all(row["branch"] == "feature/new" for row in result["commits"])
    assert gitlab.commit_reads == [
        {"pid": "1", "sha": commit_id, "params": {"stats": "false"}}
        for commit_id in ids[:count]
    ]
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []
    paths = gitlab.paths()
    assert paths[:2] == ["/api/v4/events", "/api/v4/projects/1"]
    assert all(
        path.startswith("/api/v4/projects/1/repository/commits/") for path in paths[2:]
    )
    assert not any("ref_name" in str(call.get("params") or {}) for call in gitlab.calls)
    assert not any(
        path.endswith("/merge_requests") and "/repository/commits/" not in path
        for path in paths
    )
    assert not any("/repository/branches" in path for path in paths)
    assert not any("/repository/compare" in path for path in paths)
    assert not any("/repository/refs" in path for path in paths)


def test_creation_span_accepts_explicit_root_at_final_position_without_extra_read():
    tip = sha("a")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_commit(1, tip, make_commit(tip, parent_ids=[]))
    gitlab.events.append(
        make_push_event(
            1,
            "feature/root",
            None,
            tip,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [tip]
    assert gitlab.commit_reads == [
        {"pid": "1", "sha": tip, "params": {"stats": "false"}}
    ]
    assert gitlab.paths() == [
        "/api/v4/events",
        "/api/v4/projects/1",
        f"/api/v4/projects/1/repository/commits/{tip}",
        f"/api/v4/projects/1/repository/commits/{tip}/merge_requests",
    ]


def test_creation_span_premature_root_is_unverified_and_reads_stop():
    tip = sha("a")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_commit(1, tip, make_commit(tip, parent_ids=[]))
    gitlab.events.append(
        make_push_event(
            1,
            "feature/root",
            None,
            tip,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "push evidence"
        and gap["scope"] == "team/repo@feature/root event 5"
        and gap["reason"] == "unverified branch creation"
        for gap in result["gaps"]
    )
    assert gitlab.commit_reads == [
        {"pid": "1", "sha": tip, "params": {"stats": "false"}}
    ]
    assert not any(path.endswith("/merge_requests") for path in gitlab.paths())
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []


def test_creation_span_qualifies_authors_and_generated_results_with_push_utc_date():
    ids, objects = linear_commit_chain(4)
    objects[ids[1]] = make_commit(
        ids[1], email="colleague@example.com", parent_ids=[ids[2]]
    )
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    path = f"/api/v4/projects/1/repository/commits/{ids[2]}/merge_requests"
    gitlab.sequences[path] = [
        FakeResponse([], links={"next": {"url": path + "?page=2"}}),
        FakeResponse(
            [
                {
                    "iid": 9,
                    "merge_commit_sha": ids[2],
                    "squash_commit_sha": None,
                    "source_branch": "feature/new",
                    "target_branch": "main",
                }
            ]
        ),
    ]
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=3,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [ids[0]]
    assert result["commits"][0]["date"] == "2026-12-22 09:00"
    assert any(
        f"/repository/commits/{ids[2]}/merge_requests" in call["url"]
        and "page=2" in call["url"]
        for call in gitlab.calls
    )


def test_creation_span_dedups_full_id_by_earliest_qualifying_push():
    ids, objects = linear_commit_chain(3)
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            ZERO,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=2,
        )
    )
    gitlab.events.append(
        make_push_event(1, "main", A, C, "2026-12-22T10:00:00Z", event_id=6)
    )
    gitlab.add_range(1, A, C, [make_commit(ids[1])])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    rows = {row["sha"]: row for row in result["commits"]}
    assert set(rows) == {ids[0], ids[1]}
    assert rows[ids[0]]["date"] == "2026-12-22 09:00"
    assert rows[ids[1]]["date"] == "2026-12-22 09:00"
    assert len(result["commits"]) == 2


def test_creation_span_keeps_distinct_full_ids_sharing_short_id_separate():
    ids, objects = linear_commit_chain(3)
    objects[ids[0]]["short_id"] = "abcd1234"
    objects[ids[1]]["short_id"] = "abcd1234"
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [ids[0], ids[1]]
    assert all(row["short_sha"] == "abcd1234" for row in result["commits"])


# --- 007 verify branch-creation pushes: US2 unverified outcomes --------------


@pytest.mark.parametrize(
    "count_kwargs,base",
    [
        ({"omit_commit_count": True}, None),
        ({"commit_count": None}, ZERO),
        ({"commit_count": -1}, None),
        ({"commit_count": True}, ZERO),
        ({"commit_count": False}, None),
        ({"commit_count": "3"}, ZERO),
        ({"commit_count": 1.0}, None),
        ({"commit_count": 31}, ZERO),
    ],
)
def test_creation_with_unsupported_count_is_scoped_gap_without_reads(
    count_kwargs, base
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            base,
            B,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            **count_kwargs,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gaps = [
        gap
        for gap in result["gaps"]
        if gap["stage"] == "push evidence"
        and gap["scope"] == "team/repo@feature/new event 5"
        and gap["reason"] == "unverified branch creation"
    ]
    assert len(gaps) == 1
    assert "commit count" in gaps[0]["description"].lower()
    assert "merge request membership" not in gaps[0]["description"].lower()
    assert gitlab.commit_reads == []
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []
    assert not any(path.endswith("/merge_requests") for path in gitlab.paths())


@pytest.mark.parametrize("count", [20, 21, 30])
def test_creation_count_cap_accepts_exact_declared_span_through_thirty(count):
    ids, objects = linear_commit_chain(31)
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.events.append(
        make_push_event(
            1,
            f"feature/{count}",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=count,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == ids[:count]
    assert all(row["date"] == "2026-12-22 09:00" for row in result["commits"])
    assert gitlab.commit_reads == [
        {"pid": "1", "sha": commit_id, "params": {"stats": "false"}}
        for commit_id in ids[:count]
    ]
    assert ids[count] not in [read["sha"] for read in gitlab.commit_reads]


def test_creation_count_thirty_one_is_rejected_without_reads():
    ids, _ = linear_commit_chain(31)
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/too-many",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=6,
            commit_count=31,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["reason"] == "unverified branch creation"
        and gap["scope"] == "team/repo@feature/too-many event 6"
        for gap in result["gaps"]
    )
    assert gitlab.commit_reads == []
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []
    assert not any(path.endswith("/merge_requests") for path in gitlab.paths())


def test_creation_multi_parent_at_thirtieth_position_invalidates_whole_creation():
    ids, objects = linear_commit_chain(32)
    objects[ids[29]]["parent_ids"] = [ids[30], sha("a")]
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.events.append(
        make_push_event(
            1,
            "feature/thirty",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=30,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["reason"] == "unverified branch creation"
        and gap["scope"] == "team/repo@feature/thirty event 5"
        for gap in result["gaps"]
    )
    assert len(gitlab.commit_reads) == 30
    assert ids[30] not in [read["sha"] for read in gitlab.commit_reads]


@pytest.mark.parametrize(
    "case",
    [
        "unavailable",
        "null_body",
        "non_object_body",
        "id_mismatch",
        "missing_author_email",
        "invalid_author_email_nonmatching",
        "invalid_parent_entry",
        "zero_parent_entry",
        "repeated_id",
        "atomic_discard",
    ],
)
def test_creation_with_invalid_commit_evidence_is_atomic_unverified_gap(case):
    ids, objects = linear_commit_chain(3)
    count = 2
    if case == "missing_author_email":
        objects[ids[1]] = make_commit(ids[1], parent_ids=[ids[2]])
        objects[ids[1]]["author_email"] = None
    elif case == "invalid_author_email_nonmatching":
        objects[ids[1]] = make_commit(ids[1], email="not-an-email", parent_ids=[ids[2]])
    elif case == "invalid_parent_entry":
        objects[ids[1]] = make_commit(ids[1], parent_ids=["not-a-sha"])
    elif case == "zero_parent_entry":
        objects[ids[1]] = make_commit(ids[1], parent_ids=[ZERO])
    elif case == "repeated_id":
        objects[ids[1]] = make_commit(ids[1], parent_ids=[ids[0]])
    elif case == "id_mismatch":
        objects[ids[0]]["id"] = sha("f")
    elif case == "atomic_discard":
        objects[ids[1]]["parent_ids"] = [ids[2]]
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    if case == "unavailable":
        gitlab.commits[("1", ids[0])] = (404, {"message": "not found"})
    elif case == "null_body":
        gitlab.commits[("1", ids[0])] = NullJsonResponse()
    elif case == "non_object_body":
        gitlab.commits[("1", ids[0])] = FakeResponse("not an object")
    elif case == "atomic_discard":
        gitlab.commits[("1", ids[1])] = NullJsonResponse()
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=count,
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
    assert gitlab.commit_reads
    assert gitlab.commit_reads[0]["sha"] == ids[0]
    assert all(read["sha"] in ids[:count] for read in gitlab.commit_reads)
    assert not any(path.endswith("/merge_requests") for path in gitlab.paths())
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []


def test_creation_span_validates_then_filters_valid_nonmatching_author():
    ids, objects = linear_commit_chain(3)
    objects[ids[1]] = make_commit(
        ids[1], email="colleague@example.com", parent_ids=[ids[2]]
    )
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [ids[0]]
    assert [read["sha"] for read in gitlab.commit_reads] == ids[:2]
    classification_paths = [
        path for path in gitlab.paths() if path.endswith("/merge_requests")
    ]
    assert classification_paths == [
        f"/api/v4/projects/1/repository/commits/{ids[0]}/merge_requests"
    ]


@pytest.mark.parametrize(
    "case,count,expected_read_count,expect_complete",
    [
        ("tip_multi", 1, 1, False),
        ("middle_multi", 3, 2, False),
        ("final_multi", 2, 2, False),
        ("beyond_boundary", 1, 1, True),
    ],
)
def test_creation_multi_parent_object_invalidates_whole_span(
    case, count, expected_read_count, expect_complete
):
    ids, objects = linear_commit_chain(5)
    if case == "tip_multi":
        objects[ids[0]] = make_commit(ids[0], parent_ids=[ids[1], ids[2]])
    elif case == "middle_multi":
        objects[ids[1]] = make_commit(ids[1], parent_ids=[ids[2], ids[3]])
    elif case == "final_multi":
        objects[ids[1]] = make_commit(ids[1], parent_ids=[ids[2], ids[3]])
    else:
        objects[ids[1]] = make_commit(ids[1], parent_ids=[ids[2], ids[3]])
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=count,
        )
    )

    result = run_collect(gitlab)

    assert [read["sha"] for read in gitlab.commit_reads] == ids[:expected_read_count]
    if expect_complete:
        assert result["status"] == "complete"
        assert result["gaps"] == []
        assert [row["sha"] for row in result["commits"]] == [ids[0]]
        assert [
            path for path in gitlab.paths() if path.endswith("/merge_requests")
        ] == [f"/api/v4/projects/1/repository/commits/{ids[0]}/merge_requests"]
    else:
        assert result["status"] == "incomplete"
        assert result["commits"] == []
        assert any(
            gap["stage"] == "push evidence"
            and gap["scope"] == "team/repo@feature/new event 5"
            and gap["reason"] == "unverified branch creation"
            for gap in result["gaps"]
        )
        assert not any(path.endswith("/merge_requests") for path in gitlab.paths())
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []


@pytest.mark.parametrize("classification_case", ["unavailable", "malformed"])
def test_creation_span_classification_gap_stays_separate_and_keeps_other_rows(
    classification_case,
):
    ids, objects = linear_commit_chain(3)
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    if classification_case == "unavailable":
        gitlab.commit_mrs[("1", ids[1])] = (500, {"message": "boom"})
        expected_reason = "commit classification unavailable"
    else:
        gitlab.commit_mrs[("1", ids[1])] = [{"iid": 4}]
        expected_reason = "malformed classification response"
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [ids[0]]
    assert any(
        gap["stage"] == "commit classification"
        and gap["scope"] == "team/repo@feature/new event 5"
        and gap["reason"] == expected_reason
        for gap in result["gaps"]
    )
    assert not any(
        gap["reason"] == "unverified branch creation" for gap in result["gaps"]
    )
    assert [read["sha"] for read in gitlab.commit_reads] == ids[:2]
    assert not any(
        path == "/api/v4/projects/1/merge_requests" for path in gitlab.paths()
    )
    assert not any(
        "/merge_requests/" in path and path.endswith("/commits")
        for path in gitlab.paths()
    )
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []


def test_failed_creation_membership_makes_no_mr_or_classification_lookup():
    tip = sha("e")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_mr(
        1,
        7,
        source_branch="feature/new",
        target_branch="main",
        sha=tip,
        commits=[make_commit(tip)],
    )
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            tip,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(gap["reason"] == "unverified branch creation" for gap in result["gaps"])
    assert not any(
        path.endswith("/merge_requests") and "/repository/commits/" not in path
        for path in gitlab.paths()
    )
    assert not any(
        path.endswith("/merge_requests") and "/repository/commits/" in path
        for path in gitlab.paths()
    )
    assert not any(
        "/merge_requests/" in path and path.endswith("/commits")
        for path in gitlab.paths()
    )


def test_verified_creation_span_candidates_are_not_expanded_by_merge_requests():
    ids, objects = linear_commit_chain(2)
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.add_mr(
        1,
        7,
        source_branch="feature/new",
        target_branch="main",
        sha=ids[0],
        commits=[make_commit(ids[0]), make_commit(sha("9"))],
    )
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            ZERO,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=1,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [ids[0]]
    assert [read["sha"] for read in gitlab.commit_reads] == [ids[0]]
    assert not any("/merge_requests/7/commits" in path for path in gitlab.paths())
    assert not any(
        path == "/api/v4/projects/1/merge_requests" for path in gitlab.paths()
    )


def test_creation_span_walk_obeys_shared_rate_gate_ceiling():
    clock = FakeClock()
    ids, objects = linear_commit_chain(3)
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == ids[:2]
    starts = [call["at"] for call in gitlab.calls]
    assert len(starts) >= 6
    for index, start in enumerate(starts):
        window = [at for at in starts[index:] if at < start + 1.0]
        assert len(window) <= 3
    assert clock.sleeps


def test_terminal_throttle_during_creation_walk_leaves_creation_unverified():
    clock = FakeClock()
    ids, objects = linear_commit_chain(3)
    gitlab = FakeGitLab(clock)
    gitlab.add_project(1, "team/repo")
    gitlab.add_commit(1, ids[0], objects[ids[0]])
    throttle = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={"Retry-After": "1"}
    )
    path = f"/api/v4/projects/1/repository/commits/{ids[1]}"
    gitlab.sequences[path] = [throttle, throttle]
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=2,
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
    request_limit = [gap for gap in result["gaps"] if gap["stage"] == "request limit"]
    assert len(request_limit) == 1
    assert request_limit[0]["reason"] == "terminal throttling stop"
    paths = gitlab.paths()
    assert paths == [
        "/api/v4/events",
        "/api/v4/projects/1",
        f"/api/v4/projects/1/repository/commits/{ids[0]}",
        path,
        path,
    ]
    assert not any(path.endswith("/merge_requests") for path in paths)
    assert range_calls(gitlab) == []
    assert probe_calls(gitlab) == []


def test_creation_span_message_reference_fallback_excludes_only_matching_commit():
    ids, objects = linear_commit_chain(2)
    objects[ids[0]]["message"] = "See merge request team/repo!42"
    objects[ids[0]]["title"] = "See merge request team/repo!42"
    objects[ids[1]]["message"] = "See merge request team/repo!43"
    objects[ids[1]]["title"] = "See merge request team/repo!43"
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    for commit_id, obj in objects.items():
        gitlab.add_commit(1, commit_id, obj)
    gitlab.add_merge_request_detail(
        "team/repo",
        42,
        {"merge_commit_sha": None, "squash_commit_sha": ids[0]},
    )
    gitlab.add_merge_request_detail(
        "team/repo",
        43,
        {"merge_commit_sha": None, "squash_commit_sha": None},
    )
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            ids[0],
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=5,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [ids[1]]
    assert result["commits"][0]["date"] == "2026-12-22 09:00"
    assert len(gitlab.commit_reads) == 2
    assert len(gitlab.merge_request_detail_reads) == 2
