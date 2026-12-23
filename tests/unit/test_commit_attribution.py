import pytest
from support import FakeGitLab, FakeResponse, make_commit, make_push_event, run_collect

A = "a" * 40
B = "b" * 40
ZERO = "0" * 40


def sha(char):
    return char * 40


def test_primary_email_and_explicit_alias_are_accepted_case_insensitively():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z"))
    gitlab.add_range(
        1,
        A,
        B,
        [
            make_commit(sha("1"), email="dev@example.com"),
            make_commit(sha("2"), email="ALIAS@WORK.EXAMPLE"),
            make_commit(sha("3"), email="unconfirmed@other.example"),
        ],
    )

    result = run_collect(gitlab, aliases=["alias@work.example"])

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [sha("1"), sha("2")]
    assert result["scope"]["aliases"] == ["alias@work.example"]
    assert result["scope"]["authors"] == ["dev@example.com", "alias@work.example"]


def test_author_keeps_original_commits_when_another_user_merges():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    original = sha("1")
    merge_commit = sha("9")
    gitlab.events.append(
        make_push_event(1, "main", A, merge_commit, "2026-12-22T09:00:00Z")
    )
    gitlab.add_range(
        1,
        A,
        merge_commit,
        [
            make_commit(original, email="dev@example.com"),
            make_commit(merge_commit, email="merger@example.com"),
        ],
    )
    gitlab.add_mr(
        1,
        4,
        source_branch="feature/work",
        target_branch="main",
        sha=original,
        merge_commit_sha=merge_commit,
        commits=[make_commit(original, email="dev@example.com")],
    )

    result = run_collect(gitlab, email="dev@example.com")

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [original]
    assert result["commits"][0]["branch"] == "main"


def test_squash_result_is_not_a_contribution_for_merger_and_originals_stay_with_author():
    # Author's report: the original commit arrives through an observed source push.
    author_gitlab = FakeGitLab()
    author_gitlab.add_project(1, "team/repo")
    original = sha("1")
    squash_commit = sha("8")
    author_gitlab.events.append(
        make_push_event(
            1, "feature/work", A, original, "2026-12-22T08:00:00Z", event_id=1
        )
    )
    author_gitlab.add_range(
        1, A, original, [make_commit(original, email="dev@example.com")]
    )
    author_gitlab.add_mr(
        1,
        5,
        source_branch="feature/work",
        target_branch="main",
        sha=original,
        squash_commit_sha=squash_commit,
        commits=[make_commit(original, email="dev@example.com")],
    )

    author_result = run_collect(author_gitlab, email="dev@example.com")
    assert author_result["status"] == "complete"
    assert [row["sha"] for row in author_result["commits"]] == [original]

    # Merger's report: the only observed push is the squash result on main.
    merger_gitlab = FakeGitLab()
    merger_gitlab.add_project(1, "team/repo")
    merger_gitlab.events.append(
        make_push_event(1, "main", A, squash_commit, "2026-12-22T09:00:00Z")
    )
    merger_gitlab.add_range(
        1,
        A,
        squash_commit,
        [make_commit(squash_commit, email="merger@example.com")],
    )
    merger_gitlab.add_mr(
        1,
        5,
        source_branch="feature/work",
        target_branch="main",
        sha=original,
        squash_commit_sha=squash_commit,
        commits=[make_commit(original, email="dev@example.com")],
    )

    merger_result = run_collect(merger_gitlab, email="merger@example.com")

    assert merger_result["status"] == "complete"
    assert merger_result["commits"] == []
    assert merger_result["gaps"] == []
    # Classification uses commit-scoped merge-request evidence, not broad
    # project lists or MR commit membership fallbacks.
    paths = merger_gitlab.paths()
    assert (
        "/api/v4/projects/1/repository/commits/" + squash_commit + "/merge_requests"
        in paths
    )
    assert "/api/v4/projects/1/merge_requests" not in paths
    assert not any("/merge_requests/5/commits" in path for path in paths)
    assert not any("/repository/compare" in path for path in paths)


