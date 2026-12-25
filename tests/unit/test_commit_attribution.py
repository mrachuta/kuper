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


# --- 004 regression coverage: E4 optional branch hints -----------------------


def test_invalid_optional_branch_labels_are_ignored_and_valid_alias_target_wins():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "aaa/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(
            2, "other", sha("3"), sha("4"), "2026-12-22T10:00:00Z", event_id=2
        )
    )
    gitlab.add_range(1, A, B, [make_commit(commit_sha)])
    gitlab.add_range(2, sha("3"), sha("4"), [make_commit(commit_sha)])
    gitlab.commit_mrs[("1", commit_sha)] = [
        _classification_mr(
            iid=10,
            source_branch="a..b",
            target_branch="refs/heads/main",
        )
    ]
    gitlab.commit_mrs[("2", commit_sha)] = [
        _classification_mr(
            iid=11,
            source_branch="refs/merge-requests/1/head",
            target_branch="bad name",
        )
    ]

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert len(result["commits"]) == 1
    row = result["commits"][0]
    assert row["sha"] == commit_sha
    assert row["repo_name"] == "team/repo"
    assert row["branch"] == "main"
    assert not any(
        gap["reason"] == "malformed classification response" for gap in result["gaps"]
    )


# --- 004 regression coverage: E2-E3 MR classification shape and fields -------


def _classification_fixture(response=None):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "3" * 40, [make_commit(commit_sha)])
    if response is not None:
        gitlab.commit_mrs[("1", commit_sha)] = response
    return gitlab, commit_sha


@pytest.mark.parametrize(
    "response,expected_fragment,forbidden_fragment",
    [
        (NullJsonResponse(), "expected a list response", "invalid JSON response"),
        (
            FakeResponse({"unexpected": "object"}),
            "expected a list response",
            "invalid JSON response",
        ),
        ((404, {"message": "not found"}), "HTTP 404", "invalid JSON response"),
        (DecodeErrorResponse(), "invalid JSON response", "parser excerpt"),
    ],
)
def test_wrong_missing_or_undecodable_mr_list_is_unavailable_not_malformed(
    response, expected_fragment, forbidden_fragment
):
    gitlab, _ = _classification_fixture(response)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "commit classification unavailable" in reasons
    assert "malformed classification response" not in reasons
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "commit classification unavailable"
    )
    assert gap["stage"] == "commit classification"
    assert expected_fragment in gap["description"]
    assert forbidden_fragment not in gap["description"]
    assert "secret-token" not in gap["description"]


def test_late_page_decode_failure_in_mr_list_is_unavailable_without_parser_text():
    gitlab, commit_sha = _classification_fixture()
    path = f"/api/v4/projects/1/repository/commits/{commit_sha}/merge_requests"
    gitlab.sequences[path] = [
        FakeResponse(
            [_classification_mr()],
            links={"next": {"url": path + "?page=2"}},
        ),
        DecodeErrorResponse(),
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "commit classification unavailable"
    )
    assert "invalid JSON response" in gap["description"]
    assert "parser excerpt" not in gap["description"]
    assert "secret-token" not in gap["description"]
    matching_calls = [
        call for call in gitlab.calls if call["url"].split("?", 1)[0].endswith(path)
    ]
    assert len(matching_calls) == 2


def test_non_object_mr_item_is_malformed_even_with_valid_records():
    gitlab, commit_sha = _classification_fixture(
        [_classification_mr(), "not-an-object"]
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "malformed classification response"
    )
    assert gap["stage"] == "commit classification"
    assert "non-object" in gap["description"]
    assert "not-an-object" not in gap["description"]


def test_empty_mr_list_is_valid_and_credits_ordinary_commit():
    gitlab, commit_sha = _classification_fixture([])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [commit_sha]


