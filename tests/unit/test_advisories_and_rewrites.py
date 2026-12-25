"""Unit regressions for advisories and rewrite detection."""

import pytest
from support import (
    FakeGitLab,
    FakeResponse,
    make_commit,
    make_push_event,
    run_collect,
)

from kuper import gitlab_activity as activity

A = "a" * 40
B = "b" * 40
C = "c" * 40


def sha(char):
    return char * 40


def test_advisory_ledger_deduplicates_counts_and_sorts_records():
    ledger = activity._AdvisoryLedger()
    ledger.record_history_rewrite("team/repo", "main")
    ledger.record_history_rewrite("team/repo", "main")
    ledger.record_history_rewrite("team/repo", "feature")
    ledger.record_third_party_commit("team/repo", "main", A)
    ledger.record_third_party_commit("team/repo", "main", A.upper())
    ledger.record_third_party_commit("team/repo", "feature", B)
    ledger.record_third_party_commit("z/repo", "main", C)

    assert ledger.records() == [
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/repo",
            "branch": "feature",
            "occurrence_count": 1,
        },
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/repo",
            "branch": "feature",
            "occurrence_count": 1,
        },
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 2,
        },
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        },
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "z/repo",
            "branch": "main",
            "occurrence_count": 1,
        },
    ]


def test_advisory_ledger_empty_records_and_no_sensitive_fields():
    assert activity._AdvisoryLedger().records() == []
    ledger = activity._AdvisoryLedger()
    ledger.record_third_party_commit("team/repo", "main", A)
    serialized = repr(ledger.records())
    assert "author_email" not in serialized
    assert "committer_email" not in serialized
    assert "message" not in serialized
    assert "@" not in serialized


def test_complete_collector_result_carries_empty_advisories():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, B, [make_commit(sha("1"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["advisories"] == []


def _reverse_calls(gitlab):
    return list(gitlab.reverse_range_calls)


def test_fast_forward_reverse_range_records_no_advisory_and_uses_bounded_request():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, B, [make_commit(commit_one)])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["advisories"] == []
    assert [row["sha"] for row in result["commits"]] == [commit_one]
    calls = _reverse_calls(gitlab)
    assert len(calls) == 1
    assert calls[0]["pid"] == "1"
    assert calls[0]["ref_name"] == f"{B}..{A}"
    assert calls[0]["params"]["per_page"] == 1


def test_non_fast_forward_reverse_range_records_history_rewrite_advisory():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, B, [make_commit(commit_one)])
    gitlab.add_reverse_range(1, after=B, before=A, commits=[make_commit(C)])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [commit_one]
    assert result["advisories"] == [
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]
    assert len(_reverse_calls(gitlab)) == 1


def test_reverse_range_cache_reuses_success_for_repeated_push_pair():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T10:00:00Z", event_id=2)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, B, [make_commit(commit_one)])
    gitlab.add_reverse_range(1, after=B, before=A, commits=[make_commit(C)])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert len(_reverse_calls(gitlab)) == 1
    assert result["advisories"] == [
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 2,
        }
    ]


