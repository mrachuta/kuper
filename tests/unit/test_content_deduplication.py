"""Offline regressions for content-based commit deduplication."""

import datetime

from support import (
    FakeClock,
    FakeGitLab,
    FakeResponse,
    make_commit,
    make_push_event,
    run_collect,
)

from kuper.content_dedup import (
    InvalidDiffPayload,
    canonical_fingerprint,
    classify_diff_payload,
    normalize_diff_text,
)

BASE = "a" * 40


def sha_commit(char):
    return char * 40


def diff_entry(
    diff,
    old_path="a.py",
    new_path="a.py",
    new_file=False,
    deleted_file=False,
    renamed_file=False,
    a_mode="100644",
    b_mode="100644",
):
    entry = {
        "old_path": old_path,
        "new_path": new_path,
        "new_file": new_file,
        "deleted_file": deleted_file,
        "renamed_file": renamed_file,
        "diff": diff,
    }
    if a_mode is not None:
        entry["a_mode"] = a_mode
    if b_mode is not None:
        entry["b_mode"] = b_mode
    return entry


def add_push(gitlab, pid, branch, after, at, commits, before=BASE, event_id=1):
    gitlab.events.append(
        make_push_event(pid, branch, before, after, at, event_id=event_id)
    )
    gitlab.add_range(pid, before, after, commits)


def two_duplicate_gitlab():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    first = sha_commit("1")
    second = sha_commit("2")
    add_push(
        gitlab,
        1,
        "main",
        first,
        "2026-12-22T08:00:00Z",
        [make_commit(first, message="She says: hai!")],
        event_id=1,
    )
    add_push(
        gitlab,
        1,
        "main",
        second,
        "2026-12-22T09:00:00Z",
        [make_commit(second, message="Cherry picked")],
        before=first,
        event_id=2,
    )
    gitlab.add_diff(
        1,
        first,
        [diff_entry("@@ -1,2 +1,2 @@\n-old\n+new")],
    )
    gitlab.add_diff(
        1,
        second,
        [diff_entry("@@ -10,2 +20,2 @@\r\n-old\r\n+new")],
    )
    return gitlab, first, second


# --- T003: normalization and comparable collapse ------------------------


def test_canonical_fingerprint_ignores_hunk_headers_line_endings_and_entry_order():
    base = [diff_entry("@@ -1,2 +1,2 @@\n context\n-old\n+new\n")]
    shifted = [diff_entry("@@ -10,2 +20,2 @@\n context\n-old\n+new\n")]
    crlf = [diff_entry("@@ -1,2 +1,2 @@\r\n context\r\n-old\r\n+new\r\n")]
    assert canonical_fingerprint(base) == canonical_fingerprint(shifted)
    assert canonical_fingerprint(base) == canonical_fingerprint(crlf)

    ordered = [
        diff_entry("@@ -1 +1 @@\n+a\n", new_path="a.py"),
        diff_entry("@@ -1 +1 @@\n+b\n", new_path="b.py"),
    ]
    reversed_entries = list(reversed(ordered))
    assert canonical_fingerprint(ordered) == canonical_fingerprint(reversed_entries)


def test_canonical_fingerprint_preserves_indentation_and_includes_metadata():
    indented = [diff_entry("@@ -1 +1 @@\n+  value = 1\n")]
    spaced = [diff_entry("@@ -1 +1 @@\n+ value = 1\n")]
    assert canonical_fingerprint(indented) != canonical_fingerprint(spaced)

    plain = [diff_entry("@@ -1 +1 @@\n+x\n")]
    assert canonical_fingerprint(plain) != canonical_fingerprint(
        [diff_entry("@@ -1 +1 @@\n+x\n", b_mode="100755")]
    )
    assert canonical_fingerprint(plain) != canonical_fingerprint(
        [diff_entry("@@ -1 +1 @@\n+x\n", new_path="other.py")]
    )


def test_normalize_diff_text_strips_only_hunk_header_lines():
    text = "@@ -1,2 +3,4 @@ def header()\n line\n@@ -9 +9 @@\n+  keep spacing\n"
    assert normalize_diff_text(text) == " line\n+  keep spacing\n"


def test_classify_comparable_payload_exposes_fingerprint():
    result = classify_diff_payload([diff_entry("@@ -1 +1 @@\n+x\n")])
    assert result.comparable is True
    assert result.advisory_eligible is False
    assert result.fingerprint == canonical_fingerprint(
        [diff_entry("@@ -1 +1 @@\n+x\n")]
    )


