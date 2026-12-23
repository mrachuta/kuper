import datetime
import email.utils

import pytest
import requests

from kuper.gitlab_transport import (
    GitLabTransport,
    GitLabTransportError,
    redact_secret_value,
)


class FakeClock:
    def __init__(self, start=100.0):
        self.now = start
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class FakeResponse:
    def __init__(self, payload=None, status_code=200, links=None, headers=None):
        self.payload = payload if payload is not None else []
        self.status_code = status_code
        self.links = links or {}
        self.headers = headers or {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class RecordingClient:
    """Fake requests client: answers from a routing table or a callable."""

    def __init__(self, handler, clock):
        self.handler = handler
        self.clock = clock
        self.calls = []

    def get(self, url, headers=None, params=None, timeout=None, allow_redirects=True):
        self.calls.append(
            {
                "url": url,
                "headers": headers,
                "params": params,
                "timeout": timeout,
                "allow_redirects": allow_redirects,
                "at": self.clock.monotonic(),
            }
        )
        return self.handler(url, params, self.calls)


def make_transport(clock, handler, **kwargs):
    client = RecordingClient(handler, clock)
    transport = GitLabTransport(
        "https://gitlab.example",
        "secret-token",
        http_client=client,
        clock=clock.monotonic,
        sleeper=clock.sleep,
        **kwargs,
    )
    return transport, client


def test_gate_allows_three_combined_request_starts_per_rolling_second():
    clock = FakeClock()
    transport, client = make_transport(
        clock, lambda url, params, calls: FakeResponse([{"id": len(calls)}])
    )

    for _ in range(5):
        transport.get_json("https://gitlab.example/api/v4/user")

    starts = [call["at"] for call in client.calls]
    assert len(starts) == 5
    # First three start together at t=100; the fourth and fifth wait for a full
    # second to pass before the rolling window permits another start.
    assert starts[:3] == [100.0, 100.0, 100.0]
    assert starts[3] == 101.0
    assert starts[4] == 101.0
    for index, start in enumerate(starts):
        window = [other for other in starts[: index + 1] if 0 <= start - other < 1.0]
        assert len(window) <= 3
    assert clock.sleeps == [1.0]


def test_gate_counts_profile_and_pagination_together_and_waits_boundary():
    clock = FakeClock()
    transport, client = make_transport(
        clock, lambda url, params, calls: FakeResponse([{"id": 1}])
    )

    transport.get_json("https://gitlab.example/api/v4/user")
    transport.get_json("https://gitlab.example/api/v4/projects/1")
    clock.now = 100.5  # half a second later, third start is still in window
    transport.get_json("https://gitlab.example/api/v4/projects/2")
    # Fourth start right at the boundary of the first window is allowed only
    # after the oldest start is exactly one second old.
    clock.now = 100.999
    transport.get_json("https://gitlab.example/api/v4/projects/3")

    starts = [call["at"] for call in client.calls]
    assert starts[0:3] == [100.0, 100.0, 100.5]
    assert starts[3] == pytest.approx(101.0)
    assert clock.sleeps == [pytest.approx(0.001)]


def test_request_uses_bounded_timeout_get_only_and_no_redirect_following():
    clock = FakeClock()
    transport, client = make_transport(
        clock, lambda url, params, calls: FakeResponse({"id": 1}), timeout=7
    )

    transport.get_json("https://gitlab.example/api/v4/user", timeout=3)

    call = client.calls[0]
    assert call["timeout"] == 3
    assert call["allow_redirects"] is False
    assert call["headers"] == {"PRIVATE-TOKEN": "secret-token"}


def test_pagination_follows_same_origin_relative_next_links():
    clock = FakeClock()
    seen = []

    def handler(url, params, calls):
        seen.append((url, params))
        if len(seen) == 1:
            return FakeResponse(
                [{"id": 1}],
                links={"next": {"url": "/api/v4/items?page=2"}},
            )
        if len(seen) == 2:
            return FakeResponse(
                [{"id": 2}],
                links={"next": {"url": "https://gitlab.example/api/v4/items?page=3"}},
            )
        return FakeResponse([{"id": 3}])

    transport, client = make_transport(clock, handler)

    items = transport.get_paginated(
        "/api/v4/items", params={"per_page": 2}, context="test items"
    )

    assert items == [{"id": 1}, {"id": 2}, {"id": 3}]
    assert seen[0] == ("https://gitlab.example/api/v4/items", {"per_page": 2})
    assert seen[1][1] is None
    assert seen[2][1] is None
    assert all(call["allow_redirects"] is False for call in client.calls)


def test_off_origin_next_link_stops_before_forwarding_credentials():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            [{"id": 1}], links={"next": {"url": "https://evil.example/page-2"}}
        ),
    )

    with pytest.raises(GitLabTransportError, match="off-origin"):
        transport.get_paginated("/api/v4/items", context="test items")

    assert len(client.calls) == 1
    assert client.calls[0]["url"] == "https://gitlab.example/api/v4/items"
    assert "secret-token" not in str(client.calls[0]["url"])