def test_reverse_range_failure_records_existing_gap_and_preserves_rows():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, B, [make_commit(commit_one)])
    gitlab.add_reverse_range(
        1, after=B, before=A, failure=(500, {"message": "not found"})
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [commit_one]
    assert result["advisories"] == []
    assert any(
        gap["stage"] == "push evidence"
        and gap["scope"] == "team/repo@main event 1"
        and gap["reason"] == "unverified push range"
        for gap in result["gaps"]
    )
    assert len(_reverse_calls(gitlab)) == 1


def test_reverse_range_wrong_shape_fails_closed_and_cached_failure_reuses_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T10:00:00Z", event_id=2)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, B, [make_commit(commit_one)])
    gitlab.add_reverse_range(
        1, after=B, before=A, failure=(200, {"unexpected": "shape"})
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [commit_one]
    assert result["advisories"] == []
    gaps = [
        gap
        for gap in result["gaps"]
        if gap["stage"] == "push evidence" and gap["reason"] == "unverified push range"
    ]
    assert len(gaps) == 2
    assert len(_reverse_calls(gitlab)) == 1


@pytest.mark.parametrize("skip_case", ["equal", "deletion", "creation", "invalid"])
def test_equal_tip_deletion_creation_and_invalid_tips_skip_reverse_range(skip_case):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    if skip_case == "equal":
        gitlab.events.append(
            make_push_event(
                1, "main", A, A, "2026-12-22T09:00:00Z", event_id=1, commit_count=0
            )
        )
    elif skip_case == "deletion":
        gitlab.events.append(
            make_push_event(
                1,
                "main",
                A,
                "0" * 40,
                "2026-12-22T09:00:00Z",
                action="removed",
                action_name="deleted",
                event_id=1,
                commit_count=0,
            )
        )
    elif skip_case == "creation":
        gitlab.events.append(
            make_push_event(
                1,
                "feature/new",
                None,
                B,
                "2026-12-22T09:00:00Z",
                action="created",
                event_id=1,
                commit_count=0,
            )
        )
    else:
        gitlab.events.append(
            make_push_event(
                1, "main", A, "not-a-sha", "2026-12-22T09:00:00Z", event_id=1
            )
        )

    result = run_collect(gitlab)

    assert result["advisories"] == []
    assert _reverse_calls(gitlab) == []


def test_unsupported_probe_and_failed_forward_range_skip_reverse_range():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.unsupported_range = True
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )

    unsupported = run_collect(gitlab)
    assert unsupported["status"] == "incomplete"
    assert unsupported["advisories"] == []
    assert _reverse_calls(gitlab) == []

    failed = FakeGitLab()
    failed.add_project(1, "team/repo")
    failed.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    failed.add_range(1, A, B, [], failure=(500, {"message": "boom"}))
    failed_result = run_collect(failed)
    assert failed_result["status"] == "incomplete"
    assert failed_result["advisories"] == []
    assert _reverse_calls(failed) == []
    assert any(
        gap["stage"] == "push evidence" and gap["reason"] == "unverified push range"
        for gap in failed_result["gaps"]
    )


def test_terminal_throttle_during_forward_processing_skips_reverse_range():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    commit_one = sha("1")
    gitlab.add_range(1, A, B, [make_commit(commit_one)])
    gitlab.commit_mrs[("1", commit_one)] = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["advisories"] == []
    assert _reverse_calls(gitlab) == []
    assert any(
        gap["stage"] == "request limit" and gap["reason"] == "terminal throttling stop"
        for gap in result["gaps"]
    )


def test_excluded_project_skips_reverse_range_requests_and_advisories():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/excluded")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )

    result = run_collect(gitlab, excludes=["team/excluded"])

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["advisories"] == []
    assert _reverse_calls(gitlab) == []
    paths = gitlab.paths()
    assert all("/repository/commits" not in path for path in paths)


def test_rewritten_third_party_commit_in_range_is_excluded_with_advisory():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    third_party = make_commit(
        sha("4"),
        email="colleague@example.com",
        committer_email="DEV@EXAMPLE.COM",
    )
    gitlab.add_range(1, A, B, [third_party])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []
    assert result["advisories"] == [
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]
    assert gitlab.commit_reads == []
    assert not any("/merge_requests" in path for path in gitlab.paths())


def test_rewritten_third_party_sha_is_unique_per_project_and_branch():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    third_party = make_commit(
        sha("4"),
        email="colleague@example.com",
        committer_email="dev@example.com",
    )
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.events.append(
        make_push_event(1, "other", A, B, "2026-12-22T11:00:00Z", event_id=3)
    )
    gitlab.add_range(1, A, B, [third_party])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["advisories"] == [
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        },
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/repo",
            "branch": "other",
            "occurrence_count": 1,
        },
    ]


