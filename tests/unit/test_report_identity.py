from support import FakeGitLab, make_commit, make_push_event, run_collect

A = "a" * 40


def sha(char):
    return char * 40


def build_duplicate_fixture(events_order=(1, 2, 3)):
    original = sha("1")
    merge_commit = sha("9")
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "fork/repo")
    events = {
        1: make_push_event(
            1, "feature/source", A, original, "2026-12-22T08:00:00Z", event_id=1
        ),
        2: make_push_event(
            1, "release", A, merge_commit, "2026-12-22T10:00:00Z", event_id=2
        ),
        3: make_push_event(2, "main", A, original, "2026-12-22T09:00:00Z", event_id=3),
    }
    gitlab.events = [events[number] for number in events_order]
    gitlab.add_range(1, A, original, [make_commit(original)])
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
        11,
        source_branch="feature/source",
        target_branch="release",
        sha=original,
        merge_commit_sha=merge_commit,
        commits=[make_commit(original)],
    )
    gitlab.add_range(2, A, original, [make_commit(original)])
    return gitlab, original


def test_duplicate_across_source_target_mr_and_fork_is_one_row_with_target_location():
    gitlab, original = build_duplicate_fixture()

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert len(result["commits"]) == 1
    row = result["commits"][0]
    assert row["sha"] == original
    assert row["repo_name"] == "team/repo"
    assert row["branch"] == "release"
    # The earliest qualifying observation (08:00 source push) sets the date,
    # independently of the target representative location.
    assert row["date"] == "2026-12-22 08:00"


def test_distinct_full_ids_sharing_a_short_id_are_both_kept():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/one")
    gitlab.add_project(2, "team/two")
    gitlab.events.append(
        make_push_event(1, "main", A, sha("5"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(2, "main", A, sha("6"), "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_range(1, A, sha("5"), [make_commit(sha("5"), short_id="same1234")])
    gitlab.add_range(2, A, sha("6"), [make_commit(sha("6"), short_id="same1234")])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert {row["sha"] for row in result["commits"]} == {sha("5"), sha("6")}
    assert [row["short_sha"] for row in result["commits"]] == [
        "same1234",
        "same1234",
    ]


def test_representative_selection_is_stable_when_event_order_changes():
    first_gitlab, _ = build_duplicate_fixture(events_order=(1, 2, 3))
    second_gitlab, _ = build_duplicate_fixture(events_order=(3, 2, 1))

    first = run_collect(first_gitlab)
    second = run_collect(second_gitlab)

    assert first["commits"] == second["commits"]
    assert first["commits"][0]["repo_name"] == "team/repo"
    assert first["commits"][0]["branch"] == "release"


def test_representative_prefers_target_over_source_for_equal_priority_candidates():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    original = sha("1")
    merge_commit = sha("9")
    gitlab.events.append(
        make_push_event(
            1, "feature/source", A, original, "2026-12-22T07:00:00Z", event_id=1
        )
    )
    gitlab.events.append(
        make_push_event(
            1, "release", A, merge_commit, "2026-12-22T11:00:00Z", event_id=2
        )
    )
    gitlab.add_range(1, A, original, [make_commit(original)])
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
        12,
        source_branch="feature/source",
        target_branch="release",
        sha=merge_commit,
        merge_commit_sha=merge_commit,
        commits=[make_commit(original)],
    )

    result = run_collect(gitlab)

    assert len(result["commits"]) == 1
    assert result["commits"][0]["branch"] == "release"
    assert result["commits"][0]["date"] == "2026-12-22 07:00"