def test_redirect_response_is_not_followed_and_hides_no_request():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse({"message": "moved"}, status_code=302),
    )

    with pytest.raises(GitLabTransportError, match="redirect"):
        transport.get_json("/api/v4/user", context="user profile")

    assert len(client.calls) == 1
    assert client.calls[0]["allow_redirects"] is False


def test_pagination_loop_is_detected_and_stopped():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            [{"id": 1}], links={"next": {"url": "/api/v4/loop"}}
        ),
    )

    with pytest.raises(GitLabTransportError, match="loop"):
        transport.get_paginated("/api/v4/loop", context="looping list")

    assert len(client.calls) == 1


def test_throttle_with_seconds_delay_waits_and_retries_once_through_gate():
    clock = FakeClock()
    responses = [
        FakeResponse(
            {"message": "too many"}, status_code=429, headers={"Retry-After": "2"}
        ),
        FakeResponse({"id": 1}),
        FakeResponse({"id": 2}),
        FakeResponse({"id": 3}),
        FakeResponse({"id": 4}),
    ]

    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    assert transport.get_json("/api/v4/user", context="user") == {"id": 1}
    assert len(client.calls) == 2
    assert client.calls[0]["at"] == 100.0
    assert client.calls[1]["at"] == 102.0
    assert clock.sleeps == [2.0]

    # Three attempts (original, retry, one more) already filled the window at
    # 102; the next request must wait, proving the retry used the same gate.
    assert transport.get_json("/api/v4/user") == {"id": 2}
    transport.get_json("/api/v4/user")
    transport.get_json("/api/v4/user")
    assert client.calls[4]["at"] >= 103.0
    assert all(call["at"] >= 102.0 for call in client.calls[1:])


def test_throttle_http_date_delay_is_honored():
    clock = FakeClock()
    now = datetime.datetime(2026, 12, 22, 12, 0, 0, tzinfo=datetime.timezone.utc)
    retry_at = now + datetime.timedelta(seconds=5)
    responses = [
        FakeResponse(
            {"message": "too many"},
            status_code=429,
            headers={"Retry-After": email.utils.format_datetime(retry_at, usegmt=True)},
        ),
        FakeResponse({"id": 1}),
    ]
    transport, client = make_transport(
        clock,
        lambda url, params, calls: responses.pop(0),
        wall_clock=lambda: now.timestamp(),
    )

    assert transport.get_json("/api/v4/user", context="user") == {"id": 1}
    assert clock.sleeps == [pytest.approx(5.0)]
    assert client.calls[1]["at"] == pytest.approx(105.0)


