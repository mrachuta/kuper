import datetime

from support import (
    DecodeErrorResponse,
    FakeGitLab,
)
from support import FakeResponse as SupportFakeResponse
from support import make_commit, make_push_event, run_collect

from kuper import gitlab_activity as kuper


class FakeClock:
    def __init__(self, start=10.0):
        self.now = start
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class FakeResponse:
    def __init__(self, payload=None, status_code=200, links=None):
        self.payload = payload if payload is not None else []
        self.status_code = status_code
        self.links = links or {}
        self.headers = {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeClient:
    def __init__(self, handler, clock):
        self.handler = handler
        self.clock = clock
        self.calls = []

    def get(self, url, headers=None, params=None, timeout=None, allow_redirects=True):
        self.calls.append({"url": url, "params": params, "at": self.clock.monotonic()})
        return self.handler(url, params)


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

    def handler(url, params):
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

    client = FakeClient(handler, clock)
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
    return SupportFakeResponse(
        {"message": "too many requests"}, status_code=429, headers={}
    )


def test_terminal_throttle_in_optional_diff_marks_remaining_unavailable_cleanly():
    gitlab, first_sha, second_sha = _two_commit_gitlab()
    gitlab.diffs[("1", first_sha)] = _terminal_detail_response()

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert [row["sha"] for row in result["commits"]] == [first_sha, second_sha]
    assert all(row["detail"] == "unavailable" for row in result["commits"])
    assert all(row["diff"] == "" for row in result["commits"])
    assert result["detail"] == "unavailable"
    diff_paths = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_paths == [f"/api/v4/projects/1/repository/commits/{first_sha}/diff"]
    assert not any(
        gap["reason"] == "terminal throttling stop" for gap in result["gaps"]
    )


def test_optional_diff_terminal_throttle_leaves_existing_incomplete_result_unchanged():
    gitlab, first_sha, second_sha = _two_commit_gitlab()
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
    gitlab.diffs[("1", first_sha)] = _terminal_detail_response()

    result = run_collect(gitlab, fetch_diffs=True)

    assert result["status"] == "incomplete"
    assert {gap["reason"] for gap in result["gaps"]} == {"invalid branch reference"}
    assert any(gap["scope"] == "project 2 event 9" for gap in result["gaps"])
    assert [row["sha"] for row in result["commits"]] == [first_sha, second_sha]
    assert all(row["detail"] == "unavailable" for row in result["commits"])
    assert result["detail"] == "unavailable"
    diff_paths = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_paths == [f"/api/v4/projects/1/repository/commits/{first_sha}/diff"]
    assert not any(
        gap["reason"] == "terminal throttling stop" for gap in result["gaps"]
    )


def test_nonterminal_diff_decode_failure_permits_later_diff_and_keeps_rows():
    gitlab, first_sha, second_sha = _two_commit_gitlab()
    gitlab.diffs[("1", first_sha)] = DecodeErrorResponse()
    gitlab.diffs[("1", second_sha)] = SupportFakeResponse(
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

    assert result["status"] == "complete"
    assert result["gaps"] == []
    rows = {row["sha"]: row for row in result["commits"]}
    assert set(rows) == {first_sha, second_sha}
    assert rows[first_sha]["detail"] == "unavailable"
    assert rows[first_sha]["diff"] == ""
    assert rows[second_sha]["detail"] == "available"
    assert "+later-detail" in rows[second_sha]["diff"]
    assert result["detail"] == "unavailable"
    diff_paths = [path for path in gitlab.paths() if path.endswith("/diff")]
    assert diff_paths == [
        f"/api/v4/projects/1/repository/commits/{first_sha}/diff",
        f"/api/v4/projects/1/repository/commits/{second_sha}/diff",
    ]


def test_reporting_omitted_makes_no_diff_calls_for_multiple_commits():
    gitlab, first_sha, second_sha = _two_commit_gitlab()

    result = run_collect(gitlab, fetch_diffs=False)

    assert result["status"] == "complete"
    assert result["gaps"] == []
    assert result["detail"] == "not_requested"
    assert [row["sha"] for row in result["commits"]] == [first_sha, second_sha]
    assert all(row["detail"] == "not_requested" for row in result["commits"])
    assert not any(path.endswith("/diff") for path in gitlab.paths())