@pytest.mark.parametrize(
    "field,value",
    [
        ("merge_commit_sha", "secret-field-value-913"),
        ("squash_commit_sha", ""),
        ("merge_commit_sha", "abc123"),
        ("squash_commit_sha", "g" * 40),
        ("merge_commit_sha", {"bad": True}),
        ("squash_commit_sha", True),
        ("merge_commit_sha", ["a"]),
        ("squash_commit_sha", "1" * 39),
    ],
)
def test_malformed_required_mr_field_values_are_safe_and_malformed(field, value):
    gitlab, _ = _classification_fixture([_classification_mr(**{field: value})])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "malformed classification response"
    )
    assert gap["stage"] == "commit classification"
    assert field in gap["description"]
    if isinstance(value, str) and value:
        assert value not in gap["description"]


def test_malformed_record_takes_precedence_over_a_generated_match_in_the_list():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "3" * 40, [make_commit(commit_sha)])
    gitlab.commit_mrs[("1", commit_sha)] = [
        _classification_mr(squash_commit_sha=commit_sha),
        _classification_mr(iid=2, merge_commit_sha="bad"),
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "malformed classification response"
    )
    assert "merge_commit_sha" in gap["description"]


@pytest.mark.parametrize("field", ["merge_commit_sha", "squash_commit_sha"])
def test_case_insensitive_generated_match_is_excluded_while_ordinary_row_survives(
    field,
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    generated_sha = sha("1")
    ordinary_sha = sha("2")
    gitlab.events.append(
        make_push_event(1, "main", A, "3" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(
        1,
        A,
        "3" * 40,
        [make_commit(generated_sha), make_commit(ordinary_sha)],
    )
    gitlab.commit_mrs[("1", generated_sha)] = [
        _classification_mr(**{field: generated_sha.upper()})
    ]
    gitlab.commit_mrs[("1", ordinary_sha)] = [_classification_mr()]

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [ordinary_sha]


def test_scoped_classification_cache_reuses_evidence_but_builds_scope_descriptions():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(
            1, "main", "c" * 40, "d" * 40, "2026-12-22T10:00:00Z", event_id=2
        )
    )
    gitlab.add_range(1, A, B, [make_commit(commit_sha)])
    gitlab.events[-1]["push_data"]["commit_from"] = "e" * 40
    gitlab.events[-1]["push_data"]["commit_to"] = "f" * 40
    gitlab.add_range(1, "e" * 40, "f" * 40, [make_commit(commit_sha)])
    gitlab.commit_mrs[("1", commit_sha)] = [_classification_mr(merge_commit_sha="bad")]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    path = f"/api/v4/projects/1/repository/commits/{commit_sha}/merge_requests"
    matching_calls = [
        call for call in gitlab.calls if call["url"].split("?", 1)[0].endswith(path)
    ]
    assert len(matching_calls) == 1
    by_scope = {
        gap["scope"]: gap["description"]
        for gap in result["gaps"]
        if gap["reason"] == "malformed classification response"
    }
    assert set(by_scope) == {
        "team/repo@main event 1",
        "team/repo@main event 2",
    }
    for scope, description in by_scope.items():
        assert commit_sha[:8] in description
        assert scope in description
        assert "merge_commit_sha" in description


# --- 004 convergence T029: malformed explicit next entries mean incomplete --


def test_malformed_explicit_mr_next_entry_is_unavailable_not_empty_list():
    gitlab, commit_sha = _classification_fixture()
    path = f"/api/v4/projects/1/repository/commits/{commit_sha}/merge_requests"
    gitlab.sequences[path] = [FakeResponse([], links={"next": {"url": ""}})]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "commit classification unavailable"
    )
    assert gap["scope"] == "team/repo@main event 1"
    assert "malformed" in gap["description"]
    assert not any(
        gap["reason"] == "malformed classification response" for gap in result["gaps"]
    )


# --- 004 convergence T030: malformed-field diagnostics omit untrusted iid ---


@pytest.mark.parametrize("mutation", ["missing", "malformed"])
def test_malformed_mr_field_diagnostics_do_not_echo_untrusted_iid(mutation):
    untrusted_iid = "untrusted-iid-913 <script>alert(1)</script>"
    mr = _classification_mr(iid=untrusted_iid, merge_commit_sha="not-a-sha")
    if mutation == "missing":
        del mr["merge_commit_sha"]
    gitlab, commit_sha = _classification_fixture([mr])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "malformed classification response"
    )
    assert gap["scope"] == "team/repo@main event 1"
    assert "merge_commit_sha" in gap["description"]
    assert untrusted_iid not in gap["description"]
    assert "untrusted-iid-913" not in gap["description"]
    assert "<script>" not in gap["description"]
    assert "alert(1)" not in gap["description"]
    assert commit_sha[:8] in gap["description"]