def test_collector_collapses_identical_content_and_keeps_indentation_distinct():
    gitlab, first, second = two_duplicate_gitlab()
    third = sha_commit("3")
    add_push(
        gitlab,
        1,
        "main",
        third,
        "2026-12-22T10:00:00Z",
        [make_commit(third, message="Indented change")],
        before=second,
        event_id=3,
    )
    gitlab.add_diff(
        1,
        third,
        [diff_entry("@@ -1,2 +1,2 @@\n-old\n+  new")],
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert sorted(row["sha"] for row in result["commits"]) == [first, third] or sorted(
        row["sha"] for row in result["commits"]
    ) == [second, third]
    kept = [row for row in result["commits"] if row["sha"] != third]
    assert len(kept) == 1
    duplicate_entries = [
        item
        for item in result["advisories"]
        if item["advisory_type"] == "duplicate_content_merged"
    ]
    assert duplicate_entries == [
        {
            "advisory_type": "duplicate_content_merged",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]


def test_collector_collapses_across_projects_and_preserves_target_precedence_and_earliest_date():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "fork/repo")
    source_sha = sha_commit("1")
    target_sha = sha_commit("2")
    fork_sha = sha_commit("4")
    add_push(
        gitlab,
        1,
        "feature/source",
        source_sha,
        "2026-12-22T08:00:00Z",
        [make_commit(source_sha, message="Source commit")],
        event_id=1,
    )
    add_push(
        gitlab,
        1,
        "main",
        target_sha,
        "2026-12-22T09:00:00Z",
        [make_commit(target_sha, message="Target commit")],
        before=source_sha,
        event_id=2,
    )
    add_push(
        gitlab,
        2,
        "main",
        fork_sha,
        "2026-12-22T10:00:00Z",
        [make_commit(fork_sha, message="Fork commit")],
        event_id=3,
    )
    gitlab.add_mr(
        1,
        7,
        source_branch="feature/source",
        target_branch="main",
        sha=target_sha,
    )
    payload = [diff_entry("@@ -1 +1 @@\n+same change\n")]
    for pid, commit_sha in ((1, source_sha), (1, target_sha), (2, fork_sha)):
        gitlab.add_diff(pid, commit_sha, payload)

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert len(result["commits"]) == 1
    row = result["commits"][0]
    assert row["sha"] == target_sha
    assert row["repo_name"] == "team/repo"
    assert row["branch"] == "main"
    assert row["date"] == "2026-12-22 08:00"
    assert result["advisories"] == [
        {
            "advisory_type": "duplicate_content_merged",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 2,
        }
    ]
    assert len(gitlab.diff_calls) == 3


# --- T011: non-comparable classification --------------------------------


def test_classify_empty_list_is_non_comparable_without_advisory():
    result = classify_diff_payload([])
    assert result.comparable is False
    assert result.kind == "empty_list"
    assert result.advisory_eligible is False
    assert result.fingerprint is None


def test_classify_flagged_binary_and_missing_diff_are_non_comparable():
    flagged = classify_diff_payload(
        [dict(diff_entry("@@ -1 +1 @@\n+x\n"), too_large=True)]
    )
    assert flagged.comparable is False
    assert flagged.advisory_eligible is True

    collapsed = classify_diff_payload(
        [dict(diff_entry("@@ -1 +1 @@\n+x\n"), collapsed=True)]
    )
    assert collapsed.comparable is False
    assert collapsed.advisory_eligible is True

    binary = classify_diff_payload(
        [diff_entry("Binary files a/logo.png and b/logo.png differ\n")]
    )
    assert binary.comparable is False
    assert binary.kind == "binary"
    assert binary.advisory_eligible is True

    empty_text = classify_diff_payload(
        [diff_entry("", old_path="changed.py", new_path="changed.py")]
    )
    assert empty_text.comparable is False
    assert empty_text.kind == "missing_diff"
    assert empty_text.advisory_eligible is True


def test_classify_pure_metadata_only_changes_remain_comparable():
    renamed = classify_diff_payload(
        [
            diff_entry(
                "",
                old_path="old.py",
                new_path="new.py",
                renamed_file=True,
            )
        ]
    )
    assert renamed.comparable is True
    assert renamed.advisory_eligible is False

    mode_change = classify_diff_payload(
        [
            diff_entry(
                "",
                old_path="script.sh",
                new_path="script.sh",
                a_mode="100644",
                b_mode="100755",
            )
        ]
    )
    assert mode_change.comparable is True

    new_empty = classify_diff_payload(
        [diff_entry("", new_path="empty.txt", new_file=True)]
    )
    assert new_empty.comparable is True


def test_collector_keeps_binary_flagged_and_empty_commits_separate():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    binary_a = sha_commit("1")
    binary_b = sha_commit("2")
    flagged = sha_commit("3")
    empty_a = sha_commit("4")
    empty_b = sha_commit("5")
    for index, commit_sha in enumerate(
        (binary_a, binary_b, flagged, empty_a, empty_b), start=1
    ):
        add_push(
            gitlab,
            1,
            "main",
            commit_sha,
            f"2026-12-22T0{index}:00:00Z",
            [make_commit(commit_sha)],
            before=BASE if index == 1 else sha_commit(str(index - 1)),
            event_id=index,
        )
    gitlab.add_diff(
        1,
        binary_a,
        [diff_entry("Binary files a/logo.png and b/logo.png differ\n")],
    )
    gitlab.add_diff(
        1,
        binary_b,
        [diff_entry("Binary files a/logo.png and b/logo.png differ\n")],
    )
    gitlab.add_diff(
        1,
        flagged,
        [dict(diff_entry("@@ -1 +1 @@\n+x\n"), too_large=True)],
    )
    gitlab.add_diff(1, empty_a, [])
    gitlab.add_diff(1, empty_b, [])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert sorted(row["sha"] for row in result["commits"]) == sorted(
        [binary_a, binary_b, flagged, empty_a, empty_b]
    )
    assert result["advisories"] == [
        {
            "advisory_type": "non_comparable_diff",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 3,
        }
    ]


def test_collector_merges_identical_metadata_only_renames_but_keeps_noncomparables_during_duplicates():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    rename_a = sha_commit("1")
    rename_b = sha_commit("2")
    binary = sha_commit("3")
    duplicate_a = sha_commit("4")
    duplicate_b = sha_commit("5")
    commits = [rename_a, rename_b, binary, duplicate_a, duplicate_b]
    for index, commit_sha in enumerate(commits, start=1):
        add_push(
            gitlab,
            1,
            "main",
            commit_sha,
            f"2026-12-22T0{index}:00:00Z",
            [make_commit(commit_sha)],
            before=BASE if index == 1 else commits[index - 2],
            event_id=index,
        )
    rename_entry = diff_entry(
        "", old_path="old.py", new_path="new.py", renamed_file=True
    )
    for commit_sha in (rename_a, rename_b):
        gitlab.add_diff(1, commit_sha, [rename_entry])
    gitlab.add_diff(
        1, binary, [diff_entry("Binary files a/x.bin and b/x.bin differ\n")]
    )
    for commit_sha in (duplicate_a, duplicate_b):
        gitlab.add_diff(1, commit_sha, [diff_entry("@@ -1 +1 @@\n+same\n")])

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert len(result["commits"]) == 3
    assert any(row["sha"] in (rename_a, rename_b) for row in result["commits"])
    assert any(row["sha"] == binary for row in result["commits"])
    assert any(row["sha"] in (duplicate_a, duplicate_b) for row in result["commits"])
    advisories = {
        (item["advisory_type"], item["occurrence_count"])
        for item in result["advisories"]
    }
    assert advisories == {
        ("duplicate_content_merged", 2),
        ("non_comparable_diff", 1),
    }


# --- T016: fail-closed deduplication diff failures ---------------------


def test_diff_fetch_failure_omits_commit_adds_gap_and_preserves_verified_rows():
    gitlab, first, second = two_duplicate_gitlab()
    third = sha_commit("3")
    add_push(
        gitlab,
        1,
        "main",
        third,
        "2026-12-22T10:00:00Z",
        [make_commit(third)],
        before=second,
        event_id=3,
    )
    gitlab.diffs[("1", first)] = FakeResponse({"message": "boom"}, status_code=500)
    payload = [diff_entry("@@ -1 +1 @@\n+same change\n")]
    gitlab.add_diff(1, second, payload)
    gitlab.add_diff(1, third, payload)

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [second]
    dedup_gaps = [
        gap for gap in result["gaps"] if gap["stage"] == "content deduplication"
    ]
    assert dedup_gaps == [
        {
            "stage": "content deduplication",
            "scope": f"team/repo@main commit {first[:8]}",
            "reason": "unverified commit diff",
            "description": dedup_gaps[0]["description"],
        }
    ]
    assert "omitted" in dedup_gaps[0]["description"]
    assert "boom" not in dedup_gaps[0]["description"]
    assert result["advisories"] == [
        {
            "advisory_type": "duplicate_content_merged",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]


def test_invalid_entry_shape_and_field_type_fail_closed_with_gap_and_omission():
    for bad_payload in (
        ["not-an-object"],
        [dict(diff_entry("@@ -1 +1 @@\n+x\n"), diff=123)],
        [dict(diff_entry("@@ -1 +1 @@\n+x\n"), new_file="yes")],
    ):
        gitlab, first, second = two_duplicate_gitlab()
        gitlab.add_diff(1, first, bad_payload)

        result = run_collect(gitlab)

        assert result["status"] == "incomplete"
        assert [row["sha"] for row in result["commits"]] == [second]
        assert any(
            gap["stage"] == "content deduplication"
            and gap["reason"] == "unverified commit diff"
            and gap["scope"] == f"team/repo@main commit {first[:8]}"
            for gap in result["gaps"]
        )


def test_invalid_pagination_during_diff_fetch_fails_closed():
    gitlab, first, second = two_duplicate_gitlab()
    gitlab.add_diff(
        1,
        first,
        FakeResponse(
            [diff_entry("@@ -1 +1 @@\n+x\n")],
            links={
                "next": {
                    "url": "/api/v4/projects/999/repository/commits/"
                    + sha_commit("9")
                    + "/diff"
                }
            },
        ),
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert [row["sha"] for row in result["commits"]] == [second]
    assert any(
        gap["stage"] == "content deduplication"
        and gap["reason"] == "unverified commit diff"
        for gap in result["gaps"]
    )


def test_terminal_throttle_during_dedup_omits_remaining_without_further_requests():
    gitlab, first, second = two_duplicate_gitlab()
    gitlab.diffs[("1", first)] = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    dedup_gaps = {
        gap["scope"]
        for gap in result["gaps"]
        if gap["stage"] == "content deduplication"
        and gap["reason"] == "unverified commit diff"
    }
    assert dedup_gaps == {
        f"team/repo@main commit {first[:8]}",
        f"team/repo@main commit {second[:8]}",
    }
    assert (
        sum(
            1
            for gap in result["gaps"]
            if gap["stage"] == "request limit"
            and gap["reason"] == "terminal throttling stop"
        )
        == 1
    )
    assert [call["sha"] for call in gitlab.diff_calls] == [first]


def test_terminal_stop_before_dedup_omits_all_unverified_without_diff_reads():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    first = sha_commit("1")
    second = sha_commit("2")
    add_push(
        gitlab,
        1,
        "main",
        first,
        "2026-12-22T08:00:00Z",
        [make_commit(first)],
        event_id=1,
    )
    add_push(
        gitlab,
        1,
        "main",
        second,
        "2026-12-22T09:00:00Z",
        [make_commit(second)],
        before=first,
        event_id=2,
    )
    gitlab.reverse_ranges[("1", second, first)] = FakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )

    result = run_collect(gitlab)

    assert result["status"] == "incomplete"
    assert result["commits"] == []
    assert gitlab.diff_calls == []
    assert {
        gap["scope"]
        for gap in result["gaps"]
        if gap["stage"] == "content deduplication"
    } == {
        f"team/repo@main commit {first[:8]}",
        f"team/repo@main commit {second[:8]}",
    }
    assert any(
        gap["stage"] == "request limit" and gap["reason"] == "terminal throttling stop"
        for gap in result["gaps"]
    )


def test_single_commit_report_detail_failure_remains_non_fatal():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    only = sha_commit("1")
    add_push(
        gitlab,
        1,
        "main",
        only,
        "2026-12-22T08:00:00Z",
        [make_commit(only)],
        event_id=1,
    )
    gitlab.add_diff(1, only, FakeResponse({"message": "boom"}, status_code=500))

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["detail"] == "unavailable"
    assert len(result["commits"]) == 1
    assert result["commits"][0]["detail"] == "unavailable"
    assert result["commits"][0]["diff"] == ""
    assert [call["sha"] for call in gitlab.diff_calls] == [only]


# --- T022: request budget, pagination and run-local cache --------------


def test_zero_or_one_unique_identifier_makes_no_dedup_diff_requests():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    gitlab.add_project(2, "fork/repo")
    only = sha_commit("1")
    add_push(
        gitlab,
        1,
        "main",
        only,
        "2026-12-22T08:00:00Z",
        [make_commit(only)],
        event_id=1,
    )
    add_push(
        gitlab,
        2,
        "main",
        only,
        "2026-12-22T09:00:00Z",
        [make_commit(only)],
        event_id=2,
    )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert len(result["commits"]) == 1
    assert gitlab.diff_calls == []


def test_two_plus_identifiers_fetch_paginated_diff_once_per_representative_key_and_report_reuses_cache():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    first = sha_commit("1")
    second = sha_commit("2")
    add_push(
        gitlab,
        1,
        "main",
        first,
        "2026-12-22T08:00:00Z",
        [make_commit(first)],
        event_id=1,
    )
    add_push(
        gitlab,
        1,
        "main",
        second,
        "2026-12-22T09:00:00Z",
        [make_commit(second)],
        before=first,
        event_id=2,
    )
    page_one = diff_entry("@@ -1 +1 @@\n+alpha\n", new_path="a.py")
    page_two = diff_entry("@@ -1 +1 @@\n+beta\n", new_path="b.py")
    next_path = f"/api/v4/projects/1/repository/commits/{first}/diff?page=2"
    gitlab.add_diff_sequence(
        1,
        first,
        [
            FakeResponse([page_one], links={"next": {"url": next_path}}),
            FakeResponse([page_two]),
        ],
    )
    next_path_second = f"/api/v4/projects/1/repository/commits/{second}/diff?page=2"
    gitlab.add_diff_sequence(
        1,
        second,
        [
            FakeResponse([page_one], links={"next": {"url": next_path_second}}),
            FakeResponse([page_two]),
        ],
    )

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert len(result["commits"]) == 1
    row = result["commits"][0]
    assert row["detail"] == "available"
    assert "+alpha" in row["diff"] and "+beta" in row["diff"]
    assert result["advisories"] == [
        {
            "advisory_type": "duplicate_content_merged",
            "path_with_namespace": "team/repo",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]
    assert [call["sha"] for call in gitlab.diff_calls] == [
        first,
        first,
        second,
        second,
    ]
    assert gitlab.diff_calls[0]["params"]["per_page"] == 100
    assert gitlab.diff_calls[2]["params"]["per_page"] == 100


def test_excluded_projects_never_issue_dedup_diff_requests():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/excluded")
    gitlab.add_project(2, "team/included")
    excluded = sha_commit("1")
    first = sha_commit("2")
    second = sha_commit("3")
    add_push(
        gitlab,
        1,
        "main",
        excluded,
        "2026-12-22T07:00:00Z",
        [make_commit(excluded)],
        event_id=1,
    )
    add_push(
        gitlab,
        2,
        "main",
        first,
        "2026-12-22T08:00:00Z",
        [make_commit(first)],
        event_id=2,
    )
    add_push(
        gitlab,
        2,
        "main",
        second,
        "2026-12-22T09:00:00Z",
        [make_commit(second)],
        before=first,
        event_id=3,
    )
    payload = [diff_entry("@@ -1 +1 @@\n+same\n")]
    gitlab.add_diff(1, excluded, payload)
    gitlab.add_diff(2, first, payload)
    gitlab.add_diff(2, second, payload)

    result = run_collect(gitlab, excludes=["team/excluded"], fetch_diffs=True)

    assert result["status"] == "complete"
    assert [call["pid"] for call in gitlab.diff_calls] == ["2", "2"]
    assert not any("/projects/1/" in path for path in gitlab.paths())
    assert result["advisories"] == [
        {
            "advisory_type": "duplicate_content_merged",
            "path_with_namespace": "team/included",
            "branch": "main",
            "occurrence_count": 1,
        }
    ]


def test_dedup_diff_requests_obey_shared_three_per_second_rate_gate():
    gitlab = FakeGitLab()
    gitlab.add_project(1, "team/repo")
    commits = [sha_commit(str(index)) for index in range(1, 5)]
    previous = BASE
    for index, commit_sha in enumerate(commits, start=1):
        add_push(
            gitlab,
            1,
            "main",
            commit_sha,
            f"2026-12-22T0{index}:00:00Z",
            [make_commit(commit_sha)],
            before=previous,
            event_id=index,
        )
        previous = commit_sha
        gitlab.add_diff(
            1,
            commit_sha,
            [diff_entry(f"@@ -1 +1 @@\n+change {index}\n")],
        )

    result = run_collect(gitlab)

    assert result["status"] == "complete"
    assert len(result["commits"]) == 4
    starts = [call["at"] for call in gitlab.calls]
    for index, start in enumerate(starts):
        in_window = [other for other in starts[: index + 1] if 0 <= start - other < 1.0]
        assert len(in_window) <= 3
    assert [call["params"]["per_page"] for call in gitlab.diff_calls] == [100] * 4