def test_old_mr_generated_results_are_classified_without_period_window():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    normal = sha("2")
    old_merge_result = sha("8")
    old_squash_result = sha("9")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(
        1,
        A,
        "3" * 40,
        [
            make_commit(normal),
            make_commit(old_merge_result),
            make_commit(old_squash_result),
        ],
    )
    for generated_sha, field in [
        (old_merge_result, "merge_commit_sha"),
        (old_squash_result, "squash_commit_sha"),
    ]:
        gitlab.add_commit_mr(
            1,
            generated_sha,
            {
                "iid": 20,
                "source_branch": "ancient/source",
                "target_branch": "main",
                "sha": "7" * 40,
                "merge_commit_sha": (
                    old_merge_result if field == "merge_commit_sha" else None
                ),
                "squash_commit_sha": (
                    old_squash_result if field == "squash_commit_sha" else None
                ),
                "updated_at": "2026-10-01T10:00:00Z",
            },
        )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [normal]
    paths = gitlab.paths()
    assert "/api/v4/projects/1/merge_requests" not in paths
    assert (
        "/api/v4/projects/1/repository/commits/" + old_merge_result + "/merge_requests"
        in paths
    )
    assert (
        "/api/v4/projects/1/repository/commits/" + old_squash_result + "/merge_requests"
        in paths
    )


def test_unavailable_generated_result_classification_reports_incomplete():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    candidate = sha("1")
    normal = sha("2")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "3" * 40, [make_commit(candidate), make_commit(normal)])
    gitlab.commit_mrs[("1", candidate)] = (500, {"message": "boom"})

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [normal]
    assert any(
        gap["stage"] == "commit classification"
        and gap["reason"] == "commit classification unavailable"
        for gap in result["gaps"]
    )


def test_excluded_project_gets_no_targeted_mr_or_compare_lookups_and_sibling_survives():
    gitlab = FakeGitLab()
    gitlab.add_project(10, "group/excluded/repo")
    gitlab.add_project(11, "group/excluded-sibling/repo")
    gitlab.events.append(
        make_push_event(10, "main", A, sha("1"), "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(11, "main", A, sha("2"), "2026-12-22T09:00:00Z", event_id=2)
    )
    gitlab.add_mr(
        10,
        1,
        source_branch="main",
        target_branch="main",
        sha=sha("1"),
        commits=[make_commit(sha("1"))],
        merge_commit_sha=sha("1"),
    )
    gitlab.add_range(11, A, sha("2"), [make_commit(sha("2"))])

    result = run_collect(gitlab, excludes=["group/excluded"])

    assert result["status"] == "complete"
    assert [row["repo_name"] for row in result["commits"]] == [
        "group/excluded-sibling/repo"
    ]
    paths = gitlab.paths()
    assert "/api/v4/projects/10/merge_requests" not in paths
    assert "/api/v4/projects/10/merge_requests/1/commits" not in paths
    assert not any(path.startswith("/api/v4/projects/10/repository") for path in paths)
    assert "/api/v4/projects/11/repository/commits" in paths
    assert not any("/repository/compare" in path for path in paths)


def test_commit_classification_follows_all_pages_to_exclude_later_generated_result():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "3" * 40, [make_commit(commit_sha)])
    path = f"/api/v4/projects/1/repository/commits/{commit_sha}/merge_requests"
    gitlab.sequences[path] = [
        FakeResponse(
            [
                {
                    "iid": 1,
                    "source_branch": "feature/x",
                    "target_branch": "main",
                    "merge_commit_sha": None,
                    "squash_commit_sha": None,
                }
            ],
            links={"next": {"url": path + "?page=2"}},
        ),
        FakeResponse(
            [
                {
                    "iid": 2,
                    "source_branch": "feature/y",
                    "target_branch": "main",
                    "merge_commit_sha": None,
                    "squash_commit_sha": commit_sha,
                }
            ]
        ),
    ]

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert result["gaps"] == []
    matching_calls = [
        call for call in gitlab.calls if call["url"].split("?", 1)[0].endswith(path)
    ]
    assert len(matching_calls) == 2
    assert "page=2" in matching_calls[1]["url"]
    assert "/api/v4/projects/1/merge_requests" not in gitlab.paths()