def test_rewritten_third_party_commit_in_verified_creation_walk_gets_advisory():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    tip = sha("3")
    parent = sha("2")
    gitlab.add_commit(
        1,
        tip,
        make_commit(
            tip,
            email="colleague@example.com",
            committer_email="dev@example.com",
            parent_ids=[parent],
        ),
    )
    gitlab.add_commit(
        1,
        parent,
        make_commit(parent, email="dev@example.com", parent_ids=[]),
    )
    gitlab.events.append(
        make_push_event(
            1,
            "feature/new",
            None,
            tip,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=1,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [parent]
    assert result["advisories"] == [
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/repo",
            "branch": "feature/new",
            "occurrence_count": 1,
        }
    ]
    assert len(gitlab.commit_reads) == 2


def test_failed_creation_walk_emits_only_gap_no_third_party_advisory():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    tip = sha("3")
    parent = sha("2")
    gitlab.add_commit(
        1,
        tip,
        make_commit(
            tip,
            email="colleague@example.com",
            committer_email="dev@example.com",
            parent_ids=[parent],
        ),
    )
    gitlab.add_commit(
        1,
        parent,
        make_commit(
            parent,
            email="dev@example.com",
            parent_ids=[sha("1"), sha("9")],
        ),
    )
    gitlab.events.append(
        make_push_event(
            1,
            "feature/broken",
            None,
            tip,
            "2026-12-22T09:00:00Z",
            action="created",
            event_id=1,
            commit_count=2,
        )
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert result["advisories"] == []
    assert any(
        gap["stage"] == "push evidence"
        and gap["reason"] == "unverified branch creation"
        for gap in result["gaps"]
    )


@pytest.mark.parametrize(
    "committer_marker",
    [
        "absent",
        "null",
        "number",
        "blank",
        "no_at",
        "non_matching",
    ],
)
def test_unusable_third_party_committer_skips_advisory_without_gap(committer_marker):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    values = {
        "null": None,
        "number": 123,
        "blank": "   ",
        "no_at": "dev.example.com",
        "non_matching": "someone@example.com",
    }
    if committer_marker == "absent":
        commit = make_commit(sha("4"), email="colleague@example.com")
    else:
        commit = make_commit(
            sha("4"),
            email="colleague@example.com",
            committer_email=values[committer_marker],
        )
    gitlab.add_range(1, A, B, [commit])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []
    assert result["advisories"] == []


def test_matching_committer_never_qualifies_and_author_matched_gets_no_advisory():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    third_party = make_commit(
        sha("4"),
        email="colleague@example.com",
        committer_email="dev@example.com",
    )
    authored = make_commit(
        sha("5"),
        email="dev@example.com",
        committer_email="someone-else@example.com",
    )
    gitlab.add_range(1, A, B, [third_party, authored])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("5")]
    assert result["advisories"] == [
        {
            "advisory_type": "rewritten_third_party_commits",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]


def test_malformed_third_party_author_keeps_existing_gap_and_no_advisory():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    malformed_author = make_commit(
        sha("4"),
        email="not-an-email",
        committer_email="dev@example.com",
    )
    gitlab.add_range(1, A, B, [malformed_author])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert result["advisories"] == []
    assert any(
        gap["stage"] == "push evidence" and gap["reason"] == "missing author identity"
        for gap in result["gaps"]
    )


def test_earlier_pushed_commit_and_date_retained_after_force_push_rewrite():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    earlier_commit = make_commit(sha("1"))
    rewritten_commit = make_commit(sha("2"))
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(1, "main", B, C, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, B, [earlier_commit])
    gitlab.add_range(1, B, C, [rewritten_commit])
    gitlab.add_reverse_range(1, after=C, before=B, commits=[make_commit(sha("3"))])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    rows = {row["sha"]: row for row in result["commits"]}
    assert set(rows) == {sha("1"), sha("2")}
    assert rows[sha("1")]["date"] == "2026-12-22 08:00"
    assert rows[sha("2")]["date"] == "2026-12-22 10:00"
    assert result["advisories"] == [
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]


def test_excluded_project_is_silent_while_included_sibling_gets_reverse_check():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/excluded")
    gitlab.add_project(2, "team/included")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T08:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(2, "main", A, B, "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_range(2, A, B, [make_commit(sha("2"))])
    gitlab.add_reverse_range(2, after=B, before=A, commits=[make_commit(C)])

    result = run_collect(gitlab, excludes=["team/excluded"])

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["advisories"] == [
        {
            "advisory_type": "history_rewrite",
            "path_with_namespace": "team/included",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]
    assert all(call["pid"] != "1" for call in gitlab.range_calls)
    assert all(call["pid"] == "2" for call in gitlab.reverse_range_calls)
    assert not any(
        path.startswith("/api/v4/projects/1/repository/commits")
        for path in gitlab.paths()
    )
