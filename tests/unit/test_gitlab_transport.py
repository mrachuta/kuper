import datetime
import email.utils
import io
import urllib.parse

import pytest
import requests
from support import (
    DecodeErrorResponse,
)
from support import FakeClock as SupportFakeClock
from support import FakeResponse, NullJsonResponse, RecordingClient
from support import make_gitlab_transport as make_transport
from support import make_real_response, patch_redaction_markers

from kuper import gitlab_transport
from kuper.gitlab_transport import (
    GitLabTransport,
    GitLabTransportError,
    redact_secret_value,
)


class FakeClock(SupportFakeClock):
    def __init__(self, start=100.0):
        super().__init__(start=start)


def test_gate_allows_three_combined_request_starts_per_rolling_second():
    clock = FakeClock()
    transport, client = make_transport(
        clock, lambda url, params, calls: FakeResponse({"id": len(calls)})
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
        clock, lambda url, params, calls: FakeResponse({"id": 1})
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


# --- 004 regression coverage: read failures, continuation, retry and gate ----


def parse_url_query(url):
    pairs = urllib.parse.parse_qsl(
        urllib.parse.urlsplit(url).query, keep_blank_values=True
    )
    return dict(pairs), pairs


def test_decode_failure_is_typed_safe_and_never_retried_or_latched():
    clock = FakeClock()
    responses = [
        DecodeErrorResponse(),
        FakeResponse({"ok": True}),
        FakeResponse([]),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_json("/api/v4/user", context="user")

    error = exc.value
    assert error.kind == "invalid_json"
    assert "invalid JSON response" in str(error)
    assert "secret-token" not in str(error)
    assert "parser excerpt" not in str(error)
    assert "<b>" not in str(error)
    assert len(client.calls) == 1
    assert clock.sleeps == []
    assert transport.terminal_error is None

    # A fresh independent read still succeeds; decode failures never latch.
    assert transport.get_json("/api/v4/user", context="user") == {"ok": True}
    assert transport.get_paginated("/api/v4/items", context="items") == []
    assert len(client.calls) == 3


def test_paginated_decode_failure_on_first_or_later_page_discards_the_list():
    for later in (False, True):
        clock = FakeClock()
        if later:
            responses = [
                FakeResponse([{"id": 1}], links={"next": {"url": "?page=2"}}),
                DecodeErrorResponse(),
            ]
        else:
            responses = [DecodeErrorResponse()]
        transport, client = make_transport(
            clock,
            lambda url, params, calls, responses=responses: responses.pop(0),
        )

        with pytest.raises(GitLabTransportError) as exc:
            transport.get_paginated("/api/v4/items", context="items")

        assert exc.value.kind == "invalid_json"
        assert "invalid JSON response" in str(exc.value)
        assert "parser excerpt" not in str(exc.value)
        assert len(client.calls) == (2 if later else 1)
        assert clock.sleeps == []
        assert transport.terminal_error is None


def test_valid_json_null_is_a_wrong_shape_not_invalid_json_or_empty():
    clock = FakeClock()
    transport, client = make_transport(
        clock, lambda url, params, calls: NullJsonResponse()
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_json("/api/v4/user", context="user")
    assert exc.value.kind == "wrong_shape"
    assert "expected an object response" in str(exc.value)
    assert "invalid JSON response" not in str(exc.value)

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_paginated("/api/v4/items", context="items")
    assert exc.value.kind == "wrong_shape"
    assert "expected a list response" in str(exc.value)
    assert "invalid JSON response" not in str(exc.value)

    assert len(client.calls) == 2
    assert clock.sleeps == []
    assert transport.terminal_error is None


def test_incorrect_top_level_shape_is_distinct_from_http_and_network_failures():
    clock = FakeClock()
    responses = [
        FakeResponse([{"id": 1}]),
        FakeResponse({"unexpected": "object"}),
        FakeResponse({"message": "boom"}, status_code=500),
    ]

    def failing_client_get(*args, **kwargs):
        raise requests.exceptions.ConnectionError("network unavailable")

    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    for call, expected_kind in [
        (lambda: transport.get_json("/api/v4/user", context="user"), "wrong_shape"),
        (
            lambda: transport.get_paginated("/api/v4/items", context="items"),
            "wrong_shape",
        ),
        (lambda: transport.get_json("/api/v4/user", context="user"), "http"),
    ]:
        with pytest.raises(GitLabTransportError) as exc:
            call()
        assert exc.value.kind == expected_kind
        assert "invalid JSON response" not in str(exc.value)

    network_clock = FakeClock()
    network_transport = GitLabTransport(
        "https://gitlab.example",
        "secret-token",
        http_client=type("Failing", (), {"get": staticmethod(failing_client_get)})(),
        clock=network_clock.monotonic,
        sleeper=network_clock.sleep,
    )
    with pytest.raises(GitLabTransportError) as exc:
        network_transport.get_json("/api/v4/user", context="user")
    assert exc.value.kind == "http"
    assert transport.terminal_error is None
    assert network_transport.terminal_error is None
    assert len(client.calls) == 3


def _pagination_handler(responses, seen):
    def handler(url, params, calls):
        seen.append((url, params))
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    return handler


def test_pagination_accepts_absolute_root_query_relative_and_sparse_links():
    cases = [
        ("absolute", "https://gitlab.example/api/v4/items?page=2", False),
        ("root_relative", "/api/v4/items?page=2", False),
        ("query_relative", "?page=2", False),
        ("sparse", "?page=2", True),
    ]
    for name, next_link, omit_filters in cases:
        clock = FakeClock()
        seen = []
        first = FakeResponse([{"id": 1}], links={"next": {"url": next_link}})
        transport, client = make_transport(
            clock, _pagination_handler([first, FakeResponse([{"id": 2}])], seen)
        )
        params = {"per_page": 2}
        if name != "sparse":
            params = {"per_page": 2}
        items = transport.get_paginated("/api/v4/items", params=params, context="items")
        assert items == [{"id": 1}, {"id": 2}], name
        assert len(client.calls) == 2, name
        assert seen[0][1] == {"per_page": 2}
        assert seen[1][1] is None
        query, pairs = parse_url_query(client.calls[1]["url"])
        assert query["page"] == "2", name
        assert query["per_page"] == "2", name
        assert pairs.count(("per_page", "2")) == 1
        assert all(sleep > 0 for sleep in clock.sleeps)


def test_pagination_with_configured_base_subpath_and_query_relative_link():
    clock = FakeClock()
    responses = [
        FakeResponse(
            [{"id": 1}],
            links={"next": {"url": "/gitlab/api/v4/items?page=2"}},
        ),
        FakeResponse([{"id": 2}]),
    ]
    client = RecordingClient(lambda url, params, calls: responses.pop(0), clock)
    transport = GitLabTransport(
        "https://gitlab.example/gitlab",
        "secret-token",
        http_client=client,
        clock=clock.monotonic,
        sleeper=clock.sleep,
    )

    items = transport.get_paginated(
        "/api/v4/items", params={"per_page": 5}, context="items"
    )

    assert items == [{"id": 1}, {"id": 2}]
    assert [
        call["url"].split("gitlab.example", 1)[1].split("?")[0] for call in client.calls
    ] == [
        "/gitlab/api/v4/items",
        "/gitlab/api/v4/items",
    ]
    query, _ = parse_url_query(client.calls[1]["url"])
    assert query == {"per_page": "5", "page": "2"}


def test_pagination_allows_explicit_matching_range_filter_and_empty_first_page():
    clock = FakeClock()
    ref = "a" * 40 + ".." + "b" * 40
    first = FakeResponse(
        [],
        links={
            "next": {
                "url": "/api/v4/projects/1/repository/commits?page=2&ref_name=" + ref
            }
        },
    )
    seen = []
    transport, client = make_transport(
        clock,
        _pagination_handler([first, FakeResponse([{"id": "c"}])], seen),
    )
    items = transport.get_paginated(
        "/api/v4/projects/1/repository/commits",
        params={"ref_name": ref, "per_page": 100},
        context="range",
    )
    assert items == [{"id": "c"}]
    query, pairs = parse_url_query(client.calls[1]["url"])
    assert query == {"page": "2", "ref_name": ref, "per_page": "100"}
    assert pairs.count(("ref_name", ref)) == 1


@pytest.mark.parametrize(
    "next_link,match",
    [
        ("/api/v4/other?page=2", "route"),
        ("/api/v4/items?page=2&ref_name=x", "unexpected"),
        ("/api/v4/items?page=2&after=2026-12-24", "filter"),
        ("/api/v4/items?page=2&per_page=7", "filter"),
        ("/api/v4/items?page=2&page=3", "duplicate"),
        ("/api/v4/items?page=2&per_page=1&per_page=1", "duplicate"),
        ("/api/v4/items?page=zero", "page"),
        ("https://evil.example/api/v4/items?page=2", "off-origin"),
        ("ftp://gitlab.example/api/v4/items?page=2", "off-origin"),
        ("http://[broken", "malformed"),
    ],
)
def test_rejected_next_targets_never_receive_a_request(next_link, match):
    clock = FakeClock()
    seen = []
    transport, client = make_transport(
        clock,
        _pagination_handler(
            [FakeResponse([{"id": 1}], links={"next": {"url": next_link}})], seen
        ),
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_paginated(
            "/api/v4/items",
            params={"after": "2026-12-21", "per_page": 100},
            context="items",
        )

    assert exc.value.kind == "continuation"
    assert match in str(exc.value)
    assert len(client.calls) == 1
    assert client.calls[0]["url"] == "https://gitlab.example/api/v4/items"
    assert clock.sleeps == []
    assert transport.terminal_error is None


def test_pagination_rejects_duplicate_next_keys_and_canonical_cycles():
    clock = FakeClock()
    responses = [
        FakeResponse([{"id": 1}], links={"next": {"url": "?page=2"}}),
        FakeResponse([{"id": 2}], links={"next": {"url": "?page=2"}}),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    with pytest.raises(GitLabTransportError, match="loop") as exc:
        transport.get_paginated("/api/v4/items", context="items")

    assert exc.value.kind == "continuation"
    assert len(client.calls) == 2
    assert transport.terminal_error is None

    # Query order is canonicalised for cycle detection.
    clock = FakeClock()
    responses = [
        FakeResponse(
            [{"id": 1}],
            links={"next": {"url": "?per_page=2&page=2"}},
        ),
        FakeResponse(
            [{"id": 2}],
            links={"next": {"url": "?page=2&per_page=2"}},
        ),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )
    with pytest.raises(GitLabTransportError, match="loop"):
        transport.get_paginated(
            "/api/v4/items", params={"per_page": 2}, context="items"
        )
    assert len(client.calls) == 2


@pytest.mark.parametrize(
    "next_pages,expected_first_page",
    [
        (["?page=3", "?page=2"], "3"),
        (["?page=2", "?page=02"], "2"),
    ],
)
def test_pagination_rejects_non_advancing_page_position(
    next_pages, expected_first_page
):
    clock = FakeClock()
    responses = [
        FakeResponse([{"id": 1}], links={"next": {"url": next_pages[0]}}),
        FakeResponse([{"id": 2}], links={"next": {"url": next_pages[1]}}),
        FakeResponse([{"id": 3}]),
    ]
    transport, client = make_transport(clock, _pagination_handler(responses, []))

    with pytest.raises(GitLabTransportError, match="advance") as exc:
        transport.get_paginated("/api/v4/items", context="items")

    assert exc.value.kind == "continuation"
    assert len(client.calls) == 2
    assert parse_url_query(client.calls[1]["url"])[0]["page"] == expected_first_page
    assert clock.sleeps == []
    assert transport.terminal_error is None


def test_redirect_on_a_continuation_page_is_not_followed():
    clock = FakeClock()
    seen = []
    responses = [
        FakeResponse([{"id": 1}], links={"next": {"url": "?page=2"}}),
        FakeResponse({"message": "moved"}, status_code=302),
    ]
    transport, client = make_transport(clock, _pagination_handler(responses, seen))
    with pytest.raises(GitLabTransportError, match="redirect"):
        transport.get_paginated("/api/v4/items", context="items")
    assert len(client.calls) == 2
    assert all(call["allow_redirects"] is False for call in client.calls)
    assert transport.terminal_error is None


# --- 004 regression coverage: Retry-After and terminal throttle policy -------


def throttle_responses(*specs):
    responses = []
    for header_value, header_name in specs:
        headers = {} if header_value is None else {header_name: header_value}
        responses.append(
            FakeResponse({"message": "too many"}, status_code=429, headers=headers)
        )
    responses.append(FakeResponse({"id": 1}))
    return responses


def run_retry_case(headers, wall_value=None, max_retry_delay=60.0):
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: headers.pop(0),
        wall_clock=(lambda: wall_value) if wall_value is not None else None,
        max_retry_delay=max_retry_delay,
    )
    return transport, client, clock


def test_retry_after_accepts_mixed_case_header_and_trimmed_fractional_seconds():
    for header_name in ("Retry-After", "retry-after", "RETRY-AFTER", "rEtRy-AfTeR"):
        clock = FakeClock()
        responses = throttle_responses((" 2.5 ", header_name))
        transport, client = make_transport(
            clock, lambda url, params, calls: responses.pop(0)
        )

        assert transport.get_json("/api/v4/user", context="user") == {"id": 1}
        assert len(client.calls) == 2
        assert clock.sleeps == [2.5]
        assert client.calls[1]["at"] == pytest.approx(102.5)
        assert transport.terminal_error is None


def test_zero_retry_delay_retries_through_gate_without_a_retry_sleep():
    clock = FakeClock()
    responses = throttle_responses((" 0 ", "Retry-After"))
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    assert transport.get_json("/api/v4/user", context="user") == {"id": 1}
    assert len(client.calls) == 2
    assert clock.sleeps == []
    assert client.calls[1]["at"] == 100.0


def test_retry_after_http_dates_cover_supported_formats_and_wall_clock_cases():
    now = datetime.datetime(2026, 12, 22, 12, 0, 0, tzinfo=datetime.timezone.utc)
    formats = [
        email.utils.format_datetime(now + datetime.timedelta(seconds=5), usegmt=True),
        "Tuesday, 22-Dec-26 12:00:05 GMT",
        "Tue Dec 22 12:00:05 2026",
    ]
    for value in formats:
        clock = FakeClock()
        responses = throttle_responses((value, "Retry-After"))
        transport, client = make_transport(
            clock,
            lambda url, params, calls: responses.pop(0),
            wall_clock=lambda: now.timestamp(),
        )
        assert transport.get_json("/api/v4/user", context="user") == {"id": 1}
        assert len(client.calls) == 2
        assert clock.sleeps == [pytest.approx(5.0)]
        assert client.calls[1]["at"] == pytest.approx(105.0)

    for offset, expected_sleep in [(0, []), (-10, []), (60, [60.0])]:
        clock = FakeClock()
        value = email.utils.format_datetime(
            now + datetime.timedelta(seconds=offset), usegmt=True
        )
        responses = throttle_responses((value, "Retry-After"))
        transport, client = make_transport(
            clock,
            lambda url, params, calls: responses.pop(0),
            wall_clock=lambda: now.timestamp(),
        )
        assert transport.get_json("/api/v4/user", context="user") == {"id": 1}
        assert len(client.calls) == 2
        assert clock.sleeps == [pytest.approx(x) for x in expected_sleep]
        assert transport.terminal_error is None


@pytest.mark.parametrize(
    "value,expected_sleep",
    [("0", []), ("60", [60.0]), ("0.0", []), ("+60", [60.0])],
)
def test_numeric_retry_cap_includes_zero_and_exactly_sixty(value, expected_sleep):
    clock = FakeClock()
    responses = throttle_responses((value, "Retry-After"))
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )
    assert transport.get_json("/api/v4/user", context="user") == {"id": 1}
    assert len(client.calls) == 2
    assert clock.sleeps == [pytest.approx(sleep) for sleep in expected_sleep]
    assert transport.terminal_error is None


@pytest.mark.parametrize(
    "value",
    [None, "", "   ", "soon", "-1", "-0.5", "NaN", "inf", "+infinity", "-inf"],
)
def test_unusable_retry_delays_latch_unusable_terminal_cause(value):
    clock = FakeClock()
    responses = [
        FakeResponse(
            {"message": "too many"},
            status_code=429,
            headers={} if value is None else {"Retry-After": value},
        )
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_json("/api/v4/user", context="user")

    assert "unusable retry delay" in str(exc.value)
    assert "retry delay" in str(exc.value)
    assert len(client.calls) == 1
    assert clock.sleeps == []
    assert transport.terminal_error is not None
    assert getattr(transport, "terminal_reason", None) == "unusable retry delay"


@pytest.mark.parametrize("value", ["60.001", "61", "3600", "1e3"])
def test_numeric_delays_above_cap_latch_exceeds_cap_cause(value):
    clock = FakeClock()
    responses = throttle_responses((value, "Retry-After"))
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_json("/api/v4/user", context="user")

    assert "retry delay exceeds cap" in str(exc.value)
    assert "cannot honor" in str(exc.value)
    assert len(client.calls) == 1
    assert clock.sleeps == []
    assert getattr(transport, "terminal_reason", None) == "retry delay exceeds cap"


def test_http_date_beyond_cap_and_exact_cap_boundary():
    now = datetime.datetime(2026, 12, 22, 12, 0, 0, tzinfo=datetime.timezone.utc)
    for offset, expected_sleep, expected_reason in [
        (60, [60.0], None),
        (61, [], "retry delay exceeds cap"),
    ]:
        clock = FakeClock()
        value = email.utils.format_datetime(
            now + datetime.timedelta(seconds=offset), usegmt=True
        )
        responses = throttle_responses((value, "Retry-After"))
        transport, client = make_transport(
            clock,
            lambda url, params, calls: responses.pop(0),
            wall_clock=lambda: now.timestamp(),
        )
        if expected_reason is None:
            assert transport.get_json("/api/v4/user", context="user") == {"id": 1}
            assert clock.sleeps == [pytest.approx(60.0)]
            assert transport.terminal_error is None
        else:
            with pytest.raises(GitLabTransportError) as exc:
                transport.get_json("/api/v4/user", context="user")
            assert expected_reason in str(exc.value)
            assert clock.sleeps == []
            assert getattr(transport, "terminal_reason", None) == expected_reason
            assert len(client.calls) == 1


def test_second_throttle_latches_repeated_throttle_regardless_of_header_and_no_wait():
    for header_value in ("5", "0", None):
        clock = FakeClock()
        responses = [
            FakeResponse(
                {"message": "too many"},
                status_code=429,
                headers={"Retry-After": "2"},
            ),
            FakeResponse(
                {"message": "too many"},
                status_code=429,
                headers={} if header_value is None else {"Retry-After": header_value},
            ),
        ]
        transport, client = make_transport(
            clock, lambda url, params, calls: responses.pop(0)
        )

        with pytest.raises(GitLabTransportError) as exc:
            transport.get_json("/api/v4/user", context="user")

        assert "repeated throttle" in str(exc.value)
        assert "throttled again" in str(exc.value)
        assert len(client.calls) == 2
        assert clock.sleeps == [2.0]
        assert getattr(transport, "terminal_reason", None) == "repeated throttle"

        calls_after = len(client.calls)
        with pytest.raises(GitLabTransportError):
            transport.get_paginated("/api/v4/items", context="later")
        assert len(client.calls) == calls_after
        assert clock.sleeps == [2.0]


def test_terminal_failure_wins_before_later_url_or_continuation_validation():
    clock = FakeClock()
    responses = [
        FakeResponse(
            {"message": "too many"},
            status_code=429,
            headers={"Retry-After": "9999"},
        )
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_json("/api/v4/user", context="user")
    terminal_message = str(exc.value)
    assert transport.terminal_error is not None
    calls_at_terminal = len(client.calls)
    sleeps_at_terminal = list(clock.sleeps)

    for call in [
        lambda: transport.get_json("https://evil.example/api/v4/user"),
        lambda: transport.get_paginated("https://evil.example/api/v4/items"),
        lambda: transport.get_paginated(
            "/api/v4/items", params={"per_page": 2}, context="items"
        ),
    ]:
        with pytest.raises(GitLabTransportError) as later:
            call()
        assert str(later.value) == terminal_message
        assert later.value.kind == "terminal"

    assert len(client.calls) == calls_at_terminal
    assert clock.sleeps == sleeps_at_terminal


def test_gate_boundary_before_exactly_at_and_after_rolling_expiry():
    for due, expected_sleep, expected_start in [
        (100.999, pytest.approx(0.001), pytest.approx(101.0)),
        (101.0, None, 101.0),
        (101.5, None, 101.5),
    ]:
        clock = FakeClock()
        transport, client = make_transport(
            clock, lambda url, params, calls: FakeResponse({"id": len(calls)})
        )
        for _ in range(3):
            transport.get_json("/api/v4/user")
        clock.now = due
        transport.get_json("/api/v4/user")
        starts = [call["at"] for call in client.calls]
        assert starts[-1] == expected_start
        assert len([s for s in starts if 0 <= starts[-1] - s < 1.0]) <= 3
        if expected_sleep is None:
            assert clock.sleeps == []
        else:
            assert clock.sleeps == [expected_sleep]
        assert all(sleep > 0 for sleep in clock.sleeps)


def test_shared_gate_counts_retry_and_pagination_pages_in_the_same_window():
    clock = FakeClock()
    responses = [
        FakeResponse(
            {"message": "too many"},
            status_code=429,
            headers={"Retry-After": "0.5"},
        ),
        FakeResponse(
            [{"id": 1}],
            links={"next": {"url": "?page=2"}},
        ),
        FakeResponse([{"id": 2}], links={"next": {"url": "?page=3"}}),
        FakeResponse([{"id": 3}]),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    items = transport.get_paginated("/api/v4/items", context="items")

    assert items == [{"id": 1}, {"id": 2}, {"id": 3}]
    starts = [call["at"] for call in client.calls]
    assert starts[0] == pytest.approx(100.0)
    assert starts[1] == pytest.approx(100.5)
    assert starts[2] == pytest.approx(100.5)
    assert starts[3] == pytest.approx(101.0)
    for index, start in enumerate(starts):
        window = [other for other in starts[: index + 1] if 0 <= start - other < 1.0]
        assert len(window) <= 3
    assert all(sleep > 0 for sleep in clock.sleeps)
    assert 0.0 not in clock.sleeps


# --- 004 convergence T029: malformed explicit pagination next entries -------


@pytest.mark.parametrize(
    "links",
    [
        {"next": {"url": ""}},
        {"next": {"url": "   "}},
        {"next": {}},
        {"next": {"href": "?page=2"}},
        {"next": {"url": None}},
        {"next": {"url": 123}},
        {"next": {"url": []}},
        {"next": "not-an-object"},
        {"next": None},
        {"next": []},
        ["not-a-mapping"],
    ],
)
def test_malformed_explicit_next_entry_is_continuation_failure_not_complete(links):
    clock = FakeClock()
    transport, client = make_transport(
        clock, lambda url, params, calls: FakeResponse([], links=links)
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_paginated("/api/v4/items", context="items")

    assert exc.value.kind == "continuation"
    assert "malformed" in str(exc.value)
    assert len(client.calls) == 1
    assert clock.sleeps == []
    assert transport.terminal_error is None


def test_absent_next_entry_still_finishes_an_empty_list():
    clock = FakeClock()
    transport, client = make_transport(
        clock, lambda url, params, calls: FakeResponse([], links={})
    )

    assert transport.get_paginated("/api/v4/items", context="items") == []
    assert len(client.calls) == 1
    assert clock.sleeps == []


# --- 004 convergence T033: oversized numeric pagination positions ------------


@pytest.mark.parametrize(
    "value",
    [
        "9" * 5000,
        "9" * 100,
        "2147483648",
        "0" * 5000,
        "0",
    ],
)
def test_oversized_or_unsafe_page_positions_are_typed_continuation_failures(value):
    clock = FakeClock()
    responses = [
        FakeResponse(
            [],
            links={"next": {"url": f"/api/v4/items?page={value}"}},
        ),
        FakeResponse([]),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_paginated("/api/v4/items", context="items")

    assert exc.value.kind == "continuation"
    assert "page position" in str(exc.value)
    assert len(client.calls) == 1
    assert clock.sleeps == []
    assert transport.terminal_error is None


def test_maximum_safe_page_position_is_accepted_and_empty_page_finishes():
    clock = FakeClock()
    responses = [
        FakeResponse(
            [],
            links={"next": {"url": "/api/v4/items?page=2147483647"}},
        ),
        FakeResponse([{"id": 9}]),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    assert transport.get_paginated("/api/v4/items", context="items") == [{"id": 9}]
    assert len(client.calls) == 2
    query, _ = parse_url_query(client.calls[1]["url"])
    assert query["page"] == "2147483647"


# --- 004 convergence T035: multi-valued Link rel relation tokens ------------


@pytest.mark.parametrize(
    "link_params",
    [
        'rel="next last"',
        'rel="prev next last"',
        'rel="NEXT last"',
        'title="a;b"; rel="next"',
        'title="a;b"; rel="next last"',
        'rel="next"; title="a;b"',
    ],
)
def test_real_response_link_params_follow_later_page(link_params):
    clock = FakeClock()
    first = make_real_response(
        [],
        link_header=("<https://gitlab.example/api/v4/items?page=2>; " f"{link_params}"),
    )
    second = make_real_response([{"id": 2}])
    responses = [first, second]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    items = transport.get_paginated("/api/v4/items", context="items")

    assert items == [{"id": 2}]
    assert len(client.calls) == 2
    query, _ = parse_url_query(client.calls[1]["url"])
    assert query["page"] == "2"
    assert clock.sleeps == []
    assert transport.terminal_error is None


@pytest.mark.parametrize(
    "header, marker",
    [
        (
            '<https://evil.example/api/v4/items?page=2>; rel="next last"',
            "refused off-origin",
        ),
        (
            "</api/v4/items?page=" + "9" * 5000 + '>; rel="next last"',
            "page position",
        ),
        (
            '</api/v4/items?page=2&page=3>; rel="next last"',
            "duplicate query parameters",
        ),
        (
            "<https://gitlab.example/api/v4/items?page=2>; "
            'title="unterminated; rel=next',
            "malformed",
        ),
        (
            '<https://gitlab.example/api/v4/items?page=2>; rel="next"; badparam',
            "malformed",
        ),
        (
            '<https://gitlab.example/api/v4/items?page=2>; rel="next"; rel="prev"',
            "malformed",
        ),
        (
            "not a link",
            "malformed",
        ),
        (
            '<https://gitlab.example/api/v4/items?page=2>; rel="next", '
            '<https://gitlab.example/api/v4/items?page=3>; rel="next"',
            "ambiguous",
        ),
        (
            '<https://gitlab.example/api/v4/items?page=2>; rel="next last", '
            '<https://gitlab.example/api/v4/items?page=3>; rel="next last"',
            "ambiguous",
        ),
        (
            "<https://gitlab.example/api/v4/items?page=2>; "
            'rel="next"; anchor="https://evil.example/api/v4/items?page=1"',
            "anchor",
        ),
        (
            "<https://gitlab.example/api/v4/items?page=2>; "
            'rel="next"; anchor="https://gitlab.example/api/v4/other"',
            "anchor",
        ),
        (
            "<https://gitlab.example/api/v4/items?page=2>; "
            'rel="next"; anchor="/api/v4/items?page=1"',
            "anchor",
        ),
        (
            "<https://gitlab.example/api/v4/items?page=2>; "
            'rel="next"; anchor="#other"',
            "anchor",
        ),
    ],
)
def test_real_response_link_continuation_failures_are_typed(header, marker):
    clock = FakeClock()
    responses = [
        make_real_response([], link_header=header),
        make_real_response([{"id": 2}]),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    with pytest.raises(GitLabTransportError) as exc:
        transport.get_paginated("/api/v4/items", context="items")

    assert exc.value.kind == "continuation"
    assert marker in str(exc.value)
    assert len(client.calls) == 1
    assert clock.sleeps == []
    assert transport.terminal_error is None


def test_real_response_next_link_anchor_matching_request_context_is_followed():
    clock = FakeClock()
    responses = [
        make_real_response(
            [],
            link_header=(
                "<https://gitlab.example/api/v4/items?page=2>; "
                'rel="next"; anchor="https://gitlab.example/api/v4/items"'
            ),
        ),
        make_real_response([{"id": 2}]),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )

    items = transport.get_paginated("/api/v4/items", context="items")

    assert items == [{"id": 2}]
    assert len(client.calls) == 2
    query, _ = parse_url_query(client.calls[1]["url"])
    assert query["page"] == "2"


@pytest.mark.parametrize(
    "anchor, params, accepted",
    [
        ("/api/v4/items", {"ref_name": "main", "per_page": 1}, False),
        (
            "/api/v4/items?ref_name=wrong&per_page=1",
            {"ref_name": "main", "per_page": 1},
            False,
        ),
        (
            "/api/v4/items?ref_name=main&per_page=1",
            {"ref_name": "main", "per_page": 1},
            True,
        ),
        ("?ref_name=main&per_page=1", {"ref_name": "main", "per_page": 1}, True),
        (
            "/api/v4/items?ref_name=a%2E%2Eb&per_page=1",
            {"ref_name": "a..b", "per_page": 1},
            True,
        ),
        (
            "/api/v4/items?ref_name=a%2e%2eb&per_page=1",
            {"ref_name": "a..b", "per_page": 1},
            True,
        ),
        (
            "/api/v4/items?ref_name=a%2E%2Ec&per_page=1",
            {"ref_name": "a..b", "per_page": 1},
            False,
        ),
        (
            "/api/v4/items?ref_name=a%26x%3Db&per_page=1",
            {"ref_name": "a..b", "per_page": 1},
            False,
        ),
    ],
)
def test_anchor_uses_effective_query(anchor, params, accepted):
    clock = FakeClock()
    responses = [
        make_real_response(
            [],
            link_header=(
                "<https://gitlab.example/api/v4/items?page=2>; "
                f'rel="next"; anchor="{anchor}"'
            ),
        ),
        make_real_response([{"id": 2}]),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )
    if accepted:
        assert transport.get_paginated("/api/v4/items", params=params) == [{"id": 2}]
        assert len(client.calls) == 2
    else:
        with pytest.raises(GitLabTransportError) as exc:
            transport.get_paginated("/api/v4/items", params=params)
        assert exc.value.kind == "continuation"
        assert len(client.calls) == 1


# --- 005 redaction contract: transport sanitization and exhaustion ----------


@pytest.mark.parametrize("token", [None, "", "   ", 123])
def test_sanitize_ineligible_token_passthrough_unchanged(token):
    transport = GitLabTransport("https://gitlab.example", token)
    assert transport._sanitize("keep token text") == "keep token text"


@pytest.mark.parametrize("token", ["*", "**", "***", "*a*"])
def test_sanitize_marker_overlap_uses_safe_marker(token):
    transport = GitLabTransport("https://gitlab.example", token)
    result = transport._sanitize("HTTP " + token + " failure")
    assert token not in result
    assert "*" not in result
    assert "[REDACTED]" in result


def test_sanitize_repeated_and_short_tokens():
    transport = GitLabTransport("https://gitlab.example", "synthetic-transport-token")
    repeated = transport._sanitize(
        "failed synthetic-transport-token and synthetic-transport-token"
    )
    assert "synthetic-transport-token" not in repeated
    assert repeated.count("***") == 2

    short = GitLabTransport("https://gitlab.example", "ab")
    assert short._sanitize("ab AB ab") == "*** AB ***"
    one = GitLabTransport("https://gitlab.example", "e")
    assert "e" not in one._sanitize("even e")


def test_sanitize_exhaustion_emits_fixed_credential_free_wording(monkeypatch):
    from kuper import redaction

    patch_redaction_markers(monkeypatch)
    token = "exhaust-token-1301"
    transport = GitLabTransport("https://gitlab.example", token)

    result = transport._sanitize("failed " + token + " details")

    assert token not in result
    assert result == "details withheld"


def test_request_failure_sanitizes_credential_and_keeps_kind(monkeypatch):
    class FailingClient:
        def get(self, *args, **kwargs):
            raise requests.exceptions.ConnectionError(
                "upstream echoed " + "transport-token-1302" + " details"
            )

    token = "transport-token-1302"
    transport = GitLabTransport(
        "https://gitlab.example", token, http_client=FailingClient()
    )
    with pytest.raises(GitLabTransportError) as exc:
        transport.get_json("/api/v4/user")
    message = str(exc.value)
    assert token not in message
    assert "upstream echoed *** details" in message
    assert exc.value.kind == "http"

    from kuper import redaction

    patch_redaction_markers(monkeypatch)
    transport2 = GitLabTransport(
        "https://gitlab.example", token, http_client=FailingClient()
    )
    with pytest.raises(GitLabTransportError) as exc:
        transport2.get_json("/api/v4/user")
    message = str(exc.value)
    assert token not in message
    assert "Connection failed" in message
    assert "check" in message
    assert exc.value.kind == "http"


def test_sanitize_fallback_exhaustion_whites_out(monkeypatch):
    from kuper import gitlab_transport, redaction

    patch_redaction_markers(monkeypatch)
    monkeypatch.setattr(
        gitlab_transport, "_SANITIZED_FALLBACK_MESSAGES", ("token-only",)
    )
    transport = GitLabTransport("https://gitlab.example", "token")

    assert transport._sanitize("failed token details") == ""


@pytest.mark.parametrize("token", ["HTTP", "project", "s3cr3t", "e", "**"])
@pytest.mark.parametrize(
    "scenario,kind",
    [
        ("http", "http"),
        ("redirect", "continuation"),
        ("origin", "continuation"),
        ("json", "invalid_json"),
        ("shape", "wrong_shape"),
        ("pagination", "continuation"),
        ("terminal", "terminal"),
        ("network", "http"),
    ],
)
def test_t033_complete_transport_diagnostics_are_redacted(token, scenario, kind):
    class Client:
        def get(self, *args, **kwargs):
            if scenario == "network":
                raise requests.exceptions.ConnectionError(f"upstream {token} {token}")
            if scenario == "json":
                return DecodeErrorResponse(token)
            if scenario == "http":
                return FakeResponse({}, status_code=500)
            if scenario == "redirect":
                return FakeResponse({}, status_code=302)
            if scenario == "terminal":
                return FakeResponse({}, status_code=429)
            if scenario == "pagination":
                return FakeResponse([], links={"next": {"url": "?page=zero"}})
            return FakeResponse([])

    transport = GitLabTransport("https://gitlab.example", token, http_client=Client())
    with pytest.raises(GitLabTransportError) as caught:
        if scenario == "origin":
            transport.get_json("https://evil.example/", context=f"project {token}")
        elif scenario == "pagination":
            transport.get_paginated("/items", context=f"project {token}")
        else:
            transport.get_json("/items", context=f"project {token}")
    assert caught.value.kind == kind
    assert token not in str(caught.value)
    assert str(caught.value)
    if scenario == "terminal":
        assert token not in transport.terminal_error
        assert token not in transport.terminal_reason
        with pytest.raises(GitLabTransportError) as repeated:
            transport.get_json("/items")
        assert str(repeated.value) == str(caught.value)


def test_t033_transport_marker_exhaustion_withholds_full_message(monkeypatch):
    from kuper import redaction

    patch_redaction_markers(monkeypatch)
    transport = GitLabTransport(
        "https://gitlab.example",
        "HTTP",
        http_client=type(
            "Client", (), {"get": lambda *a, **k: FakeResponse({}, status_code=500)}
        )(),
    )
    with pytest.raises(GitLabTransportError) as caught:
        transport.get_json("/items", context="project")
    assert caught.value.kind == "http"
    assert "HTTP" not in str(caught.value)
    assert "500" in str(caught.value)


@pytest.mark.parametrize(
    "scenario, token, clue",
    [
        ("network", "network", "connection"),
        ("json", "JSON", "response"),
        ("shape", "object", "response"),
        ("pagination", "pagination", "continuation"),
        ("origin", "origin", "target"),
        ("terminal", "retry", "throttl"),
    ],
)
def test_t033_exhaustion_preserves_actionable_reason(
    monkeypatch, scenario, token, clue
):
    from kuper import redaction

    patch_redaction_markers(monkeypatch)

    class Client:
        def get(self, *args, **kwargs):
            if scenario == "network":
                raise requests.exceptions.ConnectionError("network")
            if scenario == "json":
                return DecodeErrorResponse("unsafe parser text")
            if scenario == "terminal":
                return FakeResponse({}, status_code=429)
            if scenario == "pagination":
                return FakeResponse([], links={"next": {"url": "?page=zero"}})
            return FakeResponse([])

    transport = GitLabTransport("https://gitlab.example", token, http_client=Client())
    with pytest.raises(GitLabTransportError) as caught:
        if scenario == "origin":
            transport.get_json("https://evil.example/", context=token)
        elif scenario == "pagination":
            transport.get_paginated("/items", context=token)
        else:
            transport.get_json("/items", context=token)
    message = str(caught.value)
    assert token not in message
    assert clue in message.lower()
    assert "check" in message.lower()


@pytest.mark.parametrize(
    "scenario, token, clue",
    [
        ("unusable", "unusable retry delay", "retry-after"),
        ("unusable", "retry delay", "retry-after"),
        ("unusable", "retry", "wait"),
        ("unusable", "delay", "retry-after"),
        ("cap", "retry delay exceeds cap", "maximum"),
        ("cap", "cap", "maximum"),
        ("cap", "retry", "maximum"),
        ("cap", "exceeds", "limit"),
        ("cap", "delay", "maximum"),
        ("repeated", "repeated throttle", "throttled again"),
        ("repeated", "repeated", "throttled again"),
        ("repeated", "throttle", "rate limit"),
        ("repeated", "retry", "rate limit"),
    ],
)
def test_t035_terminal_reason_wording_survives_collisions(scenario, token, clue):
    clock = FakeClock()
    if scenario == "unusable":
        responses = [FakeResponse({}, status_code=429)]
    elif scenario == "cap":
        responses = [FakeResponse({}, status_code=429, headers={"Retry-After": "9999"})]
    else:
        responses = [
            FakeResponse({}, status_code=429, headers={"Retry-After": "2"}),
            FakeResponse({}, status_code=429, headers={"Retry-After": "5"}),
        ]
    transport = GitLabTransport(
        "https://gitlab.example",
        token,
        http_client=type(
            "Client", (), {"get": lambda *args, **kwargs: responses.pop(0)}
        )(),
        clock=clock.monotonic,
        sleeper=clock.sleep,
    )

    with pytest.raises(GitLabTransportError) as caught:
        transport.get_json("/items", context="project")

    message = str(caught.value)
    reason = transport.terminal_reason
    assert caught.value.kind == "terminal"
    assert token not in message
    assert token not in transport.terminal_error
    assert token not in reason
    assert clue in message.lower()
    assert clue in reason.lower()
    assert transport.terminal_error == message
    with pytest.raises(GitLabTransportError) as latched:
        transport.get_json("/items", context="project")
    assert str(latched.value) == message
    assert latched.value.kind == "terminal"


def test_protected_tracebacks_emits_safe_summary_and_exits(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr(gitlab_transport.sys, "stderr", stream)
    monkeypatch.setattr(
        gitlab_transport,
        "_GUARDED_EMISSIONS",
        gitlab_transport._GuardedEmissionContext(),
    )
    transport = GitLabTransport("https://gitlab.example", "guard-token-1")

    with transport.protected_tracebacks():
        marker = "ok"
    assert marker == "ok"
    assert stream.getvalue() == ""

    with pytest.raises(SystemExit) as exc:
        with transport.protected_tracebacks():
            raise GitLabTransportError(
                "Could not fetch items: upstream guard-token-1",
                kind=gitlab_transport.KIND_HTTP,
            )

    assert exc.value.code == 1
    output = stream.getvalue()
    assert "guard-token-1" not in output
    assert "GitLabTransportError" in output
    assert "Traceback" not in output
    assert output.endswith("\n")
    assert output.count("GitLabTransportError") == 1


def test_protected_tracebacks_withholds_unsafe_candidate_and_skips_ineligible(
    monkeypatch,
):
    stream = io.StringIO()
    monkeypatch.setattr(gitlab_transport.sys, "stderr", stream)
    monkeypatch.setattr(
        gitlab_transport,
        "_GUARDED_EMISSIONS",
        gitlab_transport._GuardedEmissionContext(),
    )
    transport = GitLabTransport("https://gitlab.example", "guard-token-2")
    monkeypatch.setattr(
        transport,
        "_traceback_payload_candidates",
        lambda error: [transport._token + "\n"],
    )

    with pytest.raises(SystemExit):
        with transport.protected_tracebacks():
            raise RuntimeError("boom")
    assert stream.getvalue() == ""

    ineligible = GitLabTransport("https://gitlab.example", "   ")
    with pytest.raises(SystemExit):
        with ineligible.protected_tracebacks():
            raise RuntimeError("plain failure")
    assert stream.getvalue() == "RuntimeError: plain failure\n"


def test_protected_tracebacks_withholds_boundary_split_across_emissions(monkeypatch):
    stream = io.StringIO()
    context = gitlab_transport._GuardedEmissionContext()
    monkeypatch.setattr(gitlab_transport.sys, "stderr", stream)
    monkeypatch.setattr(gitlab_transport, "_GUARDED_EMISSIONS", context)
    token = "http)\nGitLabTransportError"
    transport = GitLabTransport("https://gitlab.example", token)
    context.record(stream, "Could not fetch items: upstream http)\n", token)
    monkeypatch.setattr(
        transport,
        "_traceback_payload_candidates",
        lambda error: ["GitLabTransportError: guarded failure\n"],
    )

    with pytest.raises(SystemExit):
        with transport.protected_tracebacks():
            raise RuntimeError("boom")

    assert token not in stream.getvalue()
    assert stream.getvalue() == ""


@pytest.mark.parametrize(
    "token, kind, expected_wordings",
    [
        (
            "diag-token",
            gitlab_transport.KIND_HTTP,
            gitlab_transport._KIND_FALLBACK_WORDINGS[gitlab_transport.KIND_HTTP],
        ),
        (
            "JSON",
            gitlab_transport.KIND_INVALID_JSON,
            gitlab_transport._KIND_FALLBACK_WORDINGS[
                gitlab_transport.KIND_INVALID_JSON
            ],
        ),
        ("RuntimeError", None, gitlab_transport._GENERIC_FALLBACK_WORDINGS),
    ],
)
def test_traceback_payload_candidates_cover_kind_and_generic_fallbacks(
    token, kind, expected_wordings
):
    transport = GitLabTransport("https://gitlab.example", token)
    if kind is None:
        error = RuntimeError("unexpected failure " + token)
    else:
        error = GitLabTransportError("upstream failure " + token, kind=kind)

    candidates = transport._traceback_payload_candidates(error)

    assert candidates
    assert all(isinstance(candidate, str) for candidate in candidates)
    assert any(wording in candidates for wording in expected_wordings)
    if kind is not None:
        assert any("failure kind: " + kind in candidate for candidate in candidates)


@pytest.mark.parametrize(
    "token, text, expected",
    [
        (None, "prefix", ""),
        ("   ", "prefix", ""),
        ("abcd", "zzz", ""),
        ("abcd", "safe abc", "abc"),
        ("a", "abc", ""),
    ],
)
def test_trailing_token_prefix_detects_only_eligible_partial_matches(
    token, text, expected
):
    assert gitlab_transport._trailing_token_prefix(text, token) == expected


def test_guarded_emission_context_tracks_stream_and_order_tails():
    context = gitlab_transport._GuardedEmissionContext()
    out, err = object(), object()

    assert context.tail_contexts(out) == []
    context.record(out, "prefix ab", "abcd")
    assert context.tail_contexts(out) == ["ab"]
    assert context.tail_contexts(err) == ["ab"]
    context.record(err, "cd", "abcd")
    assert context.tail_contexts(out) == ["ab"]
    assert context.tail_contexts(err) == []
    context.record(out, "zz", None)
    assert context.tail_contexts(out) == []
    assert context.tail_contexts(err) == []


def test_get_list_page_reads_single_page_without_following_continuation():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            [{"id": 1}],
            links={"next": {"url": "/api/v4/items?page=2"}},
        ),
    )

    items = transport.get_list_page(
        "/api/v4/items", params={"per_page": 1}, context="reverse range"
    )

    assert items == [{"id": 1}]
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["url"] == "https://gitlab.example/api/v4/items"
    assert call["params"] == {"per_page": 1}
    assert call["headers"] == {"PRIVATE-TOKEN": "secret-token"}
    assert call["allow_redirects"] is False


def test_get_list_page_accepts_empty_without_continuation_and_rejects_continuation():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse([]),
    )
    assert transport.get_list_page("/api/v4/items", context="reverse range") == []
    assert len(client.calls) == 1

    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            [],
            headers={
                "Link": '<https://gitlab.example/api/v4/items?page=2>; rel="next"'
            },
        ),
    )
    with pytest.raises(GitLabTransportError, match="continuation|pagination"):
        transport.get_list_page("/api/v4/items", context="reverse range")
    assert len(client.calls) == 1

    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse(
            [], links={"next": {"url": "/api/v4/items?page=2"}}
        ),
    )
    with pytest.raises(GitLabTransportError, match="continuation|pagination"):
        transport.get_list_page("/api/v4/items", context="reverse range")
    assert len(client.calls) == 1


def test_get_list_page_rejects_non_list_decode_redirect_and_delegates_retry():
    clock = FakeClock()
    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse({"id": 1}),
    )
    with pytest.raises(GitLabTransportError, match="expected a list"):
        transport.get_list_page("/api/v4/items", context="reverse range")
    assert len(client.calls) == 1

    transport, client = make_transport(
        clock,
        lambda url, params, calls: DecodeErrorResponse(),
    )
    with pytest.raises(GitLabTransportError) as exc:
        transport.get_list_page("/api/v4/items", context="reverse range")
    assert "secret-token" not in str(exc.value)
    assert len(client.calls) == 1

    transport, client = make_transport(
        clock,
        lambda url, params, calls: FakeResponse({"message": "moved"}, status_code=302),
    )
    with pytest.raises(GitLabTransportError, match="redirect"):
        transport.get_list_page("/api/v4/items", context="reverse range")
    assert len(client.calls) == 1

    responses = [
        FakeResponse(
            {"message": "slow"}, status_code=429, headers={"Retry-After": "0"}
        ),
        FakeResponse([{"id": 1}]),
    ]
    transport, client = make_transport(
        clock, lambda url, params, calls: responses.pop(0)
    )
    assert transport.get_list_page("/api/v4/items", context="reverse range") == [
        {"id": 1}
    ]
    assert len(client.calls) == 2
    assert all(call["allow_redirects"] is False for call in client.calls)