@pytest.mark.parametrize(
    "second_page",
    [
        FakeResponse({"message": "boom"}, status_code=500),
        FakeResponse({"unexpected": "object"}),
    ],
)
def test_commit_classification_later_page_failure_or_malformed_is_incomplete(
    second_page,
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "3" * 40, [make_commit(commit_sha)])
    path = f"/api/v4/projects/1/repository/commits/{commit_sha}/merge_requests"
    gitlab.sequences[path] = [
        FakeResponse(
            [
                {
                    "iid": 1,
                    "source_branch": "feature/x",
                    "target_branch": "main",
                    "merge_commit_sha": None,
                    "squash_commit_sha": None,
                }
            ],
            links={"next": {"url": path + "?page=2"}},
        ),
        second_page,
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "commit classification"
        and gap["reason"] == "commit classification unavailable"
        for gap in result["gaps"]
    )
    matching_calls = [
        call for call in gitlab.calls if call["url"].split("?", 1)[0].endswith(path)
    ]
    assert len(matching_calls) == 2


def test_commit_classification_pagination_loop_is_unavailable_gap():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "3" * 40, [make_commit(commit_sha)])
    path = f"/api/v4/projects/1/repository/commits/{commit_sha}/merge_requests"
    gitlab.commit_mrs[("1", commit_sha)] = FakeResponse(
        [
            {
                "iid": 1,
                "source_branch": "feature/x",
                "target_branch": "main",
                "merge_commit_sha": None,
                "squash_commit_sha": None,
            }
        ],
        links={"next": {"url": path + "?page=2"}},
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "commit classification"
        and gap["reason"] == "commit classification unavailable"
        for gap in result["gaps"]
    )
    matching_calls = [
        call for call in gitlab.calls if call["url"].split("?", 1)[0].endswith(path)
    ]
    assert len(matching_calls) == 2


def _classification_mr(**overrides):
    mr = {
        "iid": 1,
        "source_branch": "feature/x",
        "target_branch": "main",
        "merge_commit_sha": None,
        "squash_commit_sha": None,
    }
    mr.update(overrides)
    return mr


def test_explicit_null_merge_squash_classification_fields_verify_ordinary_commit():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "3" * 40, [make_commit(commit_sha)])
    gitlab.commit_mrs[("1", commit_sha)] = [_classification_mr()]

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [commit_sha]
    assert result["gaps"] == []


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_merge",
        "missing_squash",
        "merge_number",
        "squash_empty",
        "merge_short",
        "squash_dict",
        "squash_match_with_missing_merge",
    ],
)
def test_missing_or_malformed_merge_squash_classification_fields_are_incomplete(
    mutation,
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "3" * 40, [make_commit(commit_sha)])
    mr = _classification_mr()
    if mutation == "missing_merge":
        del mr["merge_commit_sha"]
    elif mutation == "missing_squash":
        del mr["squash_commit_sha"]
    elif mutation == "merge_number":
        mr["merge_commit_sha"] = 123
    elif mutation == "squash_empty":
        mr["squash_commit_sha"] = ""
    elif mutation == "merge_short":
        mr["merge_commit_sha"] = "abc123"
    elif mutation == "squash_dict":
        mr["squash_commit_sha"] = {"bad": True}
    elif mutation == "squash_match_with_missing_merge":
        mr["squash_commit_sha"] = commit_sha
        del mr["merge_commit_sha"]
    gitlab.commit_mrs[("1", commit_sha)] = [mr]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["stage"] == "commit classification"
        and gap["reason"] == "malformed classification response"
        and (
            "merge_commit_sha" in gap["description"]
            or "squash_commit_sha" in gap["description"]
        )
        for gap in result["gaps"]
    )
    classification_calls = [
        call
        for call in gitlab.calls
        if call["url"]
        .split("?", 1)[0]
        .endswith(f"/api/v4/projects/1/repository/commits/{commit_sha}/merge_requests")
    ]
    assert len(classification_calls) == 1