# --- 004 convergence T031: interior refs branch hints ------------------------


@pytest.mark.parametrize(
    "case, expected_repo, expected_branch",
    [
        ("interior", "team/repo", "feature/refs/x"),
        ("nested", "aaa/repo", "other"),
    ],
)
def test_interior_refs_target_hint_is_recognized_while_nested_refs_is_ignored(
    case, expected_repo, expected_branch
):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "aaa/repo")
    commit_sha = sha("1")
    source_branch = "feature/refs/x" if case == "interior" else "main"
    gitlab.events.append(
        make_push_event(1, source_branch, A, B, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.events.append(
        make_push_event(
            2,
            "other",
            sha("3"),
            sha("4"),
            "2026-12-22T10:00:00Z",
            event_id=2,
        )
    )
    gitlab.add_range(1, A, B, [make_commit(commit_sha)])
    gitlab.add_range(2, sha("3"), sha("4"), [make_commit(commit_sha)])
    if case == "interior":
        gitlab.commit_mrs[("1", commit_sha)] = [
            _classification_mr(
                iid=20,
                source_branch="refs/heads/refs/x",
                target_branch="refs/heads/feature/refs/x",
            )
        ]
        gitlab.commit_mrs[("2", commit_sha)] = [_classification_mr(iid=21)]
    else:
        gitlab.commit_mrs[("1", commit_sha)] = [
            _classification_mr(iid=22, target_branch="refs/heads/refs/x")
        ]
        gitlab.commit_mrs[("2", commit_sha)] = [_classification_mr(iid=23)]

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert len(result["commits"]) == 1
    row = result["commits"][0]
    assert row["sha"] == commit_sha
    assert row["repo_name"] == expected_repo
    assert row["branch"] == expected_branch


# --- 004 convergence T033: oversized numeric pagination positions ------------


def test_oversized_mr_page_position_is_unavailable_not_empty_classification():
    huge_page = "9" * 5000
    gitlab, commit_sha = _classification_fixture()
    path = f"/api/v4/projects/1/repository/commits/{commit_sha}/merge_requests"
    gitlab.sequences[path] = [
        FakeResponse(
            [],
            links={"next": {"url": f"{path}?page={huge_page}"}},
        )
    ]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "commit classification unavailable"
    )
    assert gap["scope"] == "team/repo@main event 1"
    assert "page position" in gap["description"]
    matching_calls = [
        call for call in gitlab.calls if call["url"].split("?", 1)[0].endswith(path)
    ]
    assert len(matching_calls) == 1
    assert not any(
        gap["reason"] == "malformed classification response" for gap in result["gaps"]
    )


def _fallback_fixture(messages, path="team/repo"):
    gitlab = FakeGitLab()
    gitlab.add_project(1, path)
    shas = [sha(char) for char in "123456"[: len(messages)]]
    entries = [
        make_commit(commit_sha, message=message)
        for commit_sha, message in zip(shas, messages)
    ]
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "f" * 40, entries)
    return gitlab, shas


