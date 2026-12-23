import pytest
from support import (
    FakeGitLab,
    FakeResponse,
    make_commit,
    make_push_event,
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
    ]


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


def test_creation_without_verified_base_is_gap_and_does_not_scan_ancestry():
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
    assert not any("/repository/commits" in path for path in gitlab.paths())


def test_confirmed_branch_deletion_adds_no_commits_and_no_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/old",
            A,
            ZERO,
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


def test_terminal_throttle_during_optional_diff_preserves_complete_coverage():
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

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [sha("1"), sha("2")]
    assert all(row["detail"] == "unavailable" for row in result["commits"])
    assert result["detail"] == "unavailable"
    diff_urls = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_urls == [f"/api/v4/projects/1/repository/commits/{sha('1')}/diff"]
    assert not any(
        gap["reason"] == "terminal throttling stop" for gap in result["gaps"]
    )
    assert gitlab.paths()[-1].endswith(f"/commits/{sha('1')}/diff")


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


def test_confirmed_branch_deletion_with_missing_after_and_zero_count_adds_nothing():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/old",
            A,
            None,
            "2026-12-22T09:00:00Z",
            action="removed",
            event_id=7,
            commit_count=0,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []
    assert result["scope"]["pairs"] == ["team/repo@feature/old"]
    assert gitlab.range_calls == []


def test_deletion_with_after_commit_reference_is_contradictory_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/old",
            A,
            B,
            "2026-12-22T09:00:00Z",
            action="removed",
            event_id=8,
            commit_count=0,
        )
    )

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


def test_deletion_with_nonzero_commit_count_is_contradictory_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(
            1,
            "feature/old",
            A,
            ZERO,
            "2026-12-22T09:00:00Z",
            action="removed",
            event_id=9,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["reason"] == "contradictory deletion evidence" for gap in result["gaps"]
    )
    assert gitlab.range_calls == []


def test_deletion_with_conflicting_action_and_action_name_is_contradictory_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    event = make_push_event(
        1,
        "feature/old",
        A,
        ZERO,
        "2026-12-22T09:00:00Z",
        action="removed",
        event_id=10,
        commit_count=0,
    )
    event["action_name"] = "pushed to"
    gitlab.events.append(event)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["reason"] == "contradictory deletion evidence" for gap in result["gaps"]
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