@pytest.mark.parametrize(
    "headers,match",
    [({}, "retry delay"), ({"Retry-After": "soon"}, "retry delay")],
)
def test_throttle_without_usable_delay_stops_without_retrying(headers, match):
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            {"message": "too many"}, status_code=429, headers=headers
        ),
    )

    with pytest.raises(GitLabTransportError, match=match):
        transport.get_json("/api/v4/user", context="user")

    assert len(client.calls) == 1
    assert clock.sleeps == []


def test_repeated_throttle_stops_after_single_explicit_retry():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            {"message": "too many"},
            status_code=429,
            headers={"Retry-After": "0"},
        ),
    )

    with pytest.raises(GitLabTransportError, match="throttl"):
        transport.get_json("/api/v4/user", context="user")

    assert len(client.calls) == 2


def test_unusable_excessive_delay_stops_without_retrying():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            {"message": "too many"},
            status_code=429,
            headers={"Retry-After": "3600"},
        ),
        max_retry_delay=60.0,
    )

    with pytest.raises(GitLabTransportError, match="cannot honor"):
        transport.get_json("/api/v4/user", context="user")

    assert len(client.calls) == 1


def test_terminal_throttle_stops_all_further_network_requests():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            {"message": "too many"},
            status_code=429,
            headers={"Retry-After": "1"},
        ),
    )

    with pytest.raises(GitLabTransportError, match="throttled again"):
        transport.get_json("/api/v4/user", context="user")

    assert len(client.calls) == 2
    assert transport.terminal_error is not None
    calls_at_terminal = len(client.calls)
    sleeps_at_terminal = list(clock.sleeps)

    with pytest.raises(GitLabTransportError, match="throttled again"):
        transport.get_json("/api/v4/projects/1", context="later required read")
    with pytest.raises(GitLabTransportError, match="throttled again"):
        transport.get_paginated("/api/v4/events", context="later list read")

    assert len(client.calls) == calls_at_terminal
    assert clock.sleeps == sleeps_at_terminal


def test_unhonorable_retry_delay_latches_terminal_and_blocks_later_requests():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            {"message": "too many"}, status_code=429, headers={"Retry-After": "9999"}
        ),
        max_retry_delay=60.0,
    )

    with pytest.raises(GitLabTransportError, match="cannot honor"):
        transport.get_json("/api/v4/user", context="user")

    assert transport.terminal_error is not None
    calls_at_terminal = len(client.calls)
    with pytest.raises(GitLabTransportError, match="cannot honor"):
        transport.get_json("/api/v4/user")

    assert len(client.calls) == calls_at_terminal


def test_missing_retry_delay_latches_terminal_and_blocks_pagination_continuations():
    clock = FakeClock()
    responses = [
        FakeResponse(
            [{"id": 1}],
            links={"next": {"url": "/api/v4/events?page=2"}},
        ),
        FakeResponse({"message": "too many"}, status_code=429, headers={}),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    with pytest.raises(GitLabTransportError, match="retry delay"):
        transport.get_paginated("/api/v4/events", context="events")

    assert transport.terminal_error is not None
    assert len(client.calls) == 2
    with pytest.raises(GitLabTransportError, match="retry delay"):
        transport.get_json("/api/v4/user")
    assert len(client.calls) == 2


@pytest.mark.parametrize(
    ("token", "text"),
    [
        ("*", "request failed at *"),
        ("**", "marker ** inside"),
        ("***", "HTTP *** failure"),
        ("*a*", "*a*a*"),
    ],
)
def test_genuine_marker_overlap_sanitizer_keeps_token_absent(token, text):
    class FailingClient:
        def get(self, *args, **kwargs):
            raise requests.exceptions.RequestException(text)

    transport = GitLabTransport(
        "https://gitlab.example", token, http_client=FailingClient()
    )
    with pytest.raises(GitLabTransportError) as exc:
        transport.get_json("/api/v4/user")
    sanitized = str(exc.value)
    assert token not in sanitized
    if set(token) == {"*"}:
        assert "*" not in sanitized
    assert "[REDACTED]" in sanitized
    assert redact_secret_value(text, token) in sanitized
