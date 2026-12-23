import datetime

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