def test_message_reference_squash_match_excludes_generated_commit():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture([f"Fix issue\n\nSee merge request team/repo!42\n"])
    gitlab.add_merge_request_detail(
        "team/repo",
        42,
        {"merge_commit_sha": None, "squash_commit_sha": commit_sha},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []
    assert gitlab.merge_request_detail_reads == [
        {
            "raw_project": "team%2Frepo",
            "path": "team/repo",
            "iid": 42,
            "params": None,
        }
    ]


def test_message_reference_case_insensitive_merge_match_excludes_generated_commit():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(["See merge request team/repo!7"])
    gitlab.add_merge_request_detail(
        "team/repo",
        7,
        {"merge_commit_sha": commit_sha.upper(), "squash_commit_sha": None},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []


@pytest.mark.parametrize(
    "merge_sha,squash_sha",
    [
        (None, "9" * 40),
        ("8" * 40, None),
        ("8" * 40, "9" * 40),
    ],
)
def test_valid_lookup_non_match_keeps_commit_normal(merge_sha, squash_sha):
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(["See merge request team/repo!42"])
    gitlab.add_merge_request_detail(
        "team/repo",
        42,
        {"merge_commit_sha": merge_sha, "squash_commit_sha": squash_sha},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [commit_sha]
    assert len(gitlab.merge_request_detail_reads) == 1


@pytest.mark.parametrize(
    "message",
    [
        "See merge request !42",
        "See merge request team repo!42",
        "See merge request team/repo 42",
        "See merge request team/repo!0",
        "See merge request team/repo!abc",
        "See merge request team/repo!",
        "see merge request team/repo!42",
        "See merge request !",
        "See merge request template for details",
    ],
)
def test_message_without_matching_reference_makes_no_detail_read(message):
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture([message])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [commit_sha]
    assert gitlab.merge_request_detail_reads == []


def test_nested_namespace_reference_requests_encoded_path_without_extra_lookup():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(
        ["Subject\n\nSee merge request group/sub/project!42\n"]
    )
    gitlab.add_merge_request_detail(
        "group/sub/project",
        42,
        {"merge_commit_sha": None, "squash_commit_sha": commit_sha},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert gitlab.merge_request_detail_reads == [
        {
            "raw_project": "group%2Fsub%2Fproject",
            "path": "group/sub/project",
            "iid": 42,
            "params": None,
        }
    ]
    assert (
        gitlab.paths().count("/api/v4/projects/group%2Fsub%2Fproject/merge_requests/42")
        == 1
    )
    assert not any(
        path.startswith("/api/v4/projects/group") and "/merge_requests/42" not in path
        for path in gitlab.paths()
    )


def test_repeated_reference_across_commits_reuses_cached_detail_lookup():
    gitlab, shas = _fallback_fixture(
        [
            "See merge request team/repo!0042",
            "Other subject\n\nSee merge request team/repo!42\n",
        ]
    )
    gitlab.add_merge_request_detail(
        "team/repo",
        42,
        {"merge_commit_sha": None, "squash_commit_sha": shas[0]},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [shas[1]]
    assert len(gitlab.merge_request_detail_reads) == 1


def test_matching_reference_deduplicated_with_leading_zero_in_one_message():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(
        ["See merge request team/repo!0042 and See merge request team/repo!42"]
    )
    gitlab.add_merge_request_detail(
        "team/repo",
        42,
        {"merge_commit_sha": None, "squash_commit_sha": commit_sha},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert [read["iid"] for read in gitlab.merge_request_detail_reads] == [42]


def test_multiple_distinct_references_verify_each_and_exclude_on_any_match():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(
        ["See merge request team/repo!1 and See merge request team/other!2"]
    )
    gitlab.add_merge_request_detail(
        "team/repo",
        1,
        {"merge_commit_sha": None, "squash_commit_sha": "9" * 40},
    )
    gitlab.add_merge_request_detail(
        "team/other",
        2,
        {"merge_commit_sha": commit_sha, "squash_commit_sha": None},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert [
        (read["path"], read["iid"]) for read in gitlab.merge_request_detail_reads
    ] == [
        ("team/repo", 1),
        ("team/other", 2),
    ]


def test_non_matching_author_with_matching_committer_email_skips_fallback():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    entry = make_commit(
        commit_sha,
        email="colleague@example.com",
        message="See merge request team/repo!42",
    )
    entry["committer_email"] = "dev@example.com"
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "f" * 40, [entry])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["commits"] == []
    assert gitlab.merge_request_detail_reads == []


def test_multi_parent_commit_with_matching_reference_skips_fallback():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commit_sha = sha("1")
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(
        1,
        A,
        "f" * 40,
        [
            make_commit(
                commit_sha,
                message="See merge request team/repo!42",
                parent_ids=[sha("a"), sha("b")],
            )
        ],
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []
    assert gitlab.merge_request_detail_reads == []


def test_non_empty_commit_scoped_list_with_reference_skips_fallback():
    gitlab, shas = _fallback_fixture(["See merge request team/repo!42"])
    gitlab.commit_mrs[("1", shas[0])] = [_classification_mr()]

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert [row["sha"] for row in result["commits"]] == [shas[0]]
    assert gitlab.merge_request_detail_reads == []


def test_failed_commit_scoped_list_with_reference_skips_fallback():
    gitlab, shas = _fallback_fixture(["See merge request team/repo!42"])
    gitlab.commit_mrs[("1", shas[0])] = (404, {"message": "not found"})

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["reason"] == "commit classification unavailable" for gap in result["gaps"]
    )
    assert gitlab.merge_request_detail_reads == []


def test_malformed_commit_scoped_list_with_reference_skips_fallback():
    gitlab, shas = _fallback_fixture(["See merge request team/repo!42"])
    gitlab.commit_mrs[("1", shas[0])] = [{"iid": 1}]

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert any(
        gap["reason"] == "malformed classification response" for gap in result["gaps"]
    )
    assert gitlab.merge_request_detail_reads == []


@pytest.mark.parametrize(
    "response,reason",
    [
        ((404, {"message": "not found"}), "commit classification unavailable"),
        (DecodeErrorResponse(), "commit classification unavailable"),
        (NullJsonResponse(), "commit classification unavailable"),
        (FakeResponse("not an object"), "commit classification unavailable"),
        ({"merge_commit_sha": None}, "malformed classification response"),
        ({"squash_commit_sha": None}, "malformed classification response"),
    ],
)
def test_failed_or_malformed_detail_lookup_fails_closed(response, reason):
    gitlab, shas = _fallback_fixture(["See merge request team/repo!42"])
    gitlab.add_merge_request_detail("team/repo", 42, response)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["stage"] == "commit classification" and gap["reason"] == reason
    )
    assert gap["scope"] == "team/repo@main event 1"
    assert shas[0][:8] in gap["description"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("merge_commit_sha", ""),
        ("squash_commit_sha", "abc123"),
        ("merge_commit_sha", "g" * 40),
        ("squash_commit_sha", {"bad": True}),
        ("merge_commit_sha", True),
        ("squash_commit_sha", 123),
        ("merge_commit_sha", ["a"]),
        ("squash_commit_sha", "1" * 39),
        ("merge_commit_sha", "secret-field-value-913"),
    ],
)
def test_malformed_detail_required_fields_fail_closed_without_echo(field, value):
    gitlab, shas = _fallback_fixture(["See merge request team/repo!42"])
    response = {"merge_commit_sha": None, "squash_commit_sha": None}
    response[field] = value
    gitlab.add_merge_request_detail("team/repo", 42, response)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["reason"] == "malformed classification response"
    )
    assert gap["stage"] == "commit classification"
    assert field in gap["description"]
    if isinstance(value, str) and value:
        assert value not in gap["description"]
    assert "secret-field-value-913" not in gap["description"]


def test_cached_failed_detail_lookup_reused_for_second_commit_without_request():
    gitlab, shas = _fallback_fixture(
        [
            "See merge request team/repo!42",
            "Second\n\nSee merge request team/repo!42",
        ]
    )
    gitlab.add_merge_request_detail("team/repo", 42, (404, {"message": "gone"}))

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gaps = [
        gap
        for gap in result["gaps"]
        if gap["stage"] == "commit classification"
        and gap["reason"] == "commit classification unavailable"
    ]
    assert len(gaps) == 1
    assert gaps[0]["scope"] == "team/repo@main event 1"
    assert shas[0][:8] in gaps[0]["description"]
    assert len(gitlab.merge_request_detail_reads) == 1


def test_matching_reference_stops_before_later_matching_reference():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(
        ["See merge request team/repo!1 and See merge request team/other!2"]
    )
    gitlab.add_merge_request_detail(
        "team/repo",
        1,
        {"merge_commit_sha": None, "squash_commit_sha": commit_sha},
    )
    gitlab.add_merge_request_detail(
        "team/other",
        2,
        {"merge_commit_sha": None, "squash_commit_sha": commit_sha},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []
    assert [
        (read["path"], read["iid"]) for read in gitlab.merge_request_detail_reads
    ] == [("team/repo", 1)]


def test_multiple_references_short_circuit_after_first_failure():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(
        ["See merge request team/other!2 and See merge request team/repo!1"]
    )
    gitlab.add_merge_request_detail("team/other", 2, (404, {"message": "not found"}))
    gitlab.add_merge_request_detail(
        "team/repo",
        1,
        {"merge_commit_sha": None, "squash_commit_sha": commit_sha},
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert [
        (read["path"], read["iid"]) for read in gitlab.merge_request_detail_reads
    ] == [("team/other", 2)]


def test_terminal_throttle_during_detail_lookup_stops_reads_and_preserves_gap():
    gitlab, _ = _fallback_fixture(["See merge request team/repo!42"])
    gitlab.add_merge_request_detail("team/repo", 42, (429, {"message": "slow"}))
    gitlab.add_project(2, "team/other")
    gitlab.events.append(
        make_push_event(2, "main", A, "e" * 40, "2026-12-22T10:00:00Z", event_id=2)
    )
    gitlab.add_range(2, A, "e" * 40, [make_commit(sha("e"))])

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    reasons = {gap["reason"] for gap in result["gaps"]}
    assert "commit classification unavailable" in reasons
    assert "terminal throttling stop" in reasons
    assert len(gitlab.merge_request_detail_reads) == 1
    assert gitlab.paths()[-1].endswith("/api/v4/projects/team%2Frepo/merge_requests/42")


def _single_commit_entry_fixture(entry_sha, entry):
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.events.append(
        make_push_event(1, "main", A, "f" * 40, "2026-12-22T09:00:00Z", event_id=1)
    )
    gitlab.add_range(1, A, "f" * 40, [entry])
    return gitlab, entry_sha


@pytest.mark.parametrize(
    "mutation",
    ["missing", "null", "number", "boolean", "list", "dict"],
)
def test_invalid_message_on_fallback_eligible_commit_fails_closed(mutation):
    commit_sha = sha("1")
    entry = make_commit(commit_sha, message="placeholder")
    if mutation == "missing":
        del entry["message"]
    elif mutation == "null":
        entry["message"] = None
    elif mutation == "number":
        entry["message"] = 77731
    elif mutation == "boolean":
        entry["message"] = True
    elif mutation == "list":
        entry["message"] = ["secret-message-value-913"]
    else:
        entry["message"] = {"secret-message-value-913": True}
    gitlab, _ = _single_commit_entry_fixture(commit_sha, entry)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["stage"] == "commit classification"
        and gap["reason"] == "malformed classification response"
    )
    assert "message" in gap["description"]
    assert "secret-message-value-913" not in gap["description"]
    assert "77731" not in gap["description"]
    assert gitlab.merge_request_detail_reads == []


def test_first_matching_reference_stops_before_later_references():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(
        ["See merge request team/repo!1 and See merge request team/other!2"]
    )
    gitlab.add_merge_request_detail(
        "team/repo", 1, {"merge_commit_sha": commit_sha, "squash_commit_sha": None}
    )
    gitlab.add_merge_request_detail("team/other", 2, (404, {"message": "gone"}))

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []
    assert [
        (read["path"], read["iid"]) for read in gitlab.merge_request_detail_reads
    ] == [("team/repo", 1)]


def test_bounded_reference_verification_checks_first_five_in_order():
    commit_sha = sha("1")
    references = [(f"team/r{index}", index + 1) for index in range(6)]
    message = " and ".join(
        f"See merge request {path}!{iid}" for path, iid in references
    )
    gitlab, _ = _fallback_fixture([message])
    for path, iid in references[:5]:
        gitlab.add_merge_request_detail(
            path,
            iid,
            {"merge_commit_sha": None, "squash_commit_sha": "9" * 40},
        )
    gitlab.add_merge_request_detail(
        references[-1][0],
        references[-1][1],
        {"merge_commit_sha": None, "squash_commit_sha": commit_sha},
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [commit_sha]
    assert [
        (read["path"], read["iid"]) for read in gitlab.merge_request_detail_reads
    ] == references[:5]


def test_ordered_references_verify_until_match_then_stop():
    commit_sha = sha("1")
    message = (
        "See merge request team/one!1 and See merge request team/two!2 "
        "and See merge request team/three!3"
    )
    gitlab, _ = _fallback_fixture([message])
    gitlab.add_merge_request_detail(
        "team/one", 1, {"merge_commit_sha": None, "squash_commit_sha": "9" * 40}
    )
    gitlab.add_merge_request_detail(
        "team/two",
        2,
        {"merge_commit_sha": commit_sha, "squash_commit_sha": None},
    )
    gitlab.add_merge_request_detail("team/three", 3, (404, {"message": "gone"}))

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []
    assert [
        (read["path"], read["iid"]) for read in gitlab.merge_request_detail_reads
    ] == [("team/one", 1), ("team/two", 2)]


def test_excluded_referenced_project_detail_read_is_exclusion_evidence_only():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(["See merge request excluded/other!42"])
    gitlab.add_merge_request_detail(
        "excluded/other",
        42,
        {"merge_commit_sha": None, "squash_commit_sha": commit_sha},
    )

    result = run_collect(gitlab, excludes=["excluded"])

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["commits"] == []
    assert all(row["repo_name"] != "excluded/other" for row in result["commits"])
    assert gitlab.merge_request_detail_reads == [
        {
            "raw_project": "excluded%2Fother",
            "path": "excluded/other",
            "iid": 42,
            "params": None,
        }
    ]
    excluded_paths = [path for path in gitlab.paths() if "excluded" in path]
    assert excluded_paths == ["/api/v4/projects/excluded%2Fother/merge_requests/42"]
    assert all(call["allow_redirects"] is False for call in gitlab.calls)


def test_excluded_referenced_project_cross_origin_redirect_is_refused():
    commit_sha = sha("1")
    gitlab, _ = _fallback_fixture(["See merge request excluded/other!42"])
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
    assert result["commits"] == []
    gap = next(
        gap
        for gap in result["gaps"]
        if gap["stage"] == "commit classification"
        and gap["reason"] == "commit classification unavailable"
    )
    assert commit_sha[:8] in gap["description"]
    assert "redirect" in gap["description"].lower()
    assert len(gitlab.merge_request_detail_reads) == 1
    assert all(
        call["url"].startswith("https://gitlab.example/") for call in gitlab.calls
    )
    assert all(call["allow_redirects"] is False for call in gitlab.calls)
    assert not any("evil.example" in call["url"] for call in gitlab.calls)
